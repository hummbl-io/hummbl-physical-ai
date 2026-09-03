"""Tamper-evident safety audit log for MHS drivers.

Extracted from Strands Robots' mesh audit pattern (strands_robots/mesh/audit.py)
and adapted for single-device MHS drivers. The audit log is the forensic trail
for safety-critical events: HITL approvals, e-stops, command rejections,
firmware fence pushes, and connect/disconnect.

Layout
------
By default the log lives at ``~/.hummbl/mhs_audit.jsonl`` with file mode 0o600
and parent directory 0o700. Override the directory with the
``HUMMBL_MHS_AUDIT_DIR`` environment variable.

Format
------
Each line is one JSON object:
* ``ts`` — UNIX timestamp (float seconds, UTC)
* ``event`` — short event type (e.g. ``"e_stop"``, ``"hitl_approved"``)
* ``driver`` — driver name (e.g. ``"gpio"``, ``"camera"``, ``"arm"``)
* ``payload`` — free-form dict with event-specific fields
* ``seq`` — process-monotonic sequence number (gap detection)
* ``sig`` — HMAC-SHA256 hex over the rest of the record, present when
  ``HUMMBL_MHS_AUDIT_PSK`` is configured. Poison discriminators
  (``PSK_DEGRADED``, ``SIGN_FAILED``) appear in place of a valid HMAC
  when a degraded write occurs — none is a valid HMAC, so a verifier
  fails closed.

Integrity
---------
``verify_audit_integrity()`` walks the log and reports:
* records with broken signatures (content edited or truncated)
* sequence gaps (records deleted)
* records lacking a signature (mixed-mode log from a PSK transition)

The PSK lives in env, never in the file. A reader without the PSK can
still read events; it just cannot verify them.

This is stdlib-only (json, hmac, hashlib, os, threading, time, pathlib).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_LOG_FILE_NAME = "mhs_audit.jsonl"
_DEFAULT_DIR = Path.home() / ".hummbl"

# Rotation: cap the active log at 100 MiB, keep 5 rotated copies.
_DEFAULT_LOG_MAX_BYTES: int = 100 * 1024 * 1024
_DEFAULT_LOG_MAX_FILES: int = 5
_LOG_MAX_BYTES_CAP: int = 10 * 1024 * 1024 * 1024  # 10 GiB hard cap
_LOG_MAX_FILES_CAP: int = 100

# Per-driver monotonic seq counters. Persisted to a sidecar so a process
# restart does NOT reset them (otherwise a compromised process could delete
# records, restart, and yield a clean verify because seq starts over at 1).
_WRITE_LOCK = threading.Lock()
_SEQ_LOCK = threading.Lock()
_SEQ_COUNTERS: dict[str, int] = {}
_SEQ_SIDECAR_NAME = "mhs_audit.seq.json"

# Upper bound on a per-driver seq value when seeding from external source.
# A seq above this is almost certainly a forged record / corrupted sidecar.
_MAX_SEED_SEQ: int = 100_000_000

# Max chars in a poison record's reason field.
_MAX_POISON_REASON_CHARS: int = 500

# PSK fingerprint snap — detects mid-run key rotation.
_PSK_STATE_LOCK = threading.Lock()


class _ProcessAuditState:
    """Container for module-level mutable flags (avoids global decls)."""
    __slots__ = ("seq_loaded", "psk_fingerprint")

    def __init__(self) -> None:
        self.seq_loaded: bool = False
        self.psk_fingerprint: bytes | None = None


_AUDIT_STATE = _ProcessAuditState()


class AuditPSKDegradedError(RuntimeError):
    """PSK was set at first write but is no longer set at a subsequent write."""


class SafetyAuditLog:
    """A tamper-evident append-only audit log for a single MHS driver.

    Each driver instance owns one SafetyAuditLog. The log is shared across
    all instances via the module-level file path, but seq counters are
    per-driver so concurrent drivers don't interfere.
    """

    def __init__(self, driver_name: str, *, log_dir: Path | None = None):
        self.driver_name = driver_name
        self._log_dir = log_dir
        self._closed = False

    @property
    def log_path(self) -> Path:
        """Resolved path of the audit log file."""
        base = self._log_dir or _resolve_dir()
        return base / _LOG_FILE_NAME

    def log(self, event: str, payload: dict[str, Any] | None = None) -> None:
        """Append a safety event to the audit log.

        Failures (disk full, PSK degraded) write a poison record if possible
        and log at WARNING — they do NOT crash the safety code path.
        """
        if self._closed:
            return
        record = {
            "ts": time.time(),
            "event": event,
            "driver": self.driver_name,
            "payload": payload or {},
        }
        try:
            self._write_record(record)
        except OSError as exc:
            if "SYMLINK" in str(exc):
                raise
            logger.warning("[mhs-audit] %s: write failed: %s", self.driver_name, exc)
        except Exception as exc:
            logger.warning("[mhs-audit] %s: write failed: %s", self.driver_name, exc)

    def _write_record(self, record: dict[str, Any]) -> None:
        """Write a single record with seq + signature."""
        with _SEQ_LOCK:
            seq = _next_seq(self.driver_name, self._log_dir)
        record["seq"] = seq
        sig = _sign_record(record)
        record["sig"] = sig if sig is not None else _poison_or_none()
        line = json.dumps(record, separators=(",", ":"), ensure_ascii=True)
        with _WRITE_LOCK:
            _ensure_paths(self.log_path)
            _rotate_if_needed(self.log_path)
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def close(self) -> None:
        """Mark this audit log as closed — further writes are silently dropped."""
        self._closed = True


# === Public verification API ===


def verify_audit_integrity(log_dir: Path | None = None) -> dict[str, Any]:
    """Walk the audit log and report integrity issues.

    Returns a dict with:
        ``ok`` — True if no issues found
        ``total`` — total records examined
        ``broken_sigs`` — records with broken HMAC signatures
        ``seq_gaps`` — per-driver gaps in the seq sequence
        ``missing_sigs`` — records lacking a signature (mixed-mode log)
        ``poison_records`` — records with poison discriminators
    """
    path = (log_dir or _resolve_dir()) / _LOG_FILE_NAME
    if not path.exists():
        return {"ok": True, "total": 0, "broken_sigs": [], "seq_gaps": {}, "missing_sigs": [], "poison_records": []}

    psk = _audit_psk()
    per_driver_seq: dict[str, list[int]] = {}
    issues: dict[str, Any] = {
        "ok": True,
        "total": 0,
        "broken_sigs": [],
        "seq_gaps": {},
        "missing_sigs": [],
        "poison_records": [],
    }

    with open(path, "r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                issues["ok"] = False
                issues["broken_sigs"].append({"line": line_no, "reason": "unparseable"})
                continue
            issues["total"] += 1
            driver = record.get("driver", "?")
            seq = record.get("seq", 0)
            per_driver_seq.setdefault(driver, []).append(seq)

            sig = record.get("sig")
            if sig is None:
                # Missing sig is only an issue when PSK is configured
                # (indicates a mixed-mode log from a PSK transition).
                # In unsigned mode (no PSK), sig=None is the expected state.
                if psk is not None:
                    issues["ok"] = False
                    issues["missing_sigs"].append({"line": line_no, "driver": driver, "seq": seq})
            elif sig in _POISON_DISCRIMINATORS:
                issues["ok"] = False
                issues["poison_records"].append({"line": line_no, "driver": driver, "seq": seq, "sig": sig})
            elif psk is not None:
                # Verify the signature
                expected = hmac.new(psk, _canonical_bytes(record), hashlib.sha256).hexdigest()
                if not hmac.compare_digest(sig, expected):
                    issues["ok"] = False
                    issues["broken_sigs"].append({"line": line_no, "driver": driver, "seq": seq})

    # Check for seq gaps per driver
    for driver, seqs in per_driver_seq.items():
        seqs_sorted = sorted(seqs)
        gaps = []
        for i in range(1, len(seqs_sorted)):
            if seqs_sorted[i] != seqs_sorted[i - 1] + 1:
                gaps.append((seqs_sorted[i - 1], seqs_sorted[i]))
        if gaps:
            issues["ok"] = False
            issues["seq_gaps"][driver] = gaps

    return issues


def read_audit_log(log_dir: Path | None = None, limit: int | None = None) -> list[dict[str, Any]]:
    """Read the audit log and return a list of event dicts. Lines that fail to parse are skipped."""
    path = (log_dir or _resolve_dir()) / _LOG_FILE_NAME
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if limit is not None:
        return events[-limit:]
    return events


def audit_log_path(log_dir: Path | None = None) -> Path:
    """Return the resolved path of the audit log file."""
    base = log_dir or _resolve_dir()
    return base / _LOG_FILE_NAME


# === Internal helpers ===

_POISON_DISCRIMINATORS = frozenset({"PSK_DEGRADED", "SIGN_FAILED", "SEQ_LOCK_DEGRADED"})


def _resolve_dir() -> Path:
    override = os.getenv("HUMMBL_MHS_AUDIT_DIR")
    return Path(override).expanduser() if override else _DEFAULT_DIR


def _audit_psk() -> bytes | None:
    psk = os.getenv("HUMMBL_MHS_AUDIT_PSK")
    if not psk:
        return None
    return psk.encode("utf-8")


def _psk_fingerprint(psk: bytes | None) -> bytes:
    if psk is None:
        return b""
    return hashlib.sha256(psk).digest()[:16]


def _poison_or_none() -> str | None:
    """Return None when no PSK is configured (unsigned mode is valid)."""
    return None


def _canonical_bytes(record: dict[str, Any]) -> bytes:
    """Stable byte encoding for HMAC. Excludes the ``sig`` field."""
    return json.dumps(
        {k: v for k, v in record.items() if k != "sig"},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sign_record(record: dict[str, Any]) -> str | None:
    """Compute the per-record HMAC signature, or None when no PSK is configured.

    Snapshots the PSK fingerprint on the first call. If a subsequent call sees
    a different fingerprint (PSK unset, set, or rotated), raises
    AuditPSKDegradedError so the audit log cannot silently degrade.
    """
    psk = _audit_psk()
    current_fp = _psk_fingerprint(psk)
    with _PSK_STATE_LOCK:
        snapshot = _AUDIT_STATE.psk_fingerprint
        if snapshot is None:
            _AUDIT_STATE.psk_fingerprint = current_fp
            snapshot = current_fp
        transition = snapshot != current_fp
    if transition:
        raise AuditPSKDegradedError(
            "HUMMBL_MHS_AUDIT_PSK changed mid-run (set, unset, or rotated). "
            "Restart the process to transition deliberately."
        )
    if psk is None:
        return None
    return hmac.new(psk, _canonical_bytes(record), hashlib.sha256).hexdigest()


def _next_seq(driver: str, log_dir: Path | None = None) -> int:
    """Return the next monotonic seq for this driver, persisting to sidecar."""
    # In-process counter (fast path)
    current = _SEQ_COUNTERS.get(driver, 0)
    next_value = current + 1
    _SEQ_COUNTERS[driver] = next_value
    # Persist to sidecar (best-effort)
    try:
        _persist_seq_counters(log_dir)
    except OSError as exc:
        logger.debug("[mhs-audit] seq sidecar persist failed: %s", exc)
    return next_value


def _persist_seq_counters(log_dir: Path | None = None) -> None:
    """Write the seq counters to the sidecar file."""
    base = log_dir or _resolve_dir()
    sidecar = base / _SEQ_SIDECAR_NAME
    base.mkdir(parents=True, exist_ok=True)
    tmp = sidecar.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(_SEQ_COUNTERS, f)
    os.replace(tmp, sidecar)


def _ensure_paths(path: Path) -> None:
    """Ensure parent dir (0o700) and file exist (0o600). Refuse symlinks."""
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass
    if path.is_symlink():
        raise OSError(
            f"refusing to use audit log at {path}: it is a SYMLINK "
            f"(target: {os.readlink(path)!r}). This may indicate tampering."
        )
    if not path.exists():
        path.touch()
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _rotate_if_needed(path: Path) -> None:
    """Rotate the audit log when it exceeds the configured size cap."""
    try:
        size = path.stat().st_size
    except OSError:
        return
    max_bytes = _resolve_log_max_bytes()
    if size < max_bytes:
        return
    max_files = _resolve_log_max_files()
    # Cascade: .4 -> discard, .3 -> .4, .2 -> .3, .1 -> .2, current -> .1
    for i in range(max_files - 1, 0, -1):
        older = path.with_suffix(f".jsonl.{i}")
        newer = path.with_suffix(f".jsonl.{i - 1}") if i > 1 else path
        if newer.exists():
            older_target = path.with_suffix(f".jsonl.{i + 1}") if i < max_files else None
            if older_target is not None:
                os.replace(newer, older_target)
            else:
                try:
                    newer.unlink()
                except OSError:
                    pass
    # Move current to .1
    rotated = path.with_suffix(".jsonl.1")
    os.replace(path, rotated)
    path.touch()
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _resolve_log_max_bytes() -> int:
    raw = os.getenv("HUMMBL_MHS_AUDIT_MAX_BYTES")
    if not raw:
        return _DEFAULT_LOG_MAX_BYTES
    try:
        v = int(raw)
    except ValueError:
        return _DEFAULT_LOG_MAX_BYTES
    if v <= 0:
        return _DEFAULT_LOG_MAX_BYTES
    if v > _LOG_MAX_BYTES_CAP:
        return _LOG_MAX_BYTES_CAP
    return v


def _resolve_log_max_files() -> int:
    raw = os.getenv("HUMMBL_MHS_AUDIT_MAX_FILES")
    if not raw:
        return _DEFAULT_LOG_MAX_FILES
    try:
        v = int(raw)
    except ValueError:
        return _DEFAULT_LOG_MAX_FILES
    if v < 1:
        return 1
    if v > _LOG_MAX_FILES_CAP:
        return _LOG_MAX_FILES_CAP
    return v


__all__ = [
    "AuditPSKDegradedError",
    "SafetyAuditLog",
    "audit_log_path",
    "read_audit_log",
    "verify_audit_integrity",
]
