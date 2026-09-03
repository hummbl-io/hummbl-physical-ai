"""MHS drivers for HUMMBL physical AI.

Each driver implements the 5-layer safety stack:
    Layer 0 — constants: safety limits as module-level constants, no setter
    Layer 1 — backend validation: backend-specific param checks before device I/O
    Layer 2 — firmware fence: push limits to firmware at boot (optional, per-device)
    Layer 3 — MCP handler validation: validate inputs at the tool/API boundary
    Layer 4 — tool scope / HITL: irreversible actions require human approval

Drivers:
    gpio    — Raspberry Pi GPIO via sysfs (MockGPIOBackend / SysfsGPIOBackend)
    camera  — RPi Camera Module via picamera2 (MockCameraBackend / Picamera2Backend)
    arm     — SO-101 6-DOF arm via LeRobot FeetechMotorsBus (MockArmBackend / LeRobotArmBackend)

The safety core (drivers/<name>/__init__.py) is stdlib-only and fully testable
without hardware or MCP. The MCP server adapter (drivers/<name>/mcp_server.py)
is a thin Layer 3 wrapper that depends on the `mcp` SDK.

Usage (without MCP, for testing):
    from drivers.gpio import GPIODriver, MockGPIOBackend
    driver = GPIODriver(backend=MockGPIOBackend())
    driver.connect()
    driver.export_pin(4)
    driver.set_mode(4, "out", approved=True)
    driver.write_pin(4, 1, approved=True)
    print(driver.read_pin(4))

Usage (with MCP server):
    from drivers.gpio import GPIODriver, MockGPIOBackend
    from drivers.gpio.mcp_server import run_gpio_mcp_server
    driver = GPIODriver(backend=MockGPIOBackend())
    run_gpio_mcp_server(driver)  # starts stdio MCP server

Reference file compilation:
    from drivers.reference_files import compile_reference_manifest
    manifest = compile_reference_manifest([gpio, camera, arm])
"""

from drivers.base import (
    BaseMHSDriver,
    DriverHealth,
    DriverStatus,
    HITLGate,
    HITLRequired,
    SafetyViolation,
)

__all__ = [
    "BaseMHSDriver",
    "DriverHealth",
    "DriverStatus",
    "HITLGate",
    "HITLRequired",
    "SafetyViolation",
]
