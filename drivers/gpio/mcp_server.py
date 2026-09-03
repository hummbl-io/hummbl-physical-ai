"""MCP server adapter for the GPIO driver.

Layer 3 of the safety stack: validates inputs at the MCP API boundary before
calling the driver's validated methods. Exposes GPIO operations as MCP tools
that an agent (Claude Code) can discover and invoke.

The MCP server is a thin adapter — all safety logic lives in the driver core.
This file depends on the `mcp` SDK; the driver core does not.

Usage:
    from drivers.gpio.mcp_server import run_gpio_mcp_server
    from drivers.gpio import GPIODriver, MockGPIOBackend

    driver = GPIODriver(backend=MockGPIOBackend())
    run_gpio_mcp_server(driver)  # starts stdio MCP server

For development without MCP, use the driver directly (see tests).
"""

from __future__ import annotations

from typing import Any

from drivers.base import HITLRequired, SafetyViolation
from drivers.gpio import GPIODriver


def _make_error(msg: str) -> dict[str, Any]:
    """Format an error response for MCP tool results."""
    return {"error": msg}


def _make_result(data: dict[str, Any]) -> dict[str, Any]:
    """Format a success response for MCP tool results."""
    return {"ok": True, "data": data}


def build_gpio_tools(driver: GPIODriver):
    """Build MCP tool functions for the GPIO driver.

    Returns a dict of tool_name -> (func, description, input_schema) for the
    MCP server to register. This is separated from the server runner so it
    can be tested without starting an MCP server.
    """
    tools: dict[str, dict[str, Any]] = {}

    def discover():
        """Discover available GPIO pins and currently exported pins.

        Returns:
            Dict with available_pins, reserved_pins, hardware_pwm_pins, exported_pins.
        """
        return _make_result(driver.discover())

    tools["discover"] = {
        "func": discover,
        "description": "Discover available GPIO pins and currently exported pins",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    def read_pin(pin: int):
        """Read the value of a GPIO pin.

        Args:
            pin: BCM pin number (must be available GPIO)
        """
        try:
            return _make_result(driver.read_pin(pin))
        except (SafetyViolation, HITLRequired) as e:
            return _make_error(str(e))

    tools["read_pin"] = {
        "func": read_pin,
        "description": "Read the value (0 or 1) of a GPIO pin. Read-only, no HITL required.",
        "input_schema": {
            "type": "object",
            "properties": {"pin": {"type": "integer", "description": "BCM pin number"}},
            "required": ["pin"],
        },
    }

    def write_pin(pin: int, value: int, approved: bool = False):
        """Write a value to a GPIO pin. Irreversible — requires HITL approval.

        Args:
            pin: BCM pin number (must be available GPIO, must be in 'out' mode)
            value: 0 or 1
            approved: Must be True to execute. Set by human-in-the-loop approval.
        """
        try:
            return _make_result(driver.write_pin(pin, value, approved=approved))
        except (SafetyViolation, HITLRequired) as e:
            return _make_error(str(e))

    tools["write_pin"] = {
        "func": write_pin,
        "description": "Write a value (0 or 1) to a GPIO pin. Irreversible — requires HITL approval (approved=True).",
        "input_schema": {
            "type": "object",
            "properties": {
                "pin": {"type": "integer", "description": "BCM pin number"},
                "value": {"type": "integer", "enum": [0, 1], "description": "Pin value"},
                "approved": {"type": "boolean", "description": "HITL approval flag", "default": False},
            },
            "required": ["pin", "value"],
        },
    }

    def set_mode(pin: int, mode: str, approved: bool = False):
        """Set a GPIO pin's direction. Irreversible — requires HITL approval.

        Args:
            pin: BCM pin number
            mode: 'in' or 'out'
            approved: Must be True to execute.
        """
        try:
            return _make_result(driver.set_mode(pin, mode, approved=approved))
        except (SafetyViolation, HITLRequired) as e:
            return _make_error(str(e))

    tools["set_mode"] = {
        "func": set_mode,
        "description": "Set GPIO pin direction (in/out). Irreversible — requires HITL approval.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pin": {"type": "integer", "description": "BCM pin number"},
                "mode": {"type": "string", "enum": ["in", "out"], "description": "Pin direction"},
                "approved": {"type": "boolean", "description": "HITL approval flag", "default": False},
            },
            "required": ["pin", "mode"],
        },
    }

    def export_pin(pin: int):
        """Export a GPIO pin for use.

        Args:
            pin: BCM pin number
        """
        try:
            return _make_result(driver.export_pin(pin))
        except SafetyViolation as e:
            return _make_error(str(e))

    tools["export_pin"] = {
        "func": export_pin,
        "description": "Export a GPIO pin for use (make it available in sysfs).",
        "input_schema": {
            "type": "object",
            "properties": {"pin": {"type": "integer", "description": "BCM pin number"}},
            "required": ["pin"],
        },
    }

    def unexport_pin(pin: int, approved: bool = False):
        """Unexport a GPIO pin. Irreversible — requires HITL approval.

        Args:
            pin: BCM pin number
            approved: Must be True to execute.
        """
        try:
            return _make_result(driver.unexport_pin(pin, approved=approved))
        except (SafetyViolation, HITLRequired) as e:
            return _make_error(str(e))

    tools["unexport_pin"] = {
        "func": unexport_pin,
        "description": "Unexport a GPIO pin. Irreversible — requires HITL approval.",
        "input_schema": {
            "type": "object",
            "properties": {
                "pin": {"type": "integer", "description": "BCM pin number"},
                "approved": {"type": "boolean", "description": "HITL approval flag", "default": False},
            },
            "required": ["pin"],
        },
    }

    def get_reference():
        """Get the MHS reference file for this GPIO driver.

        Returns safety tags, pin map, valid modes/values, and HITL actions.
        An agent should read this before operating the device.
        """
        return _make_result(driver.get_reference_file())

    tools["get_reference"] = {
        "func": get_reference,
        "description": "Get the MHS reference file: safety tags, pin map, capabilities, schema.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    return tools


def run_gpio_mcp_server(driver: GPIODriver) -> None:
    """Start the GPIO MCP server on stdio. Requires the `mcp` SDK.

    This is the runtime entry point. For testing, use build_gpio_tools() directly.
    """
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as e:
        raise ImportError(
            "MCP SDK not installed. Install with: pip install mcp\n"
            "Or use the driver directly without MCP for testing."
        ) from e

    driver.connect()
    tools = build_gpio_tools(driver)
    mcp = MCPServer("HUMMBL GPIO Driver")

    for tool_name, spec in tools.items():
        func = spec["func"]
        description = spec["description"]
        # Decorate dynamically — mcp.tool() reads the docstring for the schema
        func.__doc__ = description
        mcp.tool()(func)

    mcp.run(transport="stdio")


if __name__ == "__main__":
    from drivers.gpio import GPIODriver, MockGPIOBackend

    run_gpio_mcp_server(GPIODriver(backend=MockGPIOBackend()))
