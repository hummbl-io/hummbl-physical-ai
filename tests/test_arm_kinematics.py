"""Tests for the SO-101 forward kinematics and Cartesian safety envelope."""

from __future__ import annotations

import math

import pytest

from drivers.arm.kinematics import (
    LINK_LENGTHS,
    MAX_REACH,
    Position3D,
    JointAngles,
    WORKSPACE_ENVELOPE,
    check_reach,
    check_workspace_envelope,
    compute_workspace_sweep,
    forward_kinematics,
    validate_pose_cartesian,
)


class TestPosition3D:
    def test_origin(self):
        p = Position3D(0, 0, 0)
        assert p.x == 0
        assert p.y == 0
        assert p.z == 0

    def test_distance_from_origin(self):
        p = Position3D(1, 0, 0)
        assert p.distance_from(Position3D(0, 0, 0)) == pytest.approx(1.0)

    def test_distance_3d(self):
        p1 = Position3D(1, 2, 3)
        p2 = Position3D(4, 6, 3)
        # distance = sqrt(9 + 16 + 0) = 5
        assert p1.distance_from(p2) == pytest.approx(5.0)

    def test_as_dict(self):
        p = Position3D(1.5, 2.5, 3.5)
        d = p.as_dict()
        assert d == {"x": 1.5, "y": 2.5, "z": 3.5}


class TestJointAngles:
    def test_from_dict_full(self):
        d = {
            "shoulder_pan": 10, "shoulder_lift": 20, "elbow_flex": 30,
            "wrist_flex": 40, "wrist_roll": 50, "gripper": 60,
        }
        ja = JointAngles.from_dict(d)
        assert ja.shoulder_pan == 10
        assert ja.gripper == 60

    def test_from_dict_partial(self):
        ja = JointAngles.from_dict({"shoulder_pan": 10})
        assert ja.shoulder_pan == 10
        assert ja.shoulder_lift == 0.0
        assert ja.gripper == 0.0


class TestForwardKinematics:
    def test_zero_pose(self):
        """All joints at 0 — arm points straight forward horizontally."""
        ja = JointAngles(0, 0, 0, 0)
        pos = forward_kinematics(ja)
        # r = L2 + L3 + L4 = 0.260, z = L1 = 0.045
        # pan=0 so x = r, y = 0
        assert pos.x == pytest.approx(0.260, abs=1e-3)
        assert pos.y == pytest.approx(0.0, abs=1e-6)
        assert pos.z == pytest.approx(0.045, abs=1e-3)

    def test_shoulder_pan_90(self):
        """Pan 90° — arm points along Y axis."""
        ja = JointAngles(shoulder_pan=90, shoulder_lift=0, elbow_flex=0, wrist_flex=0)
        pos = forward_kinematics(ja)
        assert pos.x == pytest.approx(0.0, abs=1e-6)
        assert pos.y == pytest.approx(0.260, abs=1e-3)
        assert pos.z == pytest.approx(0.045, abs=1e-3)

    def test_shoulder_pan_minus_90(self):
        ja = JointAngles(shoulder_pan=-90, shoulder_lift=0, elbow_flex=0, wrist_flex=0)
        pos = forward_kinematics(ja)
        assert pos.x == pytest.approx(0.0, abs=1e-6)
        assert pos.y == pytest.approx(-0.260, abs=1e-3)

    def test_shoulder_lift_90(self):
        """Lift 90° — arm points straight up."""
        ja = JointAngles(shoulder_pan=0, shoulder_lift=90, elbow_flex=0, wrist_flex=0)
        pos = forward_kinematics(ja)
        # r = 0, z = L1 + L2 + L3 + L4 = 0.305
        assert pos.x == pytest.approx(0.0, abs=1e-6)
        assert pos.z == pytest.approx(0.305, abs=1e-3)

    def test_wrist_roll_does_not_affect_position(self):
        """wrist_roll changes orientation, not position."""
        ja1 = JointAngles(0, 0, 0, 0, wrist_roll=0)
        ja2 = JointAngles(0, 0, 0, 0, wrist_roll=45)
        pos1 = forward_kinematics(ja1)
        pos2 = forward_kinematics(ja2)
        assert pos1.x == pytest.approx(pos2.x)
        assert pos1.y == pytest.approx(pos2.y)
        assert pos1.z == pytest.approx(pos2.z)

    def test_gripper_does_not_affect_position(self):
        ja1 = JointAngles(0, 0, 0, 0, gripper=0)
        ja2 = JointAngles(0, 0, 0, 0, gripper=100)
        pos1 = forward_kinematics(ja1)
        pos2 = forward_kinematics(ja2)
        assert pos1.x == pytest.approx(pos2.x)

    def test_elbow_flex_bends_arm(self):
        """Elbow flex 90° — arm bends down, reducing forward reach."""
        ja = JointAngles(0, 0, 90, 0)
        pos = forward_kinematics(ja)
        # With elbow at 90°, the forearm points down
        # r = L2*cos(0) + L3*cos(90) + L4*cos(90) = 0.100 + 0 + 0 = 0.100
        # z = L1 + L2*sin(0) + L3*sin(90) + L4*sin(90) = 0.045 + 0 + 0.100 + 0.060 = 0.205
        assert pos.x == pytest.approx(0.100, abs=1e-3)
        assert pos.z == pytest.approx(0.205, abs=1e-3)


class TestWorkspaceEnvelope:
    def test_origin_in_envelope(self):
        ok, _ = check_workspace_envelope(Position3D(0, 0, 0))
        assert ok

    def test_far_outside_envelope(self):
        ok, reason = check_workspace_envelope(Position3D(10, 0, 0))
        assert not ok
        assert "x" in reason
        assert "above" in reason

    def test_below_envelope(self):
        ok, reason = check_workspace_envelope(Position3D(0, 0, -10))
        assert not ok
        assert "z" in reason
        assert "below" in reason

    def test_custom_envelope(self):
        custom = {"x": (-0.1, 0.1), "y": (-0.1, 0.1), "z": (0, 0.1)}
        ok, _ = check_workspace_envelope(Position3D(0.05, 0.05, 0.05), custom)
        assert ok
        ok, reason = check_workspace_envelope(Position3D(0.2, 0, 0), custom)
        assert not ok


class TestReachCheck:
    def test_within_reach(self):
        ok, _ = check_reach(Position3D(0.1, 0, 0.1))
        assert ok

    def test_beyond_reach(self):
        ok, reason = check_reach(Position3D(1.0, 0, 0))
        assert not ok
        assert "max reach" in reason

    def test_at_max_reach(self):
        ok, _ = check_reach(Position3D(MAX_REACH, 0, 0))
        assert ok  # at the boundary is OK


class TestValidatePoseCartesian:
    def test_safe_pose(self):
        ja = JointAngles(0, 0, 0, 0)  # straight forward, within envelope
        ok, reason, pos = validate_pose_cartesian(ja)
        assert ok
        assert reason == ""
        assert isinstance(pos, Position3D)

    def test_unsafe_pose_outside_envelope(self):
        # Pan 90° + full extension — y = 0.260, within envelope y max 0.30
        # But lift 90° (straight up) — z = 0.305, within z max 0.35
        # Let's find a pose outside the envelope:
        # Pan 0, lift -90 (arm down) — z = L1 - L2 - L3 - L4 = 0.045 - 0.260 = -0.215
        ja = JointAngles(0, -90, 0, 0)
        ok, reason, pos = validate_pose_cartesian(ja)
        assert not ok
        assert "z" in reason

    def test_position_returned_even_when_unsafe(self):
        ja = JointAngles(0, -90, 0, 0)
        ok, _, pos = validate_pose_cartesian(ja)
        assert not ok
        assert pos.z < 0  # below the base


class TestWorkspaceSweep:
    def test_sweep_returns_points(self):
        points = compute_workspace_sweep(n_samples=5)
        assert len(points) > 0
        assert all(isinstance(p, Position3D) for p in points)

    def test_sweep_points_within_envelope(self):
        points = compute_workspace_sweep(n_samples=5)
        for p in points:
            ok, _ = check_workspace_envelope(p)
            assert ok, f"point {p} outside envelope"

    def test_sweep_finds_forward_position(self):
        """The zero pose (straight forward) should be in the sweep results."""
        points = compute_workspace_sweep(n_samples=10)
        # Find a point near (0.260, 0, 0.045)
        zero_pos = forward_kinematics(JointAngles(0, 0, 0, 0))
        found = any(
            p.distance_from(zero_pos) < 0.05  # within 5cm of zero pose
            for p in points
        )
        assert found, "zero pose not found in workspace sweep"


class TestLinkLengthConstants:
    def test_link_lengths_are_positive(self):
        for name, length in LINK_LENGTHS.items():
            assert length > 0, f"{name} is not positive"

    def test_max_reach_includes_base_height(self):
        """MAX_REACH is measured from the base origin, so includes L1."""
        arm_reach = LINK_LENGTHS["L2"] + LINK_LENGTHS["L3"] + LINK_LENGTHS["L4"]
        expected = math.sqrt(arm_reach ** 2 + LINK_LENGTHS["L1"] ** 2)
        assert MAX_REACH == pytest.approx(expected)

    def test_envelope_contains_origin(self):
        for axis, (lo, hi) in WORKSPACE_ENVELOPE.items():
            assert lo <= 0 <= hi, f"{axis} envelope doesn't contain origin"

    def test_envelope_x_symmetric(self):
        lo, hi = WORKSPACE_ENVELOPE["x"]
        assert lo == -hi  # symmetric left/right

    def test_envelope_y_symmetric(self):
        lo, hi = WORKSPACE_ENVELOPE["y"]
        assert lo == -hi
