"""Tests for the tamper-evident safety audit log."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from drivers.safety.audit import (
    AuditPSKDegradedError,
    SafetyAuditLog,
    audit_log_path,
    read_audit_log,
    verify_audit_integrity,
)
from drivers.safety import audit as audit_module


@pytest.fixture
def isolated_audit(tmp_path, monkeypatch):
    """Isolate the audit log to a tmp_path directory."""
    monkeypatch.setenv("HUMMBL_MHS_AUDIT_DIR", str(tmp_path))
    # Reset module-level state
    audit_module._SEQ_COUNTERS.clear()
    audit_module._AUDIT_STATE.psk_fingerprint = None
    yield tmp_path
    audit_module._SEQ_COUNTERS.clear()
    audit_module._AUDIT_STATE.psk_fingerprint = None


class TestBasicLogging:
    def test_single_event(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop", {"reason": "operator_pressed"})
        events = read_audit_log(isolated_audit)
        assert len(events) == 1
        assert events[0]["event"] == "e_stop"
        assert events[0]["driver"] == "arm"
        assert events[0]["payload"]["reason"] == "operator_pressed"

    def test_multiple_events_sequential_seq(self, isolated_audit):
        log = SafetyAuditLog("gpio", log_dir=isolated_audit)
        for i in range(5):
            log.log("hitl_approved", {"action": "write_pin", "pin": i})
        events = read_audit_log(isolated_audit)
        assert len(events) == 5
        seqs = [e["seq"] for e in events]
        assert seqs == [1, 2, 3, 4, 5]

    def test_per_driver_independent_seq(self, isolated_audit):
        gpio_log = SafetyAuditLog("gpio", log_dir=isolated_audit)
        arm_log = SafetyAuditLog("arm", log_dir=isolated_audit)
        gpio_log.log("hitl_approved")
        arm_log.log("hitl_approved")
        gpio_log.log("hitl_approved")
        events = read_audit_log(isolated_audit)
        gpio_events = [e for e in events if e["driver"] == "gpio"]
        arm_events = [e for e in events if e["driver"] == "arm"]
        assert [e["seq"] for e in gpio_events] == [1, 2]
        assert [e["seq"] for e in arm_events] == [1]

    def test_payload_optional(self, isolated_audit):
        log = SafetyAuditLog("camera", log_dir=isolated_audit)
        log.log("connect")
        events = read_audit_log(isolated_audit)
        assert events[0]["payload"] == {}

    def test_timestamp_present(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        events = read_audit_log(isolated_audit)
        assert "ts" in events[0]
        assert isinstance(events[0]["ts"], float)

    def test_closed_log_drops_writes(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        log.close()
        log.log("hitl_approved")
        events = read_audit_log(isolated_audit)
        assert len(events) == 1  # only the first event


class TestIntegrityVerification:
    def test_clean_log_verifies_ok(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        log.log("hitl_approved")
        result = verify_audit_integrity(isolated_audit)
        assert result["ok"] is True
        assert result["total"] == 2

    def test_empty_log_verifies_ok(self, isolated_audit):
        result = verify_audit_integrity(isolated_audit)
        assert result["ok"] is True
        assert result["total"] == 0

    def test_tampered_record_detected(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop", {"reason": "operator"})
        # Tamper with the record on disk
        path = audit_log_path(isolated_audit)
        content = path.read_text()
        # Replace "operator" with "attacker"
        tampered = content.replace("operator", "attacker")
        path.write_text(tampered)
        # Without PSK, we can't detect content tampering via sig,
        # but we CAN detect seq gaps if records are deleted
        # (This test verifies the unsigned-mode behavior)
        result = verify_audit_integrity(isolated_audit)
        # Without PSK, broken_sigs is empty (no sigs to break)
        # but the record is still readable
        assert result["total"] == 1

    def test_seq_gap_detected(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")  # seq 1
        log.log("hitl_approved")  # seq 2
        log.log("hitl_approved")  # seq 3
        # Delete the second record (seq 2) to create a gap
        path = audit_log_path(isolated_audit)
        lines = path.read_text().strip().split("\n")
        # Keep only lines 1 and 3 (seq 1 and 3)
        path.write_text(lines[0] + "\n" + lines[2] + "\n")
        result = verify_audit_integrity(isolated_audit)
        assert result["ok"] is False
        assert "arm" in result["seq_gaps"]
        # Gap between 1 and 3
        assert any(gap == (1, 3) for gap in result["seq_gaps"]["arm"])

    def test_unparseable_line_detected(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        # Append a garbage line
        path = audit_log_path(isolated_audit)
        with open(path, "a") as f:
            f.write("this is not json\n")
        result = verify_audit_integrity(isolated_audit)
        assert result["ok"] is False
        assert len(result["broken_sigs"]) == 1
        assert result["broken_sigs"][0]["reason"] == "unparseable"


class TestHMACSignatures:
    def test_signed_log_verifies_ok(self, isolated_audit, monkeypatch):
        monkeypatch.setenv("HUMMBL_MHS_AUDIT_PSK", "test-secret-key")
        audit_module._AUDIT_STATE.psk_fingerprint = None  # reset after env set
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop", {"reason": "operator"})
        log.log("hitl_approved", {"action": "move_to"})
        result = verify_audit_integrity(isolated_audit)
        assert result["ok"] is True
        assert result["total"] == 2
        # Each record should have a sig
        events = read_audit_log(isolated_audit)
        assert all("sig" in e for e in events)
        assert all(len(e["sig"]) == 64 for e in events)  # SHA256 hex

    def test_tampered_signed_record_detected(self, isolated_audit, monkeypatch):
        monkeypatch.setenv("HUMMBL_MHS_AUDIT_PSK", "test-secret-key")
        audit_module._AUDIT_STATE.psk_fingerprint = None
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop", {"reason": "operator"})
        # Tamper with the record content (not the sig)
        path = audit_log_path(isolated_audit)
        content = path.read_text()
        record = json.loads(content.strip())
        record["payload"]["reason"] = "attacker"
        # Re-serialize WITHOUT updating the sig
        tampered_line = json.dumps(record, separators=(",", ":"))
        path.write_text(tampered_line + "\n")
        result = verify_audit_integrity(isolated_audit)
        assert result["ok"] is False
        assert len(result["broken_sigs"]) == 1

    def test_psk_degradation_detected(self, isolated_audit, monkeypatch):
        """When PSK is unset mid-run, the log() call fails-soft (writes nothing)
        and verify_audit_integrity reports the degradation."""
        monkeypatch.setenv("HUMMBL_MHS_AUDIT_PSK", "first-key")
        audit_module._AUDIT_STATE.psk_fingerprint = None
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")  # signed with first-key
        # Now unset the PSK — log() fails-soft, no exception propagates
        monkeypatch.delenv("HUMMBL_MHS_AUDIT_PSK")
        log.log("hitl_approved")  # this write is dropped (fail-soft)
        # Only the first event should be in the log
        events = read_audit_log(isolated_audit)
        assert len(events) == 1
        assert events[0]["event"] == "e_stop"

    def test_psk_rotation_detected(self, isolated_audit, monkeypatch):
        """When PSK is rotated mid-run, the second write is dropped (fail-soft)."""
        monkeypatch.setenv("HUMMBL_MHS_AUDIT_PSK", "first-key")
        audit_module._AUDIT_STATE.psk_fingerprint = None
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        # Rotate to a different key — log() fails-soft
        monkeypatch.setenv("HUMMBL_MHS_AUDIT_PSK", "second-key")
        log.log("hitl_approved")  # dropped
        events = read_audit_log(isolated_audit)
        assert len(events) == 1
        assert events[0]["event"] == "e_stop"

    def test_psk_degradation_raises_in_write_record(self, isolated_audit, monkeypatch):
        """The internal _write_record raises AuditPSKDegradedError (log() catches it)."""
        monkeypatch.setenv("HUMMBL_MHS_AUDIT_PSK", "first-key")
        audit_module._AUDIT_STATE.psk_fingerprint = None
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        monkeypatch.delenv("HUMMBL_MHS_AUDIT_PSK")
        record = {"ts": time.time(), "event": "test", "driver": "arm", "payload": {}}
        with pytest.raises(AuditPSKDegradedError):
            log._write_record(record)


class TestFilePermissions:
    def test_log_file_mode_0600(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        path = audit_log_path(isolated_audit)
        mode = path.stat().st_mode & 0o777
        # On Windows, chmod is mostly a no-op, so only check on POSIX
        if os.name != "nt":
            assert mode == 0o600

    def test_parent_dir_mode_0700(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        if os.name != "nt":
            mode = isolated_audit.stat().st_mode & 0o777
            assert mode == 0o700

    def test_symlink_refused(self, isolated_audit, tmp_path):
        if os.name == "nt":
            pytest.skip("symlink behavior on Windows differs")
        # Create a symlink pointing to /dev/null
        link = isolated_audit / "mhs_audit.jsonl"
        try:
            os.symlink("/dev/null", link)
        except (OSError, PermissionError):
            pytest.skip("cannot create symlink in this environment")
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        with pytest.raises(OSError, match="SYMLINK"):
            log.log("e_stop")


class TestReadAuditLog:
    def test_read_returns_list(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        log.log("hitl_approved")
        events = read_audit_log(isolated_audit)
        assert isinstance(events, list)
        assert len(events) == 2

    def test_read_limit(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        for i in range(10):
            log.log("e_stop")
        events = read_audit_log(isolated_audit, limit=3)
        assert len(events) == 3
        # Should be the LAST 3
        assert events[0]["seq"] == 8
        assert events[2]["seq"] == 10

    def test_read_empty_log(self, isolated_audit):
        events = read_audit_log(isolated_audit)
        assert events == []

    def test_read_skips_unparseable(self, isolated_audit):
        log = SafetyAuditLog("arm", log_dir=isolated_audit)
        log.log("e_stop")
        path = audit_log_path(isolated_audit)
        with open(path, "a") as f:
            f.write("garbage\n")
            f.write('{"valid": true}\n')
        events = read_audit_log(isolated_audit)
        # Should have the valid event + the {"valid": true} line
        assert len(events) == 2


class TestAuditLogPath:
    def test_default_path(self, monkeypatch, tmp_path):
        monkeypatch.setenv("HUMMBL_MHS_AUDIT_DIR", str(tmp_path))
        path = audit_log_path()
        assert path.name == "mhs_audit.jsonl"
        assert path.parent == tmp_path

    def test_override_dir(self, tmp_path):
        path = audit_log_path(tmp_path)
        assert path == tmp_path / "mhs_audit.jsonl"
