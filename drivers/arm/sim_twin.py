"""SO-101 simulation profile and explicit metadata checks (FW-PHYS-SO101-01).

These checks apply only where a caller invokes them. They do not verify a
calibration receipt, certify a trajectory, or control a hardware driver.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .kinematics import (
    LINK_LENGTHS,
    WORKSPACE_ENVELOPE,
    Position3D,
    _envelope_errors,
    _finite_number,
    _workspace_violations,
)

CalibrationMode = Literal["SIMULATION_APPROXIMATE", "MEASURED_HARDWARE"]


@dataclass(frozen=True)
class ArmCalibrationProfile:
    mode: CalibrationMode
    link_lengths: dict[str, float]
    workspace_envelope: dict[str, tuple[float, float]]
    calibration_receipt: str | None = None

    def assert_safe_for_target(self, target: Literal["simulation", "hardware"]) -> None:
        """Validate profile metadata for the caller's explicitly selected target."""
        if target not in ("simulation", "hardware"):
            raise ValueError("Unknown calibration target")
        if self.mode not in ("SIMULATION_APPROXIMATE", "MEASURED_HARDWARE"):
            raise ValueError("Unknown calibration mode")
        if target == "hardware":
            if (
                self.mode != "MEASURED_HARDWARE"
                or not isinstance(self.calibration_receipt, str)
                or not self.calibration_receipt.strip()
            ):
                raise PermissionError(
                    "Fail-closed K14 guard: hardware safety enforcement requires "
                    "mode='MEASURED_HARDWARE' and a recorded calibration_receipt."
                )
        for key in ("L1", "L2", "L3", "L4"):
            val = self.link_lengths.get(key, 0.0)
            if not _finite_number(val) or val <= 0.0:
                raise ValueError(f"Invalid link length {key}")
        errors = _envelope_errors(self.workspace_envelope)
        if errors:
            raise ValueError(", ".join(errors))


def default_simulation_profile() -> ArmCalibrationProfile:
    """Return an explicit simulation-only profile using approximate SO-101 link lengths."""
    return ArmCalibrationProfile(
        mode="SIMULATION_APPROXIMATE",
        link_lengths=dict(LINK_LENGTHS),
        workspace_envelope=dict(WORKSPACE_ENVELOPE),
        calibration_receipt=None,
    )


def position_in_envelope(
    pos: Position3D,
    envelope: dict[str, tuple[float, float]] = WORKSPACE_ENVELOPE,
) -> tuple[bool, list[str]]:
    """Return all violations using the same checks as the Cartesian helper."""
    violations = _workspace_violations(pos, envelope)
    return not violations, violations
