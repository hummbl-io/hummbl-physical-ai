"""Safety infrastructure for MHS drivers.

Contains the tamper-evident audit log (extracted from Strands Robots' mesh
audit pattern) and shared safety utilities.

The audit log is the forensic trail for safety-critical events: HITL approvals,
e-stops, command rejections, firmware fence pushes, and connect/disconnect.
"""

from drivers.safety.audit import (
    AuditPSKDegradedError,
    SafetyAuditLog,
    audit_log_path,
    read_audit_log,
    verify_audit_integrity,
)

__all__ = [
    "AuditPSKDegradedError",
    "SafetyAuditLog",
    "audit_log_path",
    "read_audit_log",
    "verify_audit_integrity",
]
