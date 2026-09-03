"""Integration test — multi-device workflow across all 3 MHS drivers.

Simulates an agent discovering and operating GPIO + Camera + Arm together,
all governed by the 5-layer safety stack. Verifies that:
- All 3 drivers can coexist (no shared-state interference)
- An agent can discover all devices and read all reference files
- Read-only operations work across all drivers without HITL
- HITL gates enforce correctly for irreversible actions on each driver
- E-stops (arm stop, camera stop_video) bypass HITL
- Fail-closed teardown works for all drivers
"""

from __future__ import annotations

import pytest

from drivers.arm import ArmDriver, JOINT_NAMES as ARM_JOINTS, MockArmBackend
from drivers.camera import CameraDriver, MockCameraBackend
from drivers.gpio import GPIODriver, MockGPIOBackend


@pytest.fixture
def fleet():
    """All 3 drivers connected with mock backends."""
    gpio = GPIODriver(backend=MockGPIOBackend())
    camera = CameraDriver(backend=MockCameraBackend())
    arm = ArmDriver(backend=MockArmBackend())
    gpio.connect()
    camera.connect()
    arm.connect()
    return {"gpio": gpio, "camera": camera, "arm": arm}


class TestMultiDeviceDiscovery:
    def test_all_drivers_connected(self, fleet):
        assert fleet["gpio"].is_connected
        assert fleet["camera"].is_connected
        assert fleet["arm"].is_connected

    def test_all_drivers_discoverable(self, fleet):
        gpio_disc = fleet["gpio"].discover()
        cam_disc = fleet["camera"].discover()
        arm_disc = fleet["arm"].discover()
        assert gpio_disc["driver"] == "gpio"
        assert cam_disc["driver"] == "camera"
        assert arm_disc["driver"] == "arm"

    def test_all_reference_files_generated(self, fleet):
        gpio_ref = fleet["gpio"].get_reference_file()
        cam_ref = fleet["camera"].get_reference_file()
        arm_ref = fleet["arm"].get_reference_file()
        for ref in (gpio_ref, cam_ref, arm_ref):
            assert "driver" in ref
            assert "safety_tags" in ref
            assert "capabilities" in ref
            assert "schema" in ref


class TestReadOnlyWorkflow:
    def test_agent_can_read_all_devices(self, fleet):
        """An agent reads GPIO pin, camera pose (none), arm pose — all read-only."""
        # GPIO: export and read a pin
        fleet["gpio"].export_pin(4)
        pin_val = fleet["gpio"].read_pin(4)
        assert "value" in pin_val

        # Camera: list modes (read-only)
        modes = fleet["camera"].list_modes()
        assert "modes" in modes

        # Arm: get pose (read-only)
        pose = fleet["arm"].get_pose()
        assert "joints" in pose
        assert set(pose["joints"].keys()) == set(ARM_JOINTS)

    def test_camera_capture_no_hitl(self, fleet):
        """Camera capture is read-only — no HITL needed."""
        result = fleet["camera"].capture_still()
        assert "width" in result


class TestHITLEnforcementAcrossDrivers:
    def test_gpio_write_needs_hitl(self, fleet):
        from drivers.base import HITLRequired
        fleet["gpio"].export_pin(4)
        fleet["gpio"].set_mode(4, "out", approved=True)
        with pytest.raises(HITLRequired):
            fleet["gpio"].write_pin(4, 1)

    def test_arm_move_needs_hitl(self, fleet):
        from drivers.base import HITLRequired
        target = {name: 0.0 for name in ARM_JOINTS}
        with pytest.raises(HITLRequired):
            fleet["arm"].move_to(target)

    def test_camera_no_hitl_for_capture(self, fleet):
        """Camera is read-only — no HITL for any operation."""
        # This should NOT raise HITLRequired
        fleet["camera"].capture_still()
        fleet["camera"].start_video(duration=0.5)


class TestEstopsBypassHITL:
    def test_arm_stop_no_hitl(self, fleet):
        """Arm e-stop bypasses HITL — always available."""
        result = fleet["arm"].stop()
        assert result["stopped"] is True

    def test_camera_stop_video_no_hitl(self, fleet):
        """Camera stop_video bypasses HITL — always available."""
        start = fleet["camera"].start_video(duration=10.0)
        stop = fleet["camera"].stop_video(start["task_id"])
        assert stop["stopped"] is True


class TestFailClosedTeardownAll:
    def test_all_drivers_disconnect_cleanly(self, fleet):
        """All 3 drivers disconnect without error, then RPC raises."""
        from drivers.base import SafetyViolation
        fleet["gpio"].disconnect()
        fleet["camera"].disconnect()
        fleet["arm"].disconnect()
        with pytest.raises(SafetyViolation):
            fleet["gpio"].read_pin(4)
        with pytest.raises(SafetyViolation):
            fleet["camera"].capture_still()
        with pytest.raises(SafetyViolation):
            fleet["arm"].get_pose()

    def test_reconnect_all(self, fleet):
        fleet["gpio"].disconnect()
        fleet["camera"].disconnect()
        fleet["arm"].disconnect()
        fleet["gpio"].connect()
        fleet["camera"].connect()
        fleet["arm"].connect()
        assert all(d.is_connected for d in fleet.values())


class TestSafetyLayerCoverage:
    """Verify each driver implements the layers it claims."""

    def test_gpio_has_layer0_constants(self, fleet):
        from drivers.gpio import GPIO_PINS, RESERVED_PINS
        assert RESERVED_PINS.issubset(GPIO_PINS)

    def test_camera_has_layer0_limits(self, fleet):
        from drivers.camera import MAX_RESOLUTION, MAX_FPS
        assert MAX_RESOLUTION[0] > 0
        assert MAX_FPS > 0

    def test_arm_has_layer0_joint_limits(self, fleet):
        from drivers.arm import JOINT_LIMITS
        assert len(JOINT_LIMITS) == 6
        for name, limits in JOINT_LIMITS.items():
            assert limits["min"] < limits["max"]

    def test_arm_has_layer2_firmware_fence(self):
        """Arm pushes firmware limits at connect (Layer 2)."""
        backend = MockArmBackend()
        driver = ArmDriver(backend=backend)
        driver.connect()
        assert backend.firmware_limits_pushed is True

    def test_all_drivers_have_hitl_actions_defined(self, fleet):
        """Each driver declares which actions need HITL."""
        # GPIO: write_pin, set_mode, unexport_pin
        assert "write_pin" in fleet["gpio"].irreversible_actions
        # Arm: move_to, move_relative, open/close_gripper
        assert "move_to" in fleet["arm"].irreversible_actions
        # Camera: read-only, no HITL actions
        assert fleet["camera"].irreversible_actions == set()
