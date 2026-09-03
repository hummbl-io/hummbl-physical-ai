"""Tests for the SO-101 arm MHS driver — 5-layer safety stack.

ALL motion is irreversible → HITL required. stop (e-stop) bypasses HITL.
get_pose is read-only → no HITL. Relative motion is capped (LeRobot pattern).
"""

from __future__ import annotations

import pytest

from drivers.base import HITLRequired, SafetyViolation
from drivers.arm import (
    ArmDriver,
    JOINT_LIMITS,
    JOINT_NAMES,
    MAX_RELATIVE_MOTION_DEG,
    MockArmBackend,
)
from drivers.arm.mcp_server import build_arm_tools


@pytest.fixture
def driver():
    d = ArmDriver(backend=MockArmBackend())
    d.connect()
    return d


def _home_pose() -> dict[str, float]:
    """A valid home pose — all joints at 0, gripper at 0."""
    return {name: 0.0 for name in JOINT_NAMES}


# === Layer 0: Joint limits ===

class TestLayer0JointLimits:
    def test_joint_count(self):
        assert len(JOINT_NAMES) == 6

    def test_gripper_uses_0_100_range(self):
        assert JOINT_LIMITS["gripper"]["min"] == 0.0
        assert JOINT_LIMITS["gripper"]["max"] == 100.0

    def test_body_joints_use_degrees(self):
        for name in JOINT_NAMES:
            if name == "gripper":
                continue
            assert JOINT_LIMITS[name]["min"] < 0  # symmetric around 0
            assert JOINT_LIMITS[name]["max"] > 0

    def test_move_exceeding_limit_rejected(self, driver):
        target = _home_pose()
        target["shoulder_pan"] = 180.0  # exceeds 90
        with pytest.raises(SafetyViolation, match="out of range"):
            driver.move_to(target, approved=True)

    def test_move_below_limit_rejected(self, driver):
        target = _home_pose()
        target["elbow_flex"] = -180.0  # exceeds -90
        with pytest.raises(SafetyViolation, match="out of range"):
            driver.move_to(target, approved=True)

    def test_gripper_exceeding_limit_rejected(self, driver):
        target = _home_pose()
        target["gripper"] = 150.0  # exceeds 100
        with pytest.raises(SafetyViolation, match="out of range"):
            driver.move_to(target, approved=True)

    def test_missing_joint_rejected(self, driver):
        target = {"shoulder_pan": 0.0}  # missing 5 joints
        with pytest.raises(SafetyViolation, match="missing joints"):
            driver.move_to(target, approved=True)

    def test_unknown_joint_rejected(self, driver):
        target = _home_pose()
        target["nonexistent"] = 0.0
        with pytest.raises(SafetyViolation, match="unknown joints"):
            driver.move_to(target, approved=True)


# === Layer 1: Relative motion cap (LeRobot pattern) ===

class TestLayer1RelativeMotionCap:
    def test_relative_motion_capped(self, driver):
        """A move exceeding MAX_RELATIVE_MOTION_DEG is clamped, not rejected."""
        target = _home_pose()
        target["shoulder_pan"] = MAX_RELATIVE_MOTION_DEG + 10.0  # exceeds cap
        result = driver.move_to(target, approved=True)
        assert result["clamped"] is True
        assert result["target_safe"]["shoulder_pan"] == MAX_RELATIVE_MOTION_DEG

    def test_small_move_not_clamped(self, driver):
        target = _home_pose()
        target["shoulder_pan"] = 10.0  # within cap
        result = driver.move_to(target, approved=True)
        assert result["clamped"] is False
        assert result["target_safe"]["shoulder_pan"] == 10.0

    def test_move_relative_capped(self, driver):
        deltas = {"shoulder_pan": MAX_RELATIVE_MOTION_DEG + 20.0}
        result = driver.move_relative(deltas, approved=True)
        assert result["clamped"] is True


# === Layer 2: Firmware fence ===

class TestLayer2FirmwareFence:
    def test_firmware_limits_pushed_on_connect(self):
        """Layer 2 — firmware limits are pushed to servos at boot."""
        backend = MockArmBackend()
        driver = ArmDriver(backend=backend)
        driver.connect()
        assert backend.firmware_limits_pushed is True


# === Layer 4: HITL gate ===

class TestLayer4HITL:
    def test_move_to_without_approval_rejected(self, driver):
        with pytest.raises(HITLRequired, match="move_to"):
            driver.move_to(_home_pose())

    def test_move_to_with_approval_succeeds(self, driver):
        result = driver.move_to(_home_pose(), approved=True)
        assert result["result"]["moved"] is True

    def test_move_relative_without_approval_rejected(self, driver):
        with pytest.raises(HITLRequired, match="move_relative"):
            driver.move_relative({"shoulder_pan": 5.0})

    def test_move_relative_with_approval_succeeds(self, driver):
        result = driver.move_relative({"shoulder_pan": 5.0}, approved=True)
        assert result["result"]["moved"] is True

    def test_open_gripper_without_approval_rejected(self, driver):
        with pytest.raises(HITLRequired, match="open_gripper"):
            driver.open_gripper()

    def test_open_gripper_with_approval(self, driver):
        result = driver.open_gripper(approved=True)
        assert result["gripper"] == 0.0

    def test_close_gripper_without_approval_rejected(self, driver):
        with pytest.raises(HITLRequired, match="close_gripper"):
            driver.close_gripper()

    def test_close_gripper_with_approval(self, driver):
        result = driver.close_gripper(approved=True)
        assert result["gripper"] == 100.0

    def test_get_pose_no_hitl_needed(self, driver):
        """Read-only operations do not need HITL."""
        result = driver.get_pose()
        assert "joints" in result

    def test_stop_no_hitl_needed(self, driver):
        """E-stop bypasses HITL — always available."""
        result = driver.stop()
        assert result["stopped"] is True


# === Honest stop reporting (Strands pattern) ===

class TestHonestStopReporting:
    def test_stop_reports_halted_joints(self, driver):
        """stop() reports what was halted, not just that it issued a stop."""
        result = driver.stop()
        assert "halted_joints" in result
        # Mock backend reports all joints if was_moving, empty if not
        assert isinstance(result["halted_joints"], list)


# === Fail-closed teardown ===

class TestFailClosedTeardown:
    def test_post_disconnect_raises(self, driver):
        driver.disconnect()
        with pytest.raises(SafetyViolation, match="not connected"):
            driver.get_pose()
        with pytest.raises(SafetyViolation, match="not connected"):
            driver.move_to(_home_pose(), approved=True)
        with pytest.raises(SafetyViolation, match="not connected"):
            driver.stop()

    def test_reconnect(self, driver):
        driver.disconnect()
        driver.connect()
        assert driver.is_connected
        driver.get_pose()


# === Discovery and reference file ===

class TestDiscoveryAndReference:
    def test_discover(self, driver):
        result = driver.discover()
        assert result["driver"] == "arm"
        assert result["arm_model"] == "SO-101"
        assert result["joint_count"] == 6
        assert "current_pose" in result
        assert set(result["joints"].keys()) == set(JOINT_NAMES)

    def test_reference_file(self, driver):
        ref = driver.get_reference_file()
        assert ref["driver"] == "arm"
        assert ref["arm_model"] == "SO-101"
        assert "safety_tags" in ref
        assert "joint_limits" in ref
        assert "hitl_actions" in ref
        assert "stop" == ref["estop_action"]

    def test_reference_file_lists_all_hitl_actions(self, driver):
        ref = driver.get_reference_file()
        actions = ref["hitl_actions"]
        assert "move_to" in actions
        assert "move_relative" in actions
        assert "open_gripper" in actions
        assert "close_gripper" in actions

    def test_reference_file_lists_relative_motion_limit(self, driver):
        ref = driver.get_reference_file()
        assert ref["max_relative_motion_deg"] == MAX_RELATIVE_MOTION_DEG


# === MCP tool adapter ===

class TestMCPToolAdapter:
    def test_build_tools_returns_all(self, driver):
        tools = build_arm_tools(driver)
        expected = {"discover", "get_pose", "move_to", "move_relative", "open_gripper", "close_gripper", "stop", "get_reference"}
        assert set(tools.keys()) == expected

    def test_tool_get_pose(self, driver):
        tools = build_arm_tools(driver)
        result = tools["get_pose"]["func"]()
        assert result["ok"] is True

    def test_tool_move_to_hitl_enforced(self, driver):
        tools = build_arm_tools(driver)
        result = tools["move_to"]["func"](target=_home_pose(), approved=False)
        assert "error" in result
        assert "HITL" in result["error"]

    def test_tool_move_to_with_approval(self, driver):
        tools = build_arm_tools(driver)
        result = tools["move_to"]["func"](target=_home_pose(), approved=True)
        assert result["ok"] is True

    def test_tool_stop_always_available(self, driver):
        """stop tool works without approval — e-stop."""
        tools = build_arm_tools(driver)
        result = tools["stop"]["func"]()
        assert result["ok"] is True
        assert result["data"]["stopped"] is True

    def test_tool_safety_violation_surfaced(self, driver):
        """Out-of-range target surfaces as error, not crash."""
        tools = build_arm_tools(driver)
        bad_target = _home_pose()
        bad_target["shoulder_pan"] = 999.0
        result = tools["move_to"]["func"](target=bad_target, approved=True)
        assert "error" in result
        assert "out of range" in result["error"]

    def test_tool_get_reference(self, driver):
        tools = build_arm_tools(driver)
        result = tools["get_reference"]["func"]()
        assert result["data"]["driver"] == "arm"


class TestCartesianEnvelope:
    """Tests for the optional Cartesian safety envelope (Layer 1 enhancement)."""

    @pytest.fixture
    def envelope_driver(self):
        d = ArmDriver(backend=MockArmBackend(), cartesian_envelope=True)
        d.connect()
        return d

    def test_envelope_rejects_unsafe_pose(self, envelope_driver):
        """A pose that puts the end-effector below the table is rejected."""
        target = _home_pose()
        # shoulder_lift -90 = arm straight down, z = L1 - L2 - L3 - L4 = -0.215
        target["shoulder_lift"] = -90.0
        with pytest.raises(SafetyViolation, match="Cartesian envelope"):
            envelope_driver.move_to(target, approved=True)

    def test_envelope_allows_safe_pose(self, envelope_driver):
        """A pose within the envelope is accepted."""
        target = _home_pose()  # all zeros — straight forward, within envelope
        result = envelope_driver.move_to(target, approved=True)
        assert "end_effector" in result
        assert result["end_effector"] is not None

    def test_envelope_reports_end_effector_position(self, envelope_driver):
        """The result includes the end-effector position when envelope is on."""
        target = _home_pose()
        result = envelope_driver.move_to(target, approved=True)
        assert result["end_effector"] is not None
        assert "x" in result["end_effector"]
        assert "y" in result["end_effector"]
        assert "z" in result["end_effector"]

    def test_envelope_off_by_default(self, driver):
        """Without cartesian_envelope=True, no end_effector in result."""
        target = _home_pose()
        result = driver.move_to(target, approved=True)
        assert result["end_effector"] is None

    def test_envelope_rejection_audited(self, envelope_driver):
        """A Cartesian envelope rejection is logged to the audit log."""
        target = _home_pose()
        target["shoulder_lift"] = -90.0
        try:
            envelope_driver.move_to(target, approved=True)
        except SafetyViolation:
            pass
        # The audit log should have a command_rejected event
        from drivers.safety.audit import read_audit_log
        events = read_audit_log()
        rejected = [e for e in events if e["event"] == "command_rejected"]
        assert len(rejected) >= 1
        assert "cartesian envelope" in rejected[-1]["payload"]["reason"]
