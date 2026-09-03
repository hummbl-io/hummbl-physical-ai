"""MCP server adapter for the SO-101 arm driver.

Layer 3: validates inputs at the MCP API boundary, exposes arm operations
as MCP tools. ALL motion requires HITL; stop (e-stop) bypasses HITL.
"""

from __future__ import annotations

from typing import Any

from drivers.base import HITLRequired, SafetyViolation
from drivers.arm import ArmDriver


def _make_error(msg: str) -> dict[str, Any]:
    return {"error": msg}


def _make_result(data: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "data": data}


def build_arm_tools(driver: ArmDriver) -> dict[str, dict[str, Any]]:
    """Build MCP tool functions for the arm driver."""
    tools: dict[str, dict[str, Any]] = {}

    def discover():
        """Discover arm capabilities: joints, limits, current pose."""
        return _make_result(driver.discover())

    tools["discover"] = {
        "func": discover,
        "description": "Discover arm capabilities: joints, angle limits, current pose.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    def get_pose():
        """Read current joint positions. Read-only — no HITL required."""
        try:
            return _make_result(driver.get_pose())
        except SafetyViolation as e:
            return _make_error(str(e))

    tools["get_pose"] = {
        "func": get_pose,
        "description": "Read current joint positions (degrees, 0-100 for gripper). Read-only, no HITL.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    def move_to(target: dict[str, float], approved: bool = False):
        """Move to an absolute pose. Irreversible — requires HITL approval.

        Args:
            target: Joint name -> target position (degrees, 0-100 for gripper)
            approved: Must be True to execute. Set by human-in-the-loop approval.
        """
        try:
            return _make_result(driver.move_to(target, approved=approved))
        except (SafetyViolation, HITLRequired) as e:
            return _make_error(str(e))

    tools["move_to"] = {
        "func": move_to,
        "description": "Move arm to absolute pose. Irreversible — requires HITL approval (approved=True).",
        "input_schema": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "object",
                    "description": "Joint name -> target position (degrees, 0-100 for gripper)",
                    "additionalProperties": {"type": "number"},
                },
                "approved": {"type": "boolean", "default": False, "description": "HITL approval"},
            },
            "required": ["target"],
        },
    }

    def move_relative(deltas: dict[str, float], approved: bool = False):
        """Move by relative deltas. Irreversible — requires HITL approval.

        Args:
            deltas: Joint name -> delta position (degrees)
            approved: Must be True to execute.
        """
        try:
            return _make_result(driver.move_relative(deltas, approved=approved))
        except (SafetyViolation, HITLRequired) as e:
            return _make_error(str(e))

    tools["move_relative"] = {
        "func": move_relative,
        "description": "Move arm by relative deltas. Irreversible — requires HITL approval.",
        "input_schema": {
            "type": "object",
            "properties": {
                "deltas": {
                    "type": "object",
                    "description": "Joint name -> delta (degrees)",
                    "additionalProperties": {"type": "number"},
                },
                "approved": {"type": "boolean", "default": False, "description": "HITL approval"},
            },
            "required": ["deltas"],
        },
    }

    def open_gripper(approved: bool = False):
        """Open the gripper (set to 0). Irreversible — requires HITL approval."""
        try:
            return _make_result(driver.open_gripper(approved=approved))
        except (SafetyViolation, HITLRequired) as e:
            return _make_error(str(e))

    tools["open_gripper"] = {
        "func": open_gripper,
        "description": "Open the gripper (set to 0). Irreversible — requires HITL approval.",
        "input_schema": {
            "type": "object",
            "properties": {"approved": {"type": "boolean", "default": False, "description": "HITL approval"}},
            "required": [],
        },
    }

    def close_gripper(approved: bool = False):
        """Close the gripper (set to 100). Irreversible — requires HITL approval."""
        try:
            return _make_result(driver.close_gripper(approved=approved))
        except (SafetyViolation, HITLRequired) as e:
            return _make_error(str(e))

    tools["close_gripper"] = {
        "func": close_gripper,
        "description": "Close the gripper (set to 100). Irreversible — requires HITL approval.",
        "input_schema": {
            "type": "object",
            "properties": {"approved": {"type": "boolean", "default": False, "description": "HITL approval"}},
            "required": [],
        },
    }

    def stop():
        """E-stop — halt all motion immediately. Always available, no HITL needed."""
        try:
            return _make_result(driver.stop())
        except SafetyViolation as e:
            return _make_error(str(e))

    tools["stop"] = {
        "func": stop,
        "description": "E-stop: halt all motion immediately. Always available without HITL.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    def get_reference():
        """Get the MHS reference file for this arm driver."""
        return _make_result(driver.get_reference_file())

    tools["get_reference"] = {
        "func": get_reference,
        "description": "Get the MHS reference file: safety tags, joint limits, capabilities, schema.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    }

    return tools


def run_arm_mcp_server(driver: ArmDriver) -> None:
    """Start the arm MCP server on stdio. Requires the `mcp` SDK."""
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as e:
        raise ImportError(
            "MCP SDK not installed. Install with: pip install mcp\n"
            "Or use the driver directly without MCP for testing."
        ) from e

    driver.connect()
    tools = build_arm_tools(driver)
    mcp = MCPServer("HUMMBL SO-101 Arm Driver")

    for tool_name, spec in tools.items():
        func = spec["func"]
        func.__doc__ = spec["description"]
        mcp.tool()(func)

    mcp.run(transport="stdio")


if __name__ == "__main__":
    from drivers.arm import ArmDriver, MockArmBackend

    run_arm_mcp_server(ArmDriver(backend=MockArmBackend()))
