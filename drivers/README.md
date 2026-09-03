# MHS Drivers

Three MHS (Model Hardware Standard) driver prototypes, each implementing a 5-layer safety stack. Built as MCP servers for Claude Code / agent operation, with hardware-abstracted backends for development without physical devices.

## 5-Layer Safety Stack

Every driver implements all 5 layers. The safety core (Layers 0-1, 4) is stdlib-only and fully testable without hardware or MCP.

| Layer | Purpose | Where |
|-------|---------|-------|
| 0 — constants | Safety limits as module-level constants, no setter, no runtime override | `drivers/<name>/__init__.py` |
| 1 — backend validation | Backend-specific param checks before any device I/O | `drivers/<name>/__init__.py` |
| 2 — firmware fence | Push position limits to firmware at boot (arm only) | `drivers/<name>/__init__.py` |
| 3 — MCP handler validation | Validate inputs at the MCP API boundary | `drivers/<name>/mcp_server.py` |
| 4 — tool scope / HITL | Irreversible actions require human-in-the-loop approval | `drivers/base/__init__.py` |

### Safety Principles (from ancestor research)

- **Safety limits are constants, not config** — no runtime override (Gently `stage.py` pattern)
- **Fail-closed teardown** — post-disconnect RPC errors, never silent success (Strands pattern)
- **Honest stop reporting** — report what was halted, not that you halted (Strands pattern)
- **E-stops bypass HITL unconditionally** — `stop` is always available
- **Read-only operations do not need HITL** — `read_pin`, `get_pose`, `capture_still`

## Drivers

### GPIO (`drivers/gpio/`)
Raspberry Pi GPIO control via sysfs. 26 BCM pins, with I2C (2,3) and SPI (7,8,9,10,11) reserved.
- **HITL actions:** `write_pin`, `set_mode`, `unexport_pin`
- **Read-only:** `read_pin`, `discover`, `export_pin`
- **Backends:** `MockGPIOBackend` (dev), `SysfsGPIOBackend` (real Pi)
- **Tests:** 39

### Camera (`drivers/camera/`)
Raspberry Pi Camera Module via picamera2. Read-only resource — no HITL for capture.
- **HITL actions:** none (read-only driver)
- **Video:** task lifecycle (`start_video` / `get_video_status` / `stop_video`)
- **E-stop:** `stop_video` always available
- **Backends:** `MockCameraBackend` (dev), `Picamera2Backend` (real Pi)
- **Tests:** 30

### Arm (`drivers/arm/`)
SO-101 6-DOF robotic arm via LeRobot FeetechMotorsBus. 6 STS3215 servos.
- **HITL actions:** `move_to`, `move_relative`, `open_gripper`, `close_gripper`
- **Read-only:** `get_pose`, `discover`
- **E-stop:** `stop` always available, bypasses HITL
- **Layer 2:** firmware position limits pushed to servos at boot
- **Relative motion cap:** 45° max per move (LeRobot `ensure_safe_goal_position` pattern)
- **Backends:** `MockArmBackend` (dev), `LeRobotArmBackend` (real SO-101)
- **Tests:** 36

## Architecture

```
drivers/
├── __init__.py              # exports base classes
├── base/__init__.py         # BaseMHSDriver, HITLGate, SafetyViolation, fail-closed teardown
├── gpio/
│   ├── __init__.py          # GPIODriver + backends (safety core, stdlib-only)
│   └── mcp_server.py        # Layer 3 MCP tool adapter (depends on mcp SDK)
├── camera/
│   ├── __init__.py          # CameraDriver + backends (safety core, stdlib-only)
│   └── mcp_server.py        # Layer 3 MCP tool adapter
├── arm/
│   ├── __init__.py          # ArmDriver + backends (safety core, stdlib-only)
│   └── mcp_server.py        # Layer 3 MCP tool adapter
└── reference_files/
    └── __init__.py          # reference-file compiler (manifest from all drivers)
```

## Running Tests

```bash
pip install -e ".[test]"
pytest                      # 105+ tests, all use mock backends, no hardware needed
```

## Running an MCP Server

```bash
pip install -e ".[mcp]"     # installs mcp SDK
python -c "
from drivers.gpio import GPIODriver, MockGPIOBackend
from drivers.gpio.mcp_server import run_gpio_mcp_server
run_gpio_mcp_server(GPIODriver(backend=MockGPIOBackend()))
"
```

The MCP server runs on stdio. Configure Claude Code to connect to it as an MCP server.

## Reference File Compilation

```python
from drivers.reference_files import compile_reference_manifest, manifest_to_markdown
from drivers.gpio import GPIODriver, MockGPIOBackend
from drivers.camera import CameraDriver, MockCameraBackend
from drivers.arm import ArmDriver, MockArmBackend

drivers = [GPIODriver(backend=MockGPIOBackend()),
           CameraDriver(backend=MockCameraBackend()),
           ArmDriver(backend=MockArmBackend())]
for d in drivers:
    d.connect()

manifest = compile_reference_manifest(drivers)
print(manifest_to_markdown(manifest))
```

The manifest is the top-level document an agent reads to discover what devices are available and how to operate them safely. When MHS access arrives, this is what the MHS reference-file compiler consumes.

## Ancestor Research

Driver patterns are extracted from 9 ancestor repos in `mhs-study/`:
- **Gently** (HHMI Janelia) — Layer 0 constants pattern, hardware safety limits
- **Strands Robots** — `HardwareDriver` Protocol, fail-closed teardown, honest stop reporting
- **LeRobot** (HuggingFace) — SO-101 joint specs, `ensure_safe_goal_position` relative motion cap
- **MCP Python SDK** — server/tool registration pattern
- **PyLabRobot**, **Janelia modular_client** — auto-generate-tool-surface pattern (reference file compiler)

See `mhs-study/STUDY_GUIDE.md` for the full reading path.
