"""GPIO driver for Raspberry Pi — MHS driver implementing the 5-layer safety stack.

Layer 0: Pin map as module constants (BCM numbering). Pins reserved for I2C/SPI/power
         cannot be reconfigured as GPIO. No runtime override.
Layer 1: Backend validation — pin number, mode (in/out), value (0/1) checked before
         any sysfs write. Invalid pin/mode/value is refused with SafetyViolation.
Layer 2: N/A — GPIO has no firmware fence (sysfs is the firmware interface).
Layer 3: MCP handler validation (in mcp_server.py) — validates at the API boundary.
Layer 4: write_pin and set_mode are irreversible (could short hardware) → HITL.
         read_pin and discover are read-only → no HITL.

Backends:
    MockGPIOBackend  — in-memory state for development and testing (no hardware)
    SysfsGPIOBackend — real Raspberry Pi sysfs GPIO (/sys/class/gpio/)

The safety core (this file) is stdlib-only. The MCP server adapter is separate.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from drivers.base import (
    BaseMHSDriver,
    DriverHealth,
    DriverStatus,
    HITLRequired,
    SafetyViolation,
)

# =========================================================================
# LAYER 0 — GPIO PIN MAP (BCM numbering, Raspberry Pi 5)
#
# These constants define which BCM pin numbers are valid GPIO and which are
# reserved for I2C/SPI/power/ground. No layer above can widen this — there is
# no setter, no constructor kwarg, no runtime override. A pin that is reserved
# is reserved permanently for this driver's lifetime.
#
# Source: Raspberry Pi 5 GPIO header documentation. If deploying on a different
# Pi model, replace these constants after physically verifying the pinout.
# =========================================================================

#: BCM pin numbers that can be used as GPIO. All others are refused.
GPIO_PINS: frozenset[int] = frozenset({
    2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17,
    18, 19, 20, 21, 22, 23, 24, 25, 26, 27,
})

#: BCM pins reserved for I2C — cannot be reconfigured as GPIO.
I2C_PINS: frozenset[int] = frozenset({2, 3})

#: BCM pins reserved for SPI — cannot be reconfigured as GPIO.
SPI_PINS: frozenset[int] = frozenset({7, 8, 9, 10, 11})

#: BCM pins reserved for hardware PWM — allowed as GPIO but flagged in reference file.
HARDWARE_PWM_PINS: frozenset[int] = frozenset({12, 13, 18, 19})

#: All reserved pins (cannot be used as general-purpose GPIO).
RESERVED_PINS: frozenset[int] = I2C_PINS | SPI_PINS

#: Pins available for general-purpose GPIO (GPIO_PINS minus reserved).
AVAILABLE_GPIO_PINS: frozenset[int] = GPIO_PINS - RESERVED_PINS

#: Valid pin modes.
VALID_MODES: frozenset[str] = frozenset({"in", "out"})

#: Valid pin values.
VALID_VALUES: frozenset[int] = frozenset({0, 1})


class PinMode(Enum):
    """GPIO pin direction."""
    IN = "in"
    OUT = "out"


@dataclass
class PinState:
    """State of a single GPIO pin."""
    pin: int
    mode: str = "in"
    value: int = 0
    exported: bool = False


# =========================================================================
# LAYER 1 — Backend interface and implementations
# =========================================================================

class GPIOBackend(ABC):
    """Abstract backend for GPIO operations. Subclasses: Mock, Sysfs."""

    @abstractmethod
    def export_pin(self, pin: int) -> None: ...

    @abstractmethod
    def unexport_pin(self, pin: int) -> None: ...

    @abstractmethod
    def set_mode(self, pin: int, mode: str) -> None: ...

    @abstractmethod
    def get_mode(self, pin: int) -> str: ...

    @abstractmethod
    def write_pin(self, pin: int, value: int) -> None: ...

    @abstractmethod
    def read_pin(self, pin: int) -> int: ...

    @abstractmethod
    def list_exported(self) -> list[int]: ...


class MockGPIOBackend(GPIOBackend):
    """In-memory GPIO backend for development and testing. No hardware needed."""

    def __init__(self) -> None:
        self._pins: dict[int, PinState] = {}

    def export_pin(self, pin: int) -> None:
        if pin not in self._pins:
            self._pins[pin] = PinState(pin=pin, exported=True)

    def unexport_pin(self, pin: int) -> None:
        self._pins.pop(pin, None)

    def set_mode(self, pin: int, mode: str) -> None:
        if pin in self._pins:
            self._pins[pin].mode = mode

    def get_mode(self, pin: int) -> str:
        return self._pins.get(pin, PinState(pin=pin)).mode

    def write_pin(self, pin: int, value: int) -> None:
        if pin in self._pins:
            self._pins[pin].value = value

    def read_pin(self, pin: int) -> int:
        return self._pins.get(pin, PinState(pin=pin)).value

    def list_exported(self) -> list[int]:
        return sorted(p for p, s in self._pins.items() if s.exported)


class SysfsGPIOBackend(GPIOBackend):
    """Real Raspberry Pi sysfs GPIO backend.

    Uses /sys/class/gpio/ for pin export, mode, and value. Only works on a
    real Pi with sysfs GPIO enabled. On non-Pi hosts, connect() raises.
    """

    GPIO_BASE = "/sys/class/gpio"

    def __init__(self) -> None:
        if not os.path.isdir(self.GPIO_BASE):
            raise SafetyViolation(
                f"sysfs GPIO not available: {self.GPIO_BASE} does not exist. "
                "Use MockGPIOBackend for development."
            )

    def _pin_path(self, pin: int, *parts: str) -> str:
        return os.path.join(self.GPIO_BASE, f"gpio{pin}", *parts)

    def export_pin(self, pin: int) -> None:
        with open(os.path.join(self.GPIO_BASE, "export"), "w") as f:
            f.write(str(pin))

    def unexport_pin(self, pin: int) -> None:
        with open(os.path.join(self.GPIO_BASE, "unexport"), "w") as f:
            f.write(str(pin))

    def set_mode(self, pin: int, mode: str) -> None:
        with open(self._pin_path(pin, "direction"), "w") as f:
            f.write(mode)

    def get_mode(self, pin: int) -> str:
        with open(self._pin_path(pin, "direction"), "r") as f:
            return f.read().strip()

    def write_pin(self, pin: int, value: int) -> None:
        with open(self._pin_path(pin, "value"), "w") as f:
            f.write(str(value))

    def read_pin(self, pin: int) -> int:
        with open(self._pin_path(pin, "value"), "r") as f:
            return int(f.read().strip())

    def list_exported(self) -> list[int]:
        exported = []
        for entry in os.listdir(self.GPIO_BASE):
            if entry.startswith("gpio") and entry[4:].isdigit():
                exported.append(int(entry[4:]))
        return sorted(exported)


# =========================================================================
# GPIO DRIVER — combines Layer 0 (constants) + Layer 1 (backend) + Layer 4 (HITL)
# =========================================================================

class GPIODriver(BaseMHSDriver):
    """MHS GPIO driver with 5-layer safety stack.

    Args:
        backend: GPIOBackend instance (Mock for dev, Sysfs for real Pi)
    """

    name = "gpio"
    irreversible_actions = {"write_pin", "set_mode", "unexport_pin"}

    def __init__(self, backend: Optional[GPIOBackend] = None) -> None:
        super().__init__(backend_name=backend.__class__.__name__ if backend else "none")
        self._backend: Optional[GPIOBackend] = backend

    # --- Layer 0 validation (called before any backend operation) ----------

    @staticmethod
    def _validate_pin(pin: int) -> None:
        """Layer 0 — reject pins that are not valid GPIO or are reserved."""
        if not isinstance(pin, int) or pin < 0:
            raise SafetyViolation(f"Invalid pin number: {pin!r} (must be non-negative int)")
        if pin not in GPIO_PINS:
            raise SafetyViolation(
                f"Pin {pin} is not a valid BCM GPIO pin. Valid pins: {sorted(GPIO_PINS)}"
            )
        if pin in RESERVED_PINS:
            reason = "I2C" if pin in I2C_PINS else "SPI"
            raise SafetyViolation(
                f"Pin {pin} is reserved for {reason} and cannot be used as GPIO"
            )

    @staticmethod
    def _validate_mode(mode: str) -> None:
        if mode not in VALID_MODES:
            raise SafetyViolation(
                f"Invalid mode {mode!r}. Valid modes: {sorted(VALID_MODES)}"
            )

    @staticmethod
    def _validate_value(value: int) -> None:
        if value not in VALID_VALUES:
            raise SafetyViolation(
                f"Invalid value {value!r}. Valid values: {sorted(VALID_VALUES)}"
            )

    # --- Lifecycle ---------------------------------------------------------

    def _connect(self) -> None:
        if self._backend is None:
            raise SafetyViolation("No backend configured. Pass MockGPIOBackend() or SysfsGPIOBackend().")

    def _disconnect(self) -> None:
        # Fail-closed: drop the backend handle. Post-teardown RPC → _ensure_connected raises.
        # Do NOT unexport pins on disconnect — that's an irreversible action needing HITL.
        # Just drop our reference so the driver can't be used until reconnect.
        pass  # backend handle stays; _connected flag gates access

    # --- Layer 1 + Layer 4 operations --------------------------------------

    def export_pin(self, pin: int, approved: bool = False) -> dict[str, Any]:
        """Export a pin for GPIO use. Read-only setup — no HITL needed."""
        self._ensure_connected()
        self._validate_pin(pin)
        assert self._backend is not None
        self._backend.export_pin(pin)
        return {"pin": pin, "exported": True, "mode": self._backend.get_mode(pin)}

    def set_mode(self, pin: int, mode: str, approved: bool = False) -> dict[str, Any]:
        """Set pin direction (in/out). Irreversible → HITL required."""
        self._ensure_connected()
        self.check_hitl("set_mode", approved)
        self._validate_pin(pin)
        self._validate_mode(mode)
        assert self._backend is not None
        self._backend.set_mode(pin, mode)
        return {"pin": pin, "mode": mode}

    def write_pin(self, pin: int, value: int, approved: bool = False) -> dict[str, Any]:
        """Write a value to a pin. Irreversible (could short hardware) → HITL required."""
        self._ensure_connected()
        self.check_hitl("write_pin", approved)
        self._validate_pin(pin)
        self._validate_value(value)
        assert self._backend is not None
        # Layer 1: pin must be exported and in 'out' mode before writing
        current_mode = self._backend.get_mode(pin)
        if current_mode != "out":
            raise SafetyViolation(
                f"Cannot write to pin {pin}: mode is {current_mode!r}, must be 'out'"
            )
        self._backend.write_pin(pin, value)
        return {"pin": pin, "value": value}

    def read_pin(self, pin: int) -> dict[str, Any]:
        """Read a pin value. Read-only → no HITL needed."""
        self._ensure_connected()
        self._validate_pin(pin)
        assert self._backend is not None
        value = self._backend.read_pin(pin)
        return {"pin": pin, "value": value}

    def unexport_pin(self, pin: int, approved: bool = False) -> dict[str, Any]:
        """Unexport a pin. Irreversible → HITL required."""
        self._ensure_connected()
        self.check_hitl("unexport_pin", approved)
        self._validate_pin(pin)
        assert self._backend is not None
        self._backend.unexport_pin(pin)
        return {"pin": pin, "unexported": True}

    # --- Discovery and reference file --------------------------------------

    def discover(self) -> dict[str, Any]:
        """Discover available GPIO pins and currently exported pins."""
        self._ensure_connected()
        assert self._backend is not None
        return {
            "driver": self.name,
            "available_pins": sorted(AVAILABLE_GPIO_PINS),
            "reserved_pins": {
                "i2c": sorted(I2C_PINS),
                "spi": sorted(SPI_PINS),
            },
            "hardware_pwm_pins": sorted(HARDWARE_PWM_PINS),
            "exported_pins": self._backend.list_exported(),
        }

    def get_reference_file(self) -> dict[str, Any]:
        """Generate the MHS reference file for this driver.

        Contains natural-language safety tags + machine-readable schema.
        This is what an agent reads to understand the device's capabilities
        and safety constraints before operating it.
        """
        return {
            "driver": "gpio",
            "description": "Raspberry Pi GPIO driver via sysfs",
            "capabilities": ["read_pin", "write_pin", "set_mode", "export_pin", "unexport_pin", "discover"],
            "safety_tags": [
                "Pins reserved for I2C (BCM 2,3) and SPI (BCM 7,8,9,10,11) cannot be reconfigured as GPIO",
                "write_pin requires the pin to be in 'out' mode — call set_mode first",
                "write_pin and set_mode are irreversible actions requiring human-in-the-loop approval",
                "Hardware PWM pins (BCM 12,13,18,19) are allowed as GPIO but have PWM capability",
                "Safety limits are constants, not config — no runtime override",
            ],
            "pin_map": {
                "available_gpio": sorted(AVAILABLE_GPIO_PINS),
                "reserved": {
                    "i2c": sorted(I2C_PINS),
                    "spi": sorted(SPI_PINS),
                },
                "hardware_pwm": sorted(HARDWARE_PWM_PINS),
            },
            "valid_modes": sorted(VALID_MODES),
            "valid_values": sorted(VALID_VALUES),
            "hitl_actions": sorted(self.irreversible_actions),
            "schema": {
                "read_pin": {"pin": "int (BCM number, must be available GPIO)"},
                "write_pin": {"pin": "int", "value": "int (0 or 1)", "approved": "bool (HITL)"},
                "set_mode": {"pin": "int", "mode": "str ('in' or 'out')", "approved": "bool (HITL)"},
                "export_pin": {"pin": "int"},
                "unexport_pin": {"pin": "int", "approved": "bool (HITL)"},
            },
        }
