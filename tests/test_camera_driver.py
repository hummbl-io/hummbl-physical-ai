"""Tests for the Camera MHS driver — 5-layer safety stack.

Camera is read-only: no HITL for capture. Video tasks have a lifecycle
(start/get_status/stop). stop_video is always available (e-stop).
"""

from __future__ import annotations

import time

import pytest

from drivers.base import SafetyViolation
from drivers.camera import (
    CameraDriver,
    MAX_FPS,
    MAX_RESOLUTION,
    MAX_VIDEO_DURATION,
    MIN_FPS,
    MockCameraBackend,
    SENSOR_MODES,
    VALID_FORMATS,
)
from drivers.camera.mcp_server import build_camera_tools


@pytest.fixture
def driver():
    d = CameraDriver(backend=MockCameraBackend())
    d.connect()
    return d


# === Layer 0: Sensor limits ===

class TestLayer0Limits:
    def test_max_resolution_constant(self):
        assert MAX_RESOLUTION == (2592, 1944)

    def test_fps_range_valid(self):
        assert MIN_FPS < MAX_FPS

    def test_sensor_modes_nonempty(self):
        assert len(SENSOR_MODES) > 0

    def test_resolution_exceeds_max_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="exceeds max"):
            driver.capture_still(width=9999, height=9999)

    def test_zero_resolution_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="Invalid width"):
            driver.capture_still(width=0, height=100)

    def test_fps_too_high_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="Invalid fps"):
            driver.start_video(fps=120)

    def test_fps_too_low_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="Invalid fps"):
            driver.start_video(fps=0)

    def test_invalid_format_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="Invalid format"):
            driver.capture_still(fmt="bmp")

    def test_invalid_mode_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="Invalid mode_id"):
            driver.capture_still(mode_id=99)

    def test_duration_exceeds_max_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="exceeds max"):
            driver.start_video(duration=999)

    def test_zero_duration_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="Invalid duration"):
            driver.start_video(duration=0)


# === Layer 1: Backend operations (mock) ===

class TestLayer1BackendOps:
    def test_capture_still_defaults(self, driver):
        result = driver.capture_still()
        assert result["width"] == 1920
        assert result["height"] == 1080
        assert result["format"] == "jpeg"
        assert result["mock"] is True

    def test_capture_still_custom(self, driver):
        result = driver.capture_still(width=640, height=480, fmt="png", mode_id=4)
        assert result["width"] == 640
        assert result["format"] == "png"

    def test_list_modes(self, driver):
        result = driver.list_modes()
        assert len(result["modes"]) == len(SENSOR_MODES)
        for mode in result["modes"]:
            assert "mode_id" in mode
            assert "resolution" in mode
            assert "max_fps" in mode


# === Task lifecycle (video) ===

class TestVideoTaskLifecycle:
    def test_start_and_poll(self, driver):
        result = driver.start_video(duration=1.0)
        task_id = result["task_id"]
        assert result["status"] == "running"

        status = driver.get_video_status(task_id)
        assert status["task_id"] == task_id
        assert status["status"] in ("running", "completed")

    def test_stop_video(self, driver):
        result = driver.start_video(duration=10.0)
        task_id = result["task_id"]
        stop_result = driver.stop_video(task_id)
        assert stop_result["stopped"] is True
        assert stop_result["status"] == "stopped"

    def test_stop_nonexistent_task(self, driver):
        result = driver.stop_video("nonexistent")
        assert result["stopped"] is False

    def test_video_completes_after_duration(self, driver):
        result = driver.start_video(duration=0.1)
        task_id = result["task_id"]
        time.sleep(0.2)
        status = driver.get_video_status(task_id)
        assert status["status"] == "completed"


# === Fail-closed teardown ===

class TestFailClosedTeardown:
    def test_post_disconnect_raises(self, driver):
        driver.disconnect()
        with pytest.raises(SafetyViolation, match="not connected"):
            driver.capture_still()
        with pytest.raises(SafetyViolation, match="not connected"):
            driver.list_modes()

    def test_reconnect(self, driver):
        driver.disconnect()
        driver.connect()
        assert driver.is_connected
        driver.capture_still()  # works again


# === Discovery and reference file ===

class TestDiscoveryAndReference:
    def test_discover(self, driver):
        result = driver.discover()
        assert result["driver"] == "camera"
        assert "max_resolution" in result
        assert "max_fps" in result
        assert "modes" in result
        assert "formats" in result

    def test_reference_file(self, driver):
        ref = driver.get_reference_file()
        assert ref["driver"] == "camera"
        assert "safety_tags" in ref
        assert "sensor_modes" in ref
        assert ref["hitl_actions"] == []  # read-only driver
        assert "capture_still" in ref["capabilities"]

    def test_reference_file_lists_fps_limit(self, driver):
        ref = driver.get_reference_file()
        tags = " ".join(ref["safety_tags"])
        assert str(MAX_FPS) in tags


# === No HITL needed (read-only driver) ===

class TestNoHITL:
    def test_capture_still_no_hitl(self, driver):
        """Camera is read-only — capture works without approval."""
        result = driver.capture_still()
        assert "width" in result

    def test_start_video_no_hitl(self, driver):
        """Video start doesn't need HITL — it's stoppable."""
        result = driver.start_video(duration=1.0)
        assert "task_id" in result


# === MCP tool adapter ===

class TestMCPToolAdapter:
    def test_build_tools_returns_all(self, driver):
        tools = build_camera_tools(driver)
        expected = {"discover", "capture_still", "start_video", "get_video_status", "stop_video", "list_modes", "get_reference"}
        assert set(tools.keys()) == expected

    def test_tool_capture_still(self, driver):
        tools = build_camera_tools(driver)
        result = tools["capture_still"]["func"]()
        assert result["ok"] is True

    def test_tool_safety_violation_surfaced(self, driver):
        tools = build_camera_tools(driver)
        result = tools["capture_still"]["func"](width=99999, height=99999)
        assert "error" in result

    def test_tool_video_lifecycle(self, driver):
        tools = build_camera_tools(driver)
        start = tools["start_video"]["func"](duration=1.0)
        assert start["ok"] is True
        task_id = start["data"]["task_id"]
        status = tools["get_video_status"]["func"](task_id=task_id)
        assert status["ok"] is True
        stop = tools["stop_video"]["func"](task_id=task_id)
        assert stop["ok"] is True

    def test_tool_get_reference(self, driver):
        tools = build_camera_tools(driver)
        result = tools["get_reference"]["func"]()
        assert result["data"]["driver"] == "camera"
