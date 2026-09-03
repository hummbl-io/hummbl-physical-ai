"""Tests for the generic MHS read/write primitives."""

from __future__ import annotations

import pytest

from drivers.mhs_primitives import read, write
from drivers.gpio import GPIODriver, MockGPIOBackend
from drivers.camera import CameraDriver, MockCameraBackend
from drivers.arm import ArmDriver, MockArmBackend
from drivers.base import SafetyViolation, HITLRequired


@pytest.fixture
def gpio():
    d = GPIODriver(backend=MockGPIOBackend())
    d.connect()
    return d


@pytest.fixture
def camera():
    d = CameraDriver(backend=MockCameraBackend())
    d.connect()
    return d


@pytest.fixture
def arm():
    d = ArmDriver(backend=MockArmBackend())
    d.connect()
    return d


class TestGPIORead:
    def test_read_pin(self, gpio):
        result = read(gpio, "pin:4")
        assert "value" in result
        assert "pin" in result

    def test_read_discover(self, gpio):
        result = read(gpio, "discover")
        assert "driver" in result
        assert result["driver"] == "gpio"

    def test_read_unknown_param(self, gpio):
        with pytest.raises(ValueError, match="unknown read param"):
            read(gpio, "bogus")


class TestGPIOWrite:
    def test_write_pin(self, gpio):
        # First export, then set mode to out, then write
        gpio.export_pin(4)
        write(gpio, "mode:pin:4", "out", approved=True)
        result = write(gpio, "pin:4", 1, approved=True)
        assert "value" in result

    def test_write_pin_without_approval_raises_hitl(self, gpio):
        gpio.export_pin(4)
        write(gpio, "mode:pin:4", "out", approved=True)
        with pytest.raises(HITLRequired):
            write(gpio, "pin:4", 1, approved=False)

    def test_write_mode(self, gpio):
        result = write(gpio, "mode:pin:4", "out", approved=True)
        assert "pin" in result

    def test_write_unknown_param(self, gpio):
        with pytest.raises(ValueError, match="unknown write param"):
            write(gpio, "bogus", 1, approved=True)


class TestCameraRead:
    def test_read_modes(self, camera):
        result = read(camera, "modes")
        assert "modes" in result

    def test_read_discover(self, camera):
        result = read(camera, "discover")
        assert result["driver"] == "camera"


class TestCameraWrite:
    def test_camera_is_read_only(self, camera):
        with pytest.raises(ValueError, match="read-only"):
            write(camera, "anything", 1, approved=True)


class TestArmRead:
    def test_read_pose(self, arm):
        result = read(arm, "pose")
        assert "joints" in result

    def test_read_discover(self, arm):
        result = read(arm, "discover")
        assert result["driver"] == "arm"


class TestArmWrite:
    def test_write_pose(self, arm):
        target = {
            "shoulder_pan": 0, "shoulder_lift": 0, "elbow_flex": 0,
            "wrist_flex": 0, "wrist_roll": 0, "gripper": 0,
        }
        result = write(arm, "pose", target, approved=True)
        assert "target_safe" in result

    def test_write_pose_relative(self, arm):
        deltas = {"shoulder_pan": 5}
        result = write(arm, "pose:relative", deltas, approved=True)
        assert "deltas_requested" in result or "target_safe" in result

    def test_write_gripper_open(self, arm):
        result = write(arm, "gripper:open", None, approved=True)
        assert "gripper" in result

    def test_write_gripper_close(self, arm):
        result = write(arm, "gripper:close", None, approved=True)
        assert "gripper" in result

    def test_write_pose_without_approval_raises_hitl(self, arm):
        target = {
            "shoulder_pan": 0, "shoulder_lift": 0, "elbow_flex": 0,
            "wrist_flex": 0, "wrist_roll": 0, "gripper": 0,
        }
        with pytest.raises(HITLRequired):
            write(arm, "pose", target, approved=False)

    def test_write_unknown_param(self, arm):
        with pytest.raises(ValueError, match="unknown write param"):
            write(arm, "bogus", 1, approved=True)


class TestUnknownDriver:
    def test_unknown_driver_read(self):
        from drivers.base import BaseMHSDriver
        # Create a minimal driver with an unknown name
        class FakeDriver(BaseMHSDriver):
            name = "fake"
            def _connect(self): pass
            def _disconnect(self): pass
            def discover(self): return {}
            def get_reference_file(self): return {}
        d = FakeDriver()
        d.connect()
        with pytest.raises(ValueError, match="Unknown driver"):
            read(d, "anything")
