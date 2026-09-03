"""Shared base for MHS drivers.

Defines the common interface and safety-layer primitives that every MHS driver
builds on. The 5-layer safety stack (modeled on Gently's architecture):

    Layer 0 — constants: safety limits as module-level constants, no setter
    Layer 1 — backend validation: backend-specific param checks before device I/O
    Layer 2 — firmware fence: push limits to firmware at boot (optional, per-device)
    Layer 3 — MCP handler validation: validate inputs at the tool/API boundary
    Layer 4 — tool scope / HITL: irreversible actions require human approval

The safety core (Layers 0-1, 4) is stdlib-only and fully testable without any
MCP dependency. The MCP server (Layer 3) is a thin adapter that calls into the
driver's validated methods.

Design rules (from ancestor research):
- Safety limits are constants, not config (Gently stage.py pattern).
- Fail-closed teardown: disconnect() drops the handle; post-teardown RPC errors,
  never silent success (Strands pattern).
- Honest stop reporting: report what was halted, not that you halted (Strands).
- HITL gate for irreversible actions; e-stops bypass HITL always.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Optional

from drivers.safety.audit import SafetyAuditLog


class SafetyViolation(Exception):
    """A safety limit was violated. Non-recoverable — the call is refused."""


class HITLRequired(Exception):
    """An irreversible action needs human-in-the-loop approval before proceeding.

    Carries the action description so a caller (MCP handler, CLI, test) can
    surface it to a human and re-issue with approval=True.
    """

    def __init__(self, action: str, detail: str = ""):
        self.action = action
        self.detail = detail
        super().__init__(f"HITL approval required for {action}: {detail}")


class DriverStatus(Enum):
    """Driver connection state."""
    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    ERROR = "error"


@dataclass
class DriverHealth:
    """Health snapshot reported by get_status()."""
    name: str
    status: DriverStatus
    backend: str
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status.value,
            "backend": self.backend,
            "detail": self.detail,
        }


@dataclass
class HITLGate:
    """Layer 4 — human-in-the-loop approval gate for irreversible actions.

    A driver declares which actions are irreversible (need HITL). The MCP
    handler checks approval before calling the driver method. E-stops and
    read-only operations bypass the gate unconditionally.
    """
    irreversible_actions: set[str] = field(default_factory=set)

    def check(self, action: str, approved: bool = False) -> None:
        """Raise HITLRequired if action is irreversible and not approved."""
        if action in self.irreversible_actions and not approved:
            raise HITLRequired(action, f"{action} is marked irreversible")


class BaseMHSDriver(ABC):
    """Base class for MHS drivers. Subclasses implement backend-specific logic.

    The driver owns Layers 0-1 and 4. Layer 2 (firmware fence) is optional and
    implemented by subclasses that have firmware to push to. Layer 3 (MCP handler
    validation) lives in the MCP server adapter, not here — it validates at the
    API boundary before calling these methods.
    """

    #: Layer 0 — driver name (set by subclass)
    name: str = "base"

    #: Layer 4 — which actions require HITL approval (set by subclass)
    irreversible_actions: set[str] = set()

    def __init__(self, backend_name: str = "mock", audit_log: SafetyAuditLog | None = None):
        self._backend_name = backend_name
        self._status = DriverStatus.DISCONNECTED
        self._connected = False
        self._hitl = HITLGate(irreversible_actions=self.irreversible_actions)
        self._audit = audit_log or SafetyAuditLog(self.name)

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def health(self) -> DriverHealth:
        return DriverHealth(
            name=self.name,
            status=self._status,
            backend=self._backend_name,
        )

    # --- Lifecycle (fail-closed teardown pattern) ---------------------------

    def connect(self) -> DriverHealth:
        """Connect to the backend. Subclasses implement _connect()."""
        if self._connected:
            return self.health
        self._connect()
        self._connected = True
        self._status = DriverStatus.CONNECTED
        self._audit.log("connect", {"backend": self._backend_name})
        return self.health

    def disconnect(self) -> None:
        """Fail-closed teardown. After this, any RPC must error, not silently succeed."""
        if not self._connected:
            return
        self._disconnect()
        self._connected = False
        self._status = DriverStatus.DISCONNECTED
        self._audit.log("disconnect")

    def _ensure_connected(self) -> None:
        """Raise if not connected. Post-teardown RPC must error, not silently succeed."""
        if not self._connected:
            raise SafetyViolation(f"{self.name} is not connected — call connect() first")

    # --- HITL (Layer 4) -----------------------------------------------------

    def check_hitl(self, action: str, approved: bool = False) -> None:
        """Check whether an action needs human approval. Raises HITLRequired if so."""
        self._hitl.check(action, approved)
        if action in self.irreversible_actions:
            self._audit.log(
                "hitl_approved" if approved else "hitl_required",
                {"action": action},
            )

    # --- Abstract methods (implemented by subclass) -------------------------

    @abstractmethod
    def _connect(self) -> None:
        """Backend-specific connect logic."""

    @abstractmethod
    def _disconnect(self) -> None:
        """Backend-specific disconnect logic. Must release all handles."""

    @abstractmethod
    def discover(self) -> dict[str, Any]:
        """Discover available devices. Returns a dict of device info."""

    @abstractmethod
    def get_reference_file(self) -> dict[str, Any]:
        """Generate the MHS reference file (natural-language tags + schema)."""

    def get_status(self) -> DriverHealth:
        """Report driver health."""
        return self.health
