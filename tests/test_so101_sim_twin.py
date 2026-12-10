"""Tests for SO-101 simulation twin and fail-closed hardware calibration guard (FW-PHYS-SO101-01)."""
from __future__ import annotations

import pytest
from drivers.arm.kinematics import Position3D
from drivers.arm.sim_twin import (
    ArmCalibrationProfile,
    default_simulation_profile,
    position_in_envelope,
)


def test_simulation_profile_blocks_real_hardware_enforcement_fail_closed() -> None:
    sim = default_simulation_profile()
    sim.assert_safe_for_target("simulation")
    with pytest.raises(PermissionError, match="K14"):
        sim.assert_safe_for_target("hardware")


def test_measured_hardware_profile_with_receipt_is_accepted_and_envelope_enforced() -> None:
    hw = ArmCalibrationProfile(
        mode="MEASURED_HARDWARE",
        link_lengths={"L1": 0.046, "L2": 0.101, "L3": 0.099, "L4": 0.061},
        workspace_envelope={"x": (-0.25, 0.25), "y": (-0.25, 0.25), "z": (0.0, 0.30)},
        calibration_receipt="cal-so101-2026-12-09-measured",
    )
    hw.assert_safe_for_target("hardware")
    ok, v = position_in_envelope(Position3D(0.1, 0.1, 0.15), hw.workspace_envelope)
    assert ok is True and v == []
    bad_ok, bad_v = position_in_envelope(Position3D(0.0, 0.0, -0.02), hw.workspace_envelope)
    assert bad_ok is False and len(bad_v) == 1
