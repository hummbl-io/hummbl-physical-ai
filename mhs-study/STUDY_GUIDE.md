# MHS Driver Development Study Guide

A curated reading path through the 9 cloned ancestor repos, organized by what
each teaches you about building MHS drivers for the Pi 5 + RPi Camera + SO-101.

## Repo Index

| Dir | Repo | What it teaches |
|-----|------|-----------------|
| `gently/` | gently-project/gently | The safety architecture (5-layer stack) |
| `gently-meta/` | pskeshu/gently-meta | Centralized registry pattern |
| `mcp-spec/` | modelcontextprotocol/modelcontextprotocol | The spec MHS integrates with |
| `mcp-python-sdk/` | modelcontextprotocol/python-sdk | How to build an MCP server (MHS access path) |
| `pylabrobot/` | PyLabRobot/pylabrobot | Machine-agnostic backend/frontend split |
| `strands-robots/` | strands-labs/robots | Production agent-to-hardware safety + driver Protocol |
| `lerobot/` | huggingface/lerobot | The SO-101 arm's native API |
| `modular_client_python/` | janelia-pypi/modular_client_python | Auto-discovery + auto-create methods |
| `serial_interface_python/` | janelia-pypi/serial_interface_python | Serial port discovery (for GPIO/camera) |

---

## Phase 1: The Safety Architecture (read first, most important)

**Goal:** Internalize the 5-layer safety stack before writing any driver code.

### 1a. Gently's immutable safety constants

Read these two files in full. They are the single most important pattern for
MHS driver development — safety limits as module-level constants that no layer
above can widen.

- `gently/gently/hardware/dispim/devices/stage.py` lines 18-42
  - XY stage safety limits as module constants
  - The comment block explains the 5-layer philosophy
  - Note the inset (~840-860µm) to absorb joystick overshoot

- `gently/gently/hardware/dispim/devices/optical.py` lines 95-129
  - Laser power hard limits per wavelength
  - 488nm tightened to 2-6% to protect samples
  - "This is the bottom line of safety; any orchestrator-level rule must stay within these bounds"

### 1b. Gently's plugin contracts

- `gently/gently/harness/protocols.py` (64 lines, read in full)
  - `HardwareProtocol`: what a hardware plugin exports
  - `CAPABILITIES` set: `xy_stage`, `z_control`, `volume`, `snap`, etc.
  - `HARDWARE_DESCRIPTION` as markdown for LLM context — this is the
    ancestor of MHS's natural-language tags

### 1c. Gently's Microscope base class (the plan-based abstraction)

- `gently/gently/harness/microscope.py` (379 lines)
  - Auto-discovers `_plan_*` methods via `dir()` inspection
  - `execute(plan, **params)` dispatches to `self._plan_{plan}()`
  - This is the pattern: the driver auto-generates its tool surface from
    the methods it implements, not from a hand-written schema

### 1d. Gently's device layer (HTTP validation + firmware fence)

- `gently/gently/hardware/dispim/device_layer.py` — focus on:
  - Lines 344-383: firmware-level fence (pushes bounds to ASI Tiger at boot)
  - Lines 2649-2685: HTTP handler validation (rejects with 400 before device.set())
  - The `asyncio.Queue[PlanRequest]` pattern for serializing commands

### 1e. Gently's agent autonomy backstop

- `gently/gently/harness/tools/registry.py` lines 485-499
  - During autonomous turns, irreversible tools are blocked
  - The blocked set is supplied by the agent, not hardcoded in the registry

---

## Phase 2: The Driver Protocol Pattern

**Goal:** Understand the contract a hardware driver satisfies when an agent
calls it.

### 2a. Strands Robots' HardwareDriver Protocol

- `strands-robots/strands_robots/drivers/base.py` (272 lines, read in full)
  - The `HardwareDriver` Protocol — structural, not nominal
  - Four tool members: `tool_name`, `tool_type`, `tool_spec`, `stream`
  - Command path: `send_action`
  - Task path: `start_task`, `run_policy`, `get_task_status`, `stop_task`
  - Lifecycle: `get_status`, `stop`, `cleanup`
  - The module docstring explains what is deliberately absent and why
  - `halt_failure_detail()` — how to report a halt that did not complete

### 2b. Strands Robots' Device Connect adapter

- `strands-robots/strands_robots/device_connect/robot_driver.py` (328 lines)
  - How a Robot is wrapped as a Device Connect device
  - The `_stop_task_refusal` pattern — conservative halt reporting
  - "Only an envelope that AFFIRMATIVELY reports a failure is flagged"

### 2c. Strands Robots' security model

Read the security docs page (already fetched, key sections):
- Tool scoping as the single most effective mitigation
- Out-of-band human approval (prompt injection can't smuggle it)
- Safety-critical command surface blocklist
- mTLS + ACL (identity + least privilege)
- Fail-closed teardown (`disconnect()` drops the hardware handle)

---

## Phase 3: The MCP Access Path

**Goal:** Learn how to expose hardware as MCP tools — this is MHS's
first-class access path.

### 3a. MCP server basics

- `mcp-python-sdk/examples/mcpserver/echo.py` (28 lines)
  - The simplest MCP server: `MCPServer("name")` + `@mcp.tool()` decorator
  - Also shows `@mcp.resource()` and `@mcp.prompt()`

### 3b. MCP server with complex inputs

- `mcp-python-sdk/examples/mcpserver/complex_inputs.py`
  - How to define tools with structured input schemas
  - The pattern for typed parameters that an agent can discover

### 3c. MCP spec (reference, not cover-to-cover)

- `mcp-spec/` — the protocol specification
  - Skim the primitives: `tools/call`, `resources/read`, `resources/list`
  - MHS maps: `read` → `resources/read`, `write` → `tools/call`
  - Discovery → `resources/list` + tool schemas

---

## Phase 4: Discovery and Auto-Method-Creation

**Goal:** Understand how to auto-discover devices and auto-generate the
tool surface from device introspection.

### 4a. Janelia's port-scan discovery

- `serial_interface_python/serial_interface/serial_interface.py` lines 450-494
  - OS-specific serial port enumeration (Linux/Windows/Darwin)
  - This is how you'll find the Pi's GPIO and camera devices

- `modular_client_python/modular_client/modular_client.py` lines 511-569
  - `find_modular_device_ports()` — probe each port, call `getDeviceId`
  - Non-modular devices fail to parse and are skipped
  - `ModularClients` auto-populates a dict indexed by name/form_factor/serial

### 4b. Janelia's auto-method-creation

- `modular_client_python/modular_client/modular_client.py` lines 207-213
  - `_create_methods()` — the key pattern:
    1. Call method ID 0 (`getMethodIds`) to get `{name: id}` map
    2. For each method, create a `functools.partial` bound to the id
    3. Set it as an attribute on the client with a docstring from `??`
  - After construction, `dev.set_channel_on(3)` is a real attribute
  - **This is the pattern MHS generalizes**: auto-generate the tool surface
    from device introspection, not from hand-written bindings

---

## Phase 5: The Target Hardware APIs

**Goal:** Understand the native APIs you'll be wrapping with MHS drivers.

### 5a. LeRobot SO-101 arm (confirmed path)

The SO-101 is implemented as `SOFollower` in `lerobot/src/lerobot/robots/so_follower/`.
Key files:

- `lerobot/src/lerobot/robots/robot.py` — the `Robot` ABC (211 lines)
- `lerobot/src/lerobot/robots/so_follower/so_follower.py` — the SO-101 implementation
  - Line 51-62: `FeetechMotorsBus` with 6 STS3215 servos:
    - `shoulder_pan` (Motor 1), `shoulder_lift` (Motor 2), `elbow_flex` (Motor 3),
    - `wrist_flex` (Motor 4), `wrist_roll` (Motor 5), `gripper` (Motor 6)
  - The gripper uses `MotorNormMode.RANGE_0_100`; body joints use `DEGREES` or `RANGE_M100_100`
- `lerobot/src/lerobot/robots/utils.py` lines 93-128 — `ensure_safe_goal_position()`
  - **Already a Layer 1 safety check**: caps relative motion magnitude per joint
  - Your MHS driver adds Layer 0 (absolute angle constants) on top of this
- `lerobot/src/lerobot/motors/feetech/` — Feetech motor bus implementation
  - This is the serial protocol layer your driver will wrap
- `lerobot/src/lerobot/cameras/` — camera abstraction (for the SO-101's wrist camera)

The SO-101 connects via USB serial. Your MHS driver will:
1. Discover the USB port (Janelia pattern: port-scan + device ID query)
2. Instantiate `FeetechMotorsBus` with the 6 motor definitions
3. Wrap `bus.write()` with Layer 0 absolute limits + Layer 3 MCP validation
4. Expose `read` (joint positions) and `write` (goal positions) via MCP tools

### 5b. PyLabRobot's backend/frontend split

- `pylabrobot/` — focus on:
  - `pylabrobot/resources/` — how labware is described
  - `pylabrobot/instruments/` — how instruments are abstracted
  - The backend/frontend pattern: frontend is machine-agnostic,
    backend translates to vendor-specific commands
  - **This is the pattern for MHS**: the driver is the backend, the
    reference file is the frontend's schema

---

## Phase 6: The Registry Pattern (for later, multi-device fleets)

**Goal:** Understand how to register and discover devices across a fleet.

### 6a. Gently's decentralized mesh discovery

- `gently/gently/mesh/discovery.py` (299 lines) — UDP broadcast, HMAC heartbeats
- `gently/gently/mesh/verse_map.py` (184 lines) — persistent topology map
- `gently/gently/mesh/capability_provider.py` (238 lines) — dynamic GPU/role detection

### 6b. Gently-meta's centralized registry

- `gently-meta/gently_meta/microscope_registry.py` (505 lines)
  - JSON-backed registry with `MicroscopeCapability` dataclass
  - `find_suitable()` — match by type, capabilities, wavelengths, magnification
  - **For HUMMBL**: this is the pattern for a fleet-wide device registry

---

## Reading Order (recommended)

If you have limited time, read in this order:

1. **`gently/.../stage.py` lines 18-42** — the safety philosophy (10 min)
2. **`gently/.../protocols.py`** — the plugin contract (5 min)
3. **`strands-robots/.../drivers/base.py`** — the driver Protocol (20 min)
4. **`mcp-python-sdk/examples/mcpserver/echo.py`** — MCP server basics (5 min)
5. **`modular_client_python/.../modular_client.py` lines 207-213** — auto-method-creation (5 min)
6. **`gently/.../microscope.py`** — plan-based abstraction (15 min)
7. **`gently/.../optical.py` lines 95-129** — per-wavelength limits (5 min)
8. **`strands-robots/.../device_connect/robot_driver.py`** — Device Connect adapter (20 min)

Total: ~85 minutes for the essential patterns.

---

## The MHS Driver You'll Build

Based on this research, here's the architecture for your three drivers:

```
┌─────────────────────────────────────────────────────────────┐
│                     MCP Client (Claude)                      │
└──────────────────────────┬──────────────────────────────────┘
                           │ MCP protocol (stdio/SSE)
┌──────────────────────────▼──────────────────────────────────┐
│                    MHS MCP Server                            │
│  ┌─────────────┐ ┌─────────────┐ ┌─────────────────────┐   │
│  │ GPIO Driver │ │ Camera Driver│ │ SO-101 Arm Driver  │   │
│  │             │ │             │ │                     │   │
│  │ Layer 0:    │ │ Layer 0:    │ │ Layer 0:            │   │
│  │ pin limits  │ │ resolution  │ │ joint angle limits  │   │
│  │ (constants) │ │ limits      │ │ (constants)         │   │
│  │             │ │ (constants) │ │                     │   │
│  │ Layer 1:    │ │ Layer 1:    │ │ Layer 1:            │   │
│  │ sysfs write │ │ picamera2   │ │ lerobot motor bus   │   │
│  │ validation  │ │ param check │ │ .set() validation   │   │
│  │             │ │             │ │                     │   │
│  │ Layer 2:    │ │ Layer 2:    │ │ Layer 2:            │   │
│  │ N/A (no FW) │ │ N/A         │ │ servo firmware      │   │
│  │             │ │             │ │ position limits     │   │
│  │             │ │             │ │                     │   │
│  │ Layer 3:    │ │ Layer 3:    │ │ Layer 3:            │   │
│  │ MCP handler │ │ MCP handler │ │ MCP handler         │   │
│  │ validation  │ │ validation  │ │ validation          │   │
│  │             │ │             │ │                     │   │
│  │ Layer 4:    │ │ Layer 4:    │ │ Layer 4:            │   │
│  │ tool scope  │ │ tool scope  │ │ tool scope + HITL   │   │
│  │ (irrevocable│ │ (read-only  │ │ (irrevocable action │   │
│  │  actions)   │ │  resource)  │ │  approval)          │   │
│  └──────┬──────┘ └──────┬──────┘ └──────────┬──────────┘   │
│         │               │                   │               │
│  ┌──────▼──────┐ ┌──────▼──────┐ ┌──────────▼──────────┐   │
│  │ Reference   │ │ Reference   │ │ Reference           │   │
│  │ File:       │ │ File:       │ │ File:               │   │
│  │ 23 GPIOs,   │ │ camera      │ │ 6 joints + gripper, │   │
│  │ pin modes,  │ │ caps,       │ │ angle ranges,       │   │
│  │ safety tags │ │ safety tags │ │ torque limits,      │   │
│  │             │ │             │ │ safety tags         │   │
│  └─────────────┘ └─────────────┘ └─────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
         │                  │                   │
    ┌────▼────┐        ┌────▼────┐        ┌─────▼─────┐
    │ Pi 5    │        │ RPi Cam │        │ SO-101    │
    │ GPIO    │        │ Module  │        │ via USB   │
    └─────────┘        └─────────┘        └───────────┘
```

### Driver 1: GPIO (simplest, build first)

- **Layer 0:** Pin mode restrictions (some pins are I2C/SPI, can't be GPIO)
- **Layer 1:** `sysfs` write validation (export, direction, value)
- **Layer 2:** N/A (GPIO has no firmware fence)
- **Layer 3:** MCP handler validates pin number and value before sysfs write
- **Layer 4:** Writing to physical pins is irreversible (could short) → HITL
- **Reference file:** 23 GPIO pins, modes, safety tags ("do not drive MISO/MOSI as output")
- **Discovery:** `/sys/class/gpio/` enumeration + `/dev/gpiomem`

### Driver 2: RPi Camera (read-mostly, build second)

- **Layer 0:** Resolution/fps limits as constants
- **Layer 1:** `picamera2` parameter validation
- **Layer 2:** N/A
- **Layer 3:** MCP handler validates capture params
- **Layer 4:** Read-only resource (no HITL needed for capture)
- **Reference file:** Sensor capabilities, resolution modes, safety tags ("do not exceed 60fps continuous")
- **Discovery:** `/dev/video0` + picamera2 sensor probe

### Driver 3: SO-101 Arm (most complex, build last)

- **Layer 0:** Joint angle limits as constants (per-joint min/max)
- **Layer 1:** LeRobot motor bus `.set()` validation
- **Layer 2:** Feetech/Dynamixel firmware position limits (push at boot)
- **Layer 3:** MCP handler validates target pose before sending
- **Layer 4:** All motion is irreversible → HITL approval required
- **Reference file:** 6 joints + gripper, angle ranges, torque limits, weight, safety tags
- **Discovery:** USB serial port scan + LeRobot's `find_motors_bus()`

---

## Key Patterns to Internalize

### Pattern: Safety limits are constants, not config

From Gently's `stage.py`:
```python
# NOT this:
class XYStage:
    def __init__(self, x_min=-2252.1, x_max=983.0):
        self.x_min = x_min  # can be overridden at runtime!

# THIS:
XY_STAGE_X_MIN_UM: float = -2252.1  # module constant, no setter
XY_STAGE_X_MAX_UM: float = 983.0
```

### Pattern: Auto-generate the tool surface

From Janelia's `modular_client.py`:
```python
def _create_methods(self):
    self._method_dict = self._get_method_dict()  # introspect
    for method_name, method_id in sorted(self._method_dict.items()):
        method_func = functools.partial(self._method_func_base, method_id)
        method_func.__name__ = method_name
        method_func.__doc__ = self._create_method_docstring(method_id)
        setattr(self, method_name, method_func)
```

### Pattern: Fail-closed teardown

From Strands Robots' device-connect docs:
```python
def disconnect(self):
    """Drop the handle to the hardware link."""
    self._link = None  # post-teardown RPC → "link not connected", not silent success
```

### Pattern: Honest stop reporting

From Strands Robots:
```python
# Report what you halted, not that you halted
# A sim with nothing to halt → success with empty stopped list
# A refused stop → error with reason
# NEVER report "stopped" when you don't know
```

### Pattern: Conservative halt failure detection

From Strands Robots' `robot_driver.py`:
```python
# Only flag an envelope that AFFIRMATIVELY reports failure
# Anything else (no response, unknown shape) → leave alone
# A false "did not stop" trains operators to ignore warnings
```

---

## What to Build While Waiting for MHS Access

You don't need the MHS spec to start. Build the three drivers as MCP servers
using the patterns above. When MHS access arrives, you'll wrap your existing
drivers with the MHS reference-file compiler — the safety layers and MCP
tool surface stay the same.

1. **Build GPIO MCP server** — smallest, fastest feedback loop
2. **Build Camera MCP server** — read-mostly, low risk
3. **Build SO-101 MCP server** — highest complexity, highest learning

Each one teaches you the full stack: Layer 0 constants → Layer 1 validation →
Layer 3 MCP handler → Layer 4 tool scoping → reference file generation.
