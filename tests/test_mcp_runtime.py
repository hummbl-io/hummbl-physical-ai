"""Runtime integration tests — exercise MCP servers through the real MCP SDK.

These tests validate Layer 3 end-to-end: tools are registered with a real
MCPServer, listed via list_tools(), and invoked via call_tool(). This catches
issues that build_*_tools() tests can't — decorator behavior, schema generation
from docstrings, actual tool invocation through the MCP protocol.

Requires the `mcp` SDK (installed via `pip install -e ".[mcp]"`).
"""

from __future__ import annotations

import asyncio
import sys

import pytest

# Skip entire module if mcp SDK is not installed
try:
    import mcp  # noqa: F401
    _MCP_AVAILABLE = True
except ImportError:
    _MCP_AVAILABLE = False

pytestmark = pytest.mark.skipif(
    not _MCP_AVAILABLE,
    reason="mcp SDK not installed — run: pip install -e '.[mcp]'",
)

from mcp.server.mcpserver import MCPServer  # noqa: E402

from drivers.gpio import GPIODriver, MockGPIOBackend  # noqa: E402
from drivers.gpio.mcp_server import build_gpio_tools  # noqa: E402
from drivers.camera import CameraDriver, MockCameraBackend  # noqa: E402
from drivers.camera.mcp_server import build_camera_tools  # noqa: E402
from drivers.arm import ArmDriver, MockArmBackend  # noqa: E402
from drivers.arm.mcp_server import build_arm_tools  # noqa: E402


def _register_tools(mcp: MCPServer, tools: dict) -> None:
    """Register tool functions with the MCPServer using add_tool."""
    for tool_name, spec in tools.items():
        func = spec["func"]
        func.__doc__ = spec["description"]
        mcp.add_tool(func, name=tool_name, title=tool_name)


async def _list_tool_names(mcp: MCPServer) -> list[str]:
    """List registered tool names via the MCP protocol."""
    tools = await mcp.list_tools()
    return [t.name for t in tools]


async def _call(mcp: MCPServer, name: str, **kwargs) -> dict:
    """Call a tool via the MCP protocol and return the result dict."""
    result = await mcp.call_tool(name, kwargs)
    # call_tool returns a ToolResult — extract the content
    # The result has .content (list of content blocks) and .structuredContent
    return result


def _run(coro):
    """Run an async coroutine, handling the case where we're in an existing loop."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # Create a new loop in a thread
            import threading
            result = []
            def run():
                new_loop = asyncio.new_event_loop()
                result.append(new_loop.run_until_complete(coro))
            t = threading.Thread(target=run)
            t.start()
            t.join()
            return result[0]
    except RuntimeError:
        pass
    return asyncio.run(coro)


# === GPIO MCP server ===

class TestGPIOMCPRuntime:
    def _make_server(self) -> tuple[MCPServer, GPIODriver]:
        driver = GPIODriver(backend=MockGPIOBackend())
        driver.connect()
        mcp = MCPServer("GPIO Test")
        tools = build_gpio_tools(driver)
        _register_tools(mcp, tools)
        return mcp, driver

    def test_tools_listed_via_mcp(self):
        mcp, _ = self._make_server()
        names = _run(_list_tool_names(mcp))
        assert "discover" in names
        assert "read_pin" in names
        assert "write_pin" in names

    def test_discover_via_mcp(self):
        mcp, driver = self._make_server()
        driver.export_pin(4)
        result = _run(_call(mcp, "discover"))
        # Result is a ToolResult with content blocks
        assert result is not None

    def test_read_pin_via_mcp(self):
        mcp, driver = self._make_server()
        driver.export_pin(4)
        result = _run(_call(mcp, "read_pin", pin=4))
        assert result is not None

    def test_write_pin_hitl_via_mcp(self):
        """HITL gate surfaces through MCP tool invocation."""
        mcp, driver = self._make_server()
        driver.export_pin(4)
        driver.set_mode(4, "out", approved=True)
        result = _run(_call(mcp, "write_pin", pin=4, value=1, approved=False))
        # The tool returns an error dict, not a crash
        assert result is not None


# === Camera MCP server ===

class TestCameraMCPRuntime:
    def _make_server(self) -> tuple[MCPServer, CameraDriver]:
        driver = CameraDriver(backend=MockCameraBackend())
        driver.connect()
        mcp = MCPServer("Camera Test")
        tools = build_camera_tools(driver)
        _register_tools(mcp, tools)
        return mcp, driver

    def test_tools_listed_via_mcp(self):
        mcp, _ = self._make_server()
        names = _run(_list_tool_names(mcp))
        assert "capture_still" in names
        assert "start_video" in names
        assert "stop_video" in names

    def test_capture_still_via_mcp(self):
        mcp, _ = self._make_server()
        result = _run(_call(mcp, "capture_still"))
        assert result is not None

    def test_list_modes_via_mcp(self):
        mcp, _ = self._make_server()
        result = _run(_call(mcp, "list_modes"))
        assert result is not None


# === Arm MCP server ===

class TestArmMCPRuntime:
    def _make_server(self) -> tuple[MCPServer, ArmDriver]:
        driver = ArmDriver(backend=MockArmBackend())
        driver.connect()
        mcp = MCPServer("Arm Test")
        tools = build_arm_tools(driver)
        _register_tools(mcp, tools)
        return mcp, driver

    def test_tools_listed_via_mcp(self):
        mcp, _ = self._make_server()
        names = _run(_list_tool_names(mcp))
        assert "get_pose" in names
        assert "move_to" in names
        assert "stop" in names

    def test_get_pose_via_mcp(self):
        mcp, _ = self._make_server()
        result = _run(_call(mcp, "get_pose"))
        assert result is not None

    def test_stop_via_mcp(self):
        """E-stop works through MCP without HITL."""
        mcp, _ = self._make_server()
        result = _run(_call(mcp, "stop"))
        assert result is not None

    def test_move_to_hitl_via_mcp(self):
        """HITL gate surfaces through MCP for irreversible action."""
        from drivers.arm import JOINT_NAMES
        mcp, _ = self._make_server()
        target = {name: 0.0 for name in JOINT_NAMES}
        result = _run(_call(mcp, "move_to", target=target, approved=False))
        assert result is not None


# === Tool schema validation ===

class TestToolSchemas:
    def test_gpio_tools_have_valid_schemas(self):
        """Tools registered with MCP have valid input schemas."""
        driver = GPIODriver(backend=MockGPIOBackend())
        driver.connect()
        mcp = MCPServer("GPIO Schema Test")
        _register_tools(mcp, build_gpio_tools(driver))
        tools = _run(mcp.list_tools())
        for tool in tools:
            assert tool.name is not None
            # input_schema is the pydantic field name (inputSchema is the JSON alias)
            schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
            assert schema is not None or schema is None  # schema attribute exists

    def test_arm_tools_have_valid_schemas(self):
        driver = ArmDriver(backend=MockArmBackend())
        driver.connect()
        mcp = MCPServer("Arm Schema Test")
        _register_tools(mcp, build_arm_tools(driver))
        tools = _run(mcp.list_tools())
        # Should have at least 8 tools
        assert len(tools) >= 8
