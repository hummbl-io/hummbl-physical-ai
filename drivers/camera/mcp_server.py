"""MCP server adapter for the Camera driver.

Layer 3: validates inputs at the MCP API boundary, exposes camera operations
as MCP tools. Camera is read-only — no HITL needed for capture.
"""

from __future__ import annotations

from typing import Any

from drivers.base import SafetyViolation
from drivers.camera import CameraDriver


def _make_error(msg: str) -> dict[str, Any]:
    return {"error": msg}


def _make_result(data: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "data": data}


def build_camera_tools(driver: CameraDriver) -> dict[str, dict[str, Any]]:
    """Build MCP tool functions for the Camera driver."""
    tools: dict[str, dict[str, Any]] = {}

    def discover():
        """Discover camera capabilities: max resolution, fps, modes, formats."""
        return _make_result(driver.discover())

    tools["discover"] = {
        "func": discover,
        "description": "Discover camera capabilities: max resolution, fps, modes, formats.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    def capture_still(width: int = 1920, height: int = 1080, fmt: str = "jpeg", mode_id: int = 1):
        """Capture a still image. Read-only — no HITL required.

        Args:
            width: Image width in pixels (max 2592)
            height: Image height in pixels (max 1944)
            fmt: Image format (jpeg, png, rgb, raw)
            mode_id: Sensor mode (0-4)
        """
        try:
            return _make_result(driver.capture_still(width=width, height=height, fmt=fmt, mode_id=mode_id))
        except SafetyViolation as e:
            return _make_error(str(e))

    tools["capture_still"] = {
        "func": capture_still,
        "description": "Capture a still image. Read-only, no HITL required.",
        "input_schema": {
            "type": "object",
            "properties": {
                "width": {"type": "integer", "default": 1920, "description": "Image width (max 2592)"},
                "height": {"type": "integer", "default": 1080, "description": "Image height (max 1944)"},
                "fmt": {"type": "string", "enum": ["jpeg", "png", "rgb", "raw"], "default": "jpeg"},
                "mode_id": {"type": "integer", "default": 1, "description": "Sensor mode (0-4)"},
            },
            "required": [],
        },
    }

    def start_video(width: int = 1280, height: int = 720, fps: int = 30, duration: float = 10.0, mode_id: int = 3):
        """Start a video capture task. Returns task_id for polling.

        Args:
            width: Video width (max 2592)
            height: Video height (max 1944)
            fps: Frame rate (1-60)
            duration: Duration in seconds (max 300)
            mode_id: Sensor mode (0-4)
        """
        try:
            return _make_result(driver.start_video(width=width, height=height, fps=fps, duration=duration, mode_id=mode_id))
        except SafetyViolation as e:
            return _make_error(str(e))

    tools["start_video"] = {
        "func": start_video,
        "description": "Start a video capture task. Returns task_id for polling with get_video_status.",
        "input_schema": {
            "type": "object",
            "properties": {
                "width": {"type": "integer", "default": 1280},
                "height": {"type": "integer", "default": 720},
                "fps": {"type": "integer", "default": 30, "minimum": 1, "maximum": 60},
                "duration": {"type": "number", "default": 10.0, "maximum": 300, "description": "Seconds"},
                "mode_id": {"type": "integer", "default": 3},
            },
            "required": [],
        },
    }

    def get_video_status(task_id: str):
        """Poll a video capture task's status.

        Args:
            task_id: Task ID returned by start_video
        """
        try:
            return _make_result(driver.get_video_status(task_id))
        except SafetyViolation as e:
            return _make_error(str(e))

    tools["get_video_status"] = {
        "func": get_video_status,
        "description": "Poll a video capture task's status.",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    }

    def stop_video(task_id: str):
        """Stop a video capture task. Always available — e-stop for video.

        Args:
            task_id: Task ID returned by start_video
        """
        try:
            return _make_result(driver.stop_video(task_id))
        except SafetyViolation as e:
            return _make_error(str(e))

    tools["stop_video"] = {
        "func": stop_video,
        "description": "Stop a video capture task. Always available without HITL (e-stop).",
        "input_schema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    }

    def list_modes():
        """List supported sensor modes with resolutions and max fps."""
        try:
            return _make_result(driver.list_modes())
        except SafetyViolation as e:
            return _make_error(str(e))

    tools["list_modes"] = {
        "func": list_modes,
        "description": "List supported sensor modes with resolutions and max fps.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    def get_reference():
        """Get the MHS reference file for this camera driver."""
        return _make_result(driver.get_reference_file())

    tools["get_reference"] = {
        "func": get_reference,
        "description": "Get the MHS reference file: safety tags, sensor modes, capabilities, schema.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    return tools


def run_camera_mcp_server(driver: CameraDriver) -> None:
    """Start the Camera MCP server on stdio. Requires the `mcp` SDK."""
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as e:
        raise ImportError(
            "MCP SDK not installed. Install with: pip install mcp\n"
            "Or use the driver directly without MCP for testing."
        ) from e

    driver.connect()
    tools = build_camera_tools(driver)
    mcp = MCPServer("HUMMBL Camera Driver")

    for tool_name, spec in tools.items():
        func = spec["func"]
        func.__doc__ = spec["description"]
        mcp.tool()(func)

    mcp.run(transport="stdio")


if __name__ == "__main__":
    from drivers.camera import CameraDriver, MockCameraBackend

    run_camera_mcp_server(CameraDriver(backend=MockCameraBackend()))
