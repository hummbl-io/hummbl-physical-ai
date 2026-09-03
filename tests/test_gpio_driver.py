"""Tests for the GPIO MHS driver — 5-layer safety stack.

Tests the safety core (stdlib-only, no MCP dependency):
- Layer 0: pin map constants — reserved pins rejected, invalid pins rejected
- Layer 1: backend validation — mode/value validation, write-before-mode-set rejected
- Layer 4: HITL gate — write_pin/set_mode/unexport_pin refused without approval
- Fail-closed teardown: post-disconnect RPC raises
- Mock backend round-trip: export → set_mode → write → read
- Reference file generation
- MCP tool adapter: build_gpio_tools() returns correct tool set
"""

from __future__ import annotations

import pytest

from drivers.base import HITLRequired, SafetyViolation
from drivers.gpio import (
    AVAILABLE_GPIO_PINS,
    GPIODriver,
    GPIO_PINS,
    I2C_PINS,
    MockGPIOBackend,
    RESERVED_PINS,
    SPI_PINS,
)
from drivers.gpio.mcp_server import build_gpio_tools


@pytest.fixture
def driver():
    """A connected GPIO driver with mock backend."""
    d = GPIODriver(backend=MockGPIOBackend())
    d.connect()
    return d


# === Layer 0: Pin map constants ===

class TestLayer0PinMap:
    def test_reserved_pins_are_subset_of_gpio_pins(self):
        assert RESERVED_PINS.issubset(GPIO_PINS)

    def test_i2c_and_spi_disjoint(self):
        assert I2C_PINS.isdisjoint(SPI_PINS)

    def test_available_pins_exclude_reserved(self):
        assert AVAILABLE_GPIO_PINS.isdisjoint(RESERVED_PINS)

    def test_available_pins_nonempty(self):
        assert len(AVAILABLE_GPIO_PINS) > 0

    @pytest.mark.parametrize("pin", sorted(I2C_PINS))
    def test_i2c_pins_rejected(self, driver, pin):
        with pytest.raises(SafetyViolation, match="reserved for I2C"):
            driver.export_pin(pin)

    @pytest.mark.parametrize("pin", sorted(SPI_PINS))
    def test_spi_pins_rejected(self, driver, pin):
        with pytest.raises(SafetyViolation, match="reserved for SPI"):
            driver.export_pin(pin)

    def test_invalid_pin_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="not a valid BCM GPIO pin"):
            driver.export_pin(99)

    def test_negative_pin_rejected(self, driver):
        with pytest.raises(SafetyViolation, match="must be non-negative int"):
            driver.export_pin(-1)


# === Layer 1: Backend validation ===

class TestLayer1Validation:
    def test_export_and_read(self, driver):
        result = driver.export_pin(4)
        assert result["exported"] is True
        val = driver.read_pin(4)
        assert val["pin"] == 4
        assert val["value"] in (0, 1)

    def test_set_mode_invalid(self, driver):
        driver.export_pin(5)
        with pytest.raises(SafetyViolation, match="Invalid mode"):
            driver.set_mode(5, "pwm", approved=True)

    def test_write_invalid_value(self, driver):
        driver.export_pin(6)
        driver.set_mode(6, "out", approved=True)
        with pytest.raises(SafetyViolation, match="Invalid value"):
            driver.write_pin(6, 5, approved=True)

    def test_write_before_mode_set_rejected(self, driver):
        """Layer 1: cannot write to a pin that is not in 'out' mode."""
        driver.export_pin(17)
        # Default mode is 'in' — writing must fail
        with pytest.raises(SafetyViolation, match="must be 'out'"):
            driver.write_pin(17, 1, approved=True)

    def test_full_round_trip(self, driver):
        """Export → set_mode(out) → write(1) → read(1) → write(0) → read(0)."""
        driver.export_pin(18)
        driver.set_mode(18, "out", approved=True)
        driver.write_pin(18, 1, approved=True)
        assert driver.read_pin(18)["value"] == 1
        driver.write_pin(18, 0, approved=True)
        assert driver.read_pin(18)["value"] == 0


# === Layer 4: HITL gate ===

class TestLayer4HITL:
    def test_write_pin_without_approval_rejected(self, driver):
        driver.export_pin(4)
        driver.set_mode(4, "out", approved=True)
        with pytest.raises(HITLRequired, match="write_pin"):
            driver.write_pin(4, 1)

    def test_write_pin_with_approval_succeeds(self, driver):
        driver.export_pin(4)
        driver.set_mode(4, "out", approved=True)
        result = driver.write_pin(4, 1, approved=True)
        assert result["value"] == 1

    def test_set_mode_without_approval_rejected(self, driver):
        driver.export_pin(5)
        with pytest.raises(HITLRequired, match="set_mode"):
            driver.set_mode(5, "out")

    def test_set_mode_with_approval_succeeds(self, driver):
        driver.export_pin(5)
        result = driver.set_mode(5, "out", approved=True)
        assert result["mode"] == "out"

    def test_unexport_without_approval_rejected(self, driver):
        driver.export_pin(6)
        with pytest.raises(HITLRequired, match="unexport_pin"):
            driver.unexport_pin(6)

    def test_read_pin_no_hitl_needed(self, driver):
        """Read-only operations do not need HITL."""
        driver.export_pin(4)
        result = driver.read_pin(4)
        assert "value" in result

    def test_export_pin_no_hitl_needed(self, driver):
        """Export is setup, not irreversible — no HITL."""
        result = driver.export_pin(5)
        assert result["exported"] is True


# === Fail-closed teardown ===

class TestFailClosedTeardown:
    def test_post_disconnect_rpc_raises(self, driver):
        """After disconnect, any RPC must raise, not silently succeed."""
        driver.export_pin(4)
        driver.disconnect()
        with pytest.raises(SafetyViolation, match="not connected"):
            driver.read_pin(4)
        with pytest.raises(SafetyViolation, match="not connected"):
            driver.write_pin(4, 1, approved=True)

    def test_reconnect_works(self, driver):
        driver.export_pin(4)
        driver.disconnect()
        driver.connect()
        driver.export_pin(4)  # should work again
        assert driver.is_connected


# === Discovery and reference file ===

class TestDiscoveryAndReference:
    def test_discover(self, driver):
        result = driver.discover()
        assert "available_pins" in result
        assert "reserved_pins" in result
        assert "exported_pins" in result
        assert all(p in AVAILABLE_GPIO_PINS for p in result["available_pins"])

    def test_reference_file(self, driver):
        ref = driver.get_reference_file()
        assert ref["driver"] == "gpio"
        assert "safety_tags" in ref
        assert "pin_map" in ref
        assert "hitl_actions" in ref
        assert "write_pin" in ref["hitl_actions"]
        assert "set_mode" in ref["hitl_actions"]
        assert "schema" in ref

    def test_reference_file_lists_all_capabilities(self, driver):
        ref = driver.get_reference_file()
        caps = ref["capabilities"]
        assert "read_pin" in caps
        assert "write_pin" in caps
        assert "set_mode" in caps
        assert "discover" in caps


# === MCP tool adapter ===

class TestMCPToolAdapter:
    def test_build_tools_returns_all_operations(self, driver):
        tools = build_gpio_tools(driver)
        expected = {"discover", "read_pin", "write_pin", "set_mode", "export_pin", "unexport_pin", "get_reference"}
        assert set(tools.keys()) == expected

    def test_tool_funcs_have_schemas(self, driver):
        tools = build_gpio_tools(driver)
        for name, spec in tools.items():
            assert "func" in spec
            assert "description" in spec
            assert "input_schema" in spec
            assert spec["input_schema"]["type"] == "object"

    def test_tool_read_pin_works(self, driver):
        tools = build_gpio_tools(driver)
        driver.export_pin(4)
        result = tools["read_pin"]["func"](pin=4)
        assert result["ok"] is True

    def test_tool_write_pin_hitl_enforced(self, driver):
        """The MCP tool must surface HITLRequired as an error, not crash."""
        tools = build_gpio_tools(driver)
        driver.export_pin(4)
        driver.set_mode(4, "out", approved=True)
        result = tools["write_pin"]["func"](pin=4, value=1, approved=False)
        assert "error" in result
        assert "HITL" in result["error"]

    def test_tool_write_pin_with_approval(self, driver):
        tools = build_gpio_tools(driver)
        driver.export_pin(4)
        driver.set_mode(4, "out", approved=True)
        result = tools["write_pin"]["func"](pin=4, value=1, approved=True)
        assert result["ok"] is True
        assert result["data"]["value"] == 1

    def test_tool_safety_violation_surfaced(self, driver):
        """Reserved pin rejection surfaces as error, not crash."""
        tools = build_gpio_tools(driver)
        result = tools["read_pin"]["func"](pin=2)  # I2C pin
        assert "error" in result
        assert "reserved" in result["error"]

    def test_tool_get_reference(self, driver):
        tools = build_gpio_tools(driver)
        result = tools["get_reference"]["func"]()
        assert result["ok"] is True
        assert result["data"]["driver"] == "gpio"


# === Backend without driver (unit test mock backend directly) ===

class TestMockBackend:
    def test_export_unexport_cycle(self):
        backend = MockGPIOBackend()
        backend.export_pin(4)
        assert 4 in backend.list_exported()
        backend.unexport_pin(4)
        assert 4 not in backend.list_exported()

    def test_write_read(self):
        backend = MockGPIOBackend()
        backend.export_pin(17)
        backend.set_mode(17, "out")
        backend.write_pin(17, 1)
        assert backend.read_pin(17) == 1
