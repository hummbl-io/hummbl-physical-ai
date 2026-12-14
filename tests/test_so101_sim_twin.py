"""Tests for SO-101 simulation twin and fail-closed hardware calibration guard (FW-PHYS-SO101-01)."""
from __future__ import annotations

from dataclasses import replace
import math

import pytest

from drivers.arm.kinematics import Position3D, check_reach, check_workspace_envelope
from drivers.arm.sim_twin import (
    ArmCalibrationProfile,
    default_simulation_profile,
    position_in_envelope,
)


def test_simulation_profile_rejects_a_hardware_target() -> None:
    sim = default_simulation_profile()
    sim.assert_safe_for_target("simulation")
    with pytest.raises(PermissionError, match="K14"):
        sim.assert_safe_for_target("hardware")


def test_measured_profile_metadata_and_explicit_envelope_checks() -> None:
    hw = ArmCalibrationProfile(
        mode="MEASURED_HARDWARE",
        link_lengths={"L1": 0.046, "L2": 0.101, "L3": 0.099, "L4": 0.061},
        workspace_envelope={"x": (-0.25, 0.25), "y": (-0.25, 0.25), "z": (0.0, 0.30)},
        calibration_receipt="synthetic-test-receipt",
    )
    hw.assert_safe_for_target("hardware")
    ok, v = position_in_envelope(Position3D(0.1, 0.1, 0.15), hw.workspace_envelope)
    assert ok is True and v == []
    bad_ok, bad_v = position_in_envelope(Position3D(0.0, 0.0, -0.02), hw.workspace_envelope)
    assert bad_ok is False and len(bad_v) == 1


@pytest.mark.parametrize("axis", ["x", "y", "z"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_nonfinite_coordinate_is_never_in_bounds(axis, bad):
    bad_position = replace(Position3D(0.0, 0.0, 0.1), **{axis: bad})
    ok, violations = position_in_envelope(bad_position)
    assert not ok and any(axis in msg for msg in violations)
    assert not check_workspace_envelope(bad_position)[0]
    assert not check_reach(bad_position)[0]


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, True, 0.0, -1.0])
def test_invalid_link_and_reach_limit_are_refused(bad):
    profile = default_simulation_profile()
    profile = replace(profile, link_lengths={**profile.link_lengths, "L2": bad})
    with pytest.raises(ValueError, match="L2"):
        profile.assert_safe_for_target("simulation")
    assert not check_reach(Position3D(0.0, 0.0, 0.0), bad)[0]


@pytest.mark.parametrize("invalid", [(math.nan, 1), (-1, math.inf), (1, -1), (0,), None])
def test_invalid_envelope_is_refused_by_profile_and_both_position_checks(invalid):
    profile = default_simulation_profile()
    bounds = {**profile.workspace_envelope, "x": invalid}
    point = Position3D(0.0, 0.0, 0.1)
    assert not position_in_envelope(point, bounds)[0]
    assert not check_workspace_envelope(point, bounds)[0]
    with pytest.raises(ValueError, match="x"):
        replace(profile, workspace_envelope=bounds).assert_safe_for_target("simulation")


def test_incomplete_envelope_cannot_silently_fall_back_to_defaults():
    point = Position3D(0.0, 0.0, 0.1)
    for bounds in ({}, {"x": (-1.0, 1.0)}):
        assert not position_in_envelope(point, bounds)[0]
        assert not check_workspace_envelope(point, bounds)[0]


@pytest.mark.parametrize("receipt", [None, "", "   "])
def test_hardware_metadata_requires_nonblank_receipt(receipt):
    profile = replace(default_simulation_profile(), mode="MEASURED_HARDWARE", calibration_receipt=receipt)
    with pytest.raises(PermissionError, match="K14"):
        profile.assert_safe_for_target("hardware")


def test_unknown_target_or_calibration_mode_is_refused():
    profile = default_simulation_profile()
    with pytest.raises(ValueError):
        profile.assert_safe_for_target("unknown")
    with pytest.raises(ValueError):
        replace(profile, mode="unknown").assert_safe_for_target("simulation")


def test_position_reports_all_bad_axes_and_includes_boundaries():
    envelope = {axis: (-1.0, 1.0) for axis in ("x", "y", "z")}
    assert position_in_envelope(Position3D(-1, 0, 1), envelope) == (True, [])
    ok, issues = position_in_envelope(Position3D(math.nan, 2, -2), envelope)
    assert not ok and len(issues) == 3
