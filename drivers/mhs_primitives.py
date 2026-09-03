"""Generic MHS read/write primitives — thin adapter over driver methods.

MHS spec: "The MHS driver uses a simple set of primitives — commands like
'read' (for example, 'get temperature') or 'write' (for example, 'set
temperature') — that any hardware device can understand and act on."

This module adds a generic read(param) / write(param, value) dispatch layer
to each driver. It maps MHS parameter names to the driver's domain-specific
methods. This is a thin adapter — the safety layers (validation, HITL,
audit) still run through the existing driver methods.

Usage:
    from drivers.mhs_primitives import read, write
    from drivers.gpio import GPIODriver, MockGPIOBackend

    gpio = GPIODriver(backend=MockGPIOBackend())
    gpio.connect()
    read(gpio, "pin:4")        # -> {"value": 0}
    write(gpio, "pin:4", 1, approved=True)  # -> {"value": 1}
"""

from __future__ import annotations

from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from drivers.base import BaseMHSDriver


def read(driver: "BaseMHSDriver", param: str) -> dict[str, Any]:
    """Read a parameter from a driver using the generic MHS read primitive.

    Args:
        driver: Any connected MHS driver
        param: Parameter name (driver-specific format, see PARAM_SCHEMES below)

    Returns:
        Dict with at least {"value": ...} and driver-specific metadata

    Parameter formats:
        GPIO:  "pin:<n>"           -> read_pin(n)
               "discover"          -> discover()
        Camera: "pose"              -> get_pose() (no pose for camera, returns modes)
               "modes"             -> list_modes()
               "discover"          -> discover()
        Arm:   "pose"              -> get_pose()
               "discover"          -> discover()
    """
    driver._ensure_connected()
    name = driver.name
    if name == "gpio":
        return _gpio_read(driver, param)
    elif name == "camera":
        return _camera_read(driver, param)
    elif name == "arm":
        return _arm_read(driver, param)
    raise ValueError(f"Unknown driver: {name}")


def write(
    driver: "BaseMHSDriver",
    param: str,
    value: Any,
    approved: bool = False,
) -> dict[str, Any]:
    """Write a parameter to a driver using the generic MHS write primitive.

    Args:
        driver: Any connected MHS driver
        param: Parameter name (driver-specific format)
        value: Value to write
        approved: HITL approval flag (required for irreversible actions)

    Returns:
        Dict with the result of the write operation

    Parameter formats:
        GPIO:  "pin:<n>"           -> write_pin(n, value, approved)
               "mode:pin:<n>"      -> set_mode(n, value, approved)
        Camera: (camera is read-only — write raises)
        Arm:   "pose"              -> move_to(value, approved)
               "pose:relative"     -> move_relative(value, approved)
               "gripper:open"      -> open_gripper(approved)
               "gripper:close"     -> close_gripper(approved)
    """
    driver._ensure_connected()
    name = driver.name
    if name == "gpio":
        return _gpio_write(driver, param, value, approved)
    elif name == "camera":
        return _camera_write(driver, param, value, approved)
    elif name == "arm":
        return _arm_write(driver, param, value, approved)
    raise ValueError(f"Unknown driver: {name}")


# === GPIO ===

def _gpio_read(driver, param: str) -> dict[str, Any]:
    if param == "discover":
        return driver.discover()
    if param.startswith("pin:"):
        pin = int(param.split(":")[1])
        return driver.read_pin(pin)
    raise ValueError(f"GPIO unknown read param: {param}")


def _gpio_write(driver, param: str, value: Any, approved: bool) -> dict[str, Any]:
    if param.startswith("mode:pin:"):
        pin = int(param.split(":")[2])
        return driver.set_mode(pin, value, approved=approved)
    if param.startswith("pin:"):
        pin = int(param.split(":")[1])
        return driver.write_pin(pin, value, approved=approved)
    raise ValueError(f"GPIO unknown write param: {param}")


# === Camera ===

def _camera_read(driver, param: str) -> dict[str, Any]:
    if param == "discover":
        return driver.discover()
    if param == "modes":
        return driver.list_modes()
    if param == "pose":
        # Camera has no pose; return available modes as the closest analog
        return driver.list_modes()
    raise ValueError(f"Camera unknown read param: {param}")


def _camera_write(driver, param: str, value: Any, approved: bool) -> dict[str, Any]:
    # Camera is read-only — all writes are refused
    raise ValueError(f"Camera is read-only — write not supported: {param}")


# === Arm ===

def _arm_read(driver, param: str) -> dict[str, Any]:
    if param == "discover":
        return driver.discover()
    if param == "pose":
        return driver.get_pose()
    raise ValueError(f"Arm unknown read param: {param}")


def _arm_write(driver, param: str, value: Any, approved: bool) -> dict[str, Any]:
    if param == "pose":
        return driver.move_to(value, approved=approved)
    if param == "pose:relative":
        return driver.move_relative(value, approved=approved)
    if param == "gripper:open":
        return driver.open_gripper(approved=approved)
    if param == "gripper:close":
        return driver.close_gripper(approved=approved)
    raise ValueError(f"Arm unknown write param: {param}")


__all__ = ["read", "write"]
