"""SO-101 Simulation Twin & Hardware Calibration Safety Guard (FW-PHYS-SO101-01).

Separates approximate simulation kinematics from measured physical-hardware safety
enforcement so approximate default DH link lengths can never be used silently
to certify real hardware trajectories. Stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .kinematics import LINK_LENGTHS, WORKSPACE_ENVELOPE, Position3D

CalibrationMode = Literal["SIMULATION_APPROXIMATE", "MEASURED_HARDWARE"]


@dataclass(frozen=True)
class ArmCalibrationProfile:
    mode: CalibrationMode
    link_lengths: dict[str, float]
    workspace_envelope: dict[str, tuple[float, float]]
    calibration_receipt: str | None = None

    def assert_safe_for_target(self, target: Literal["simulation", "hardware"]) -> None:
        if target == "hardware":
            if self.mode != "MEASURED_HARDWARE" or not self.calibration_receipt:
                raise PermissionError(
                    "Fail-closed K14 guard: hardware safety enforcement requires "
                    "mode='MEASURED_HARDWARE' and a recorded calibration_receipt."
                )
        for key in ("L1", "L2", "L3", "L4"):
            val = self.link_lengths.get(key, 0.0)
            if not isinstance(val, (int, float)) or val <= 0.0:
                raise ValueError(f"Invalid link length {key}={val!r}")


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
    violations: list[str] = []
    for axis in ("x", "y", "z"):
        lo, hi = envelope[axis]
        val = getattr(pos, axis)
        if val < lo or val > hi:
            violations.append(f"{axis}={val:.4f} outside [{lo:.4f}, {hi:.4f}]")
    return (len(violations) == 0), violations
