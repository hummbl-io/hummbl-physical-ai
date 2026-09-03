"""MHS code file API — chain driver commands for long-running/high-speed tasks.

MHS spec: "When the agent needs to execute long-running tasks or operate
devices faster than its online reasoning would allow, it can chain together
driver commands from one or more devices in code files. This allows the
devices to carry out operations themselves, without the agent needing to
reason at every step."

This module provides a simple batch execution API: a list of commands
(driver, method, args) that execute sequentially. Each command runs through
the full safety stack (validation, HITL, audit). The batch stops on the
first error unless continue_on_error is set.

Usage:
    from drivers.mhs_codefile import CodeFile, Command
    from drivers.gpio import GPIODriver, MockGPIOBackend
    from drivers.arm import ArmDriver, MockArmBackend

    gpio = GPIODriver(backend=MockGPIOBackend())
    arm = ArmDriver(backend=MockArmBackend())
    gpio.connect()
    arm.connect()

    script = CodeFile([
        Command(gpio, "export_pin", {"pin": 4}),
        Command(gpio, "set_mode", {"pin": 4, "mode": "out", "approved": True}),
        Command(gpio, "write_pin", {"pin": 4, "value": 1, "approved": True}),
        Command(arm, "move_to", {"target": {"shoulder_pan": 10}, "approved": True}),
        Command(arm, "get_pose", {}),
    ])
    results = script.execute()
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from drivers.base import BaseMHSDriver


@dataclass
class Command:
    """A single command in a code file: (driver, method_name, kwargs)."""
    driver: "BaseMHSDriver"
    method: str
    kwargs: dict[str, Any] = field(default_factory=dict)

    def execute(self) -> dict[str, Any]:
        """Execute this command and return the result."""
        fn = getattr(self.driver, self.method)
        return fn(**self.kwargs)


@dataclass
class CommandResult:
    """Result of executing a single command in a code file."""
    command_index: int
    method: str
    driver: str
    success: bool
    result: Any = None
    error: str = ""
    duration_s: float = 0.0


class CodeFile:
    """A chain of driver commands that execute sequentially.

    This is the MHS "code file" mechanism: a deterministic script of driver
    commands that devices carry out without the agent reasoning at each step.
    Each command runs through the full safety stack.

    Args:
        commands: List of Command objects
        continue_on_error: If True, continue after a command fails.
            If False (default), stop on the first error.
        delay_s: Delay between commands in seconds (default 0).
    """

    def __init__(
        self,
        commands: list[Command],
        *,
        continue_on_error: bool = False,
        delay_s: float = 0.0,
    ):
        self.commands = commands
        self.continue_on_error = continue_on_error
        self.delay_s = delay_s

    def execute(self) -> list[CommandResult]:
        """Execute all commands sequentially. Returns a list of results."""
        results: list[CommandResult] = []
        for i, cmd in enumerate(self.commands):
            start = time.time()
            result = CommandResult(
                command_index=i,
                method=cmd.method,
                driver=cmd.driver.name,
                success=False,
                duration_s=0.0,
            )
            try:
                result.result = cmd.execute()
                result.success = True
            except Exception as exc:
                result.error = str(exc)
                result.success = False
                results.append(result)
                if not self.continue_on_error:
                    break
            else:
                results.append(result)
            result.duration_s = time.time() - start
            if self.delay_s > 0 and i < len(self.commands) - 1:
                time.sleep(self.delay_s)
        return results

    def summary(self, results: list[CommandResult]) -> dict[str, Any]:
        """Summarize execution results."""
        return {
            "total_commands": len(self.commands),
            "executed": len(results),
            "succeeded": sum(1 for r in results if r.success),
            "failed": sum(1 for r in results if not r.success),
            "total_duration_s": sum(r.duration_s for r in results),
            "all_succeeded": all(r.success for r in results) and len(results) == len(self.commands),
        }


__all__ = ["CodeFile", "Command", "CommandResult"]
