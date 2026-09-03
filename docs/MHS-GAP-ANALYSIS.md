# MHS Spec Gap Analysis — What We Built vs What MHS Probably Requires

**Date:** 2026-09-04 (overnight R&D, Phase 4)
**Source:** Anthropic MHS announcement (Aug 27, 2026), modelhardwarestandard.com, partner reports (Genentech, HHMI Janelia, CMU, AWS, QuEra)

---

## What MHS Is (from the public spec)

The Model Hardware Standard is a shared specification for AI agents to safely operate physical devices. Key architectural elements from the public announcement:

### Core Primitives
1. **Standardized driver** — software that translates between OS and hardware device
2. **Simple primitives:** `read` (e.g. "get temperature") and `write` (e.g. "set temperature")
3. **Standard discovery format** — devices and agents find each other across networks without bespoke translators
4. **Natural-language tags** — driver contains tags that describe the device in natural language (what it measures, what can be adjusted, safety limits). Users write these or an agent interviews them.
5. **Reference file** — auto-generated from tags; gives the agent everything it needs to operate the device (characteristics, capabilities, safety limits)
6. **Three control mechanisms:** MCP, CLI, and code files (APIs)
7. **Safety limits live inside the driver, not the prompt** — an unsafe instruction is rejected before any actuator moves
8. **Model-agnostic** — any agent harness can access via standard protocols

### What the Driver Tags Carry
- What the device is (description in natural language)
- What it measures / what can be adjusted
- Safety limits the driver enforces
- Physical characteristics not discernible from code alone (e.g. weight of a robot arm, safety envelope of a laser stage)

### Orchestration Model
- Agent sequences steps across instruments
- Monitors results, adjusts parameters in real time
- For long-running or high-speed tasks: chains driver commands in code files
- Code files let devices carry out operations without the agent reasoning at each step

---

## What We Built (hummbl-physical-ai)

| Component | Status | MHS Alignment |
|-----------|--------|---------------|
| GPIO driver (sysfs) | ✅ Built, 39 tests | Partial — has read/write primitives |
| Camera driver (picamera2) | ✅ Built, 30 tests | Partial — read-only, video lifecycle |
| SO-101 arm driver (LeRobot) | ✅ Built, 36 tests | Partial — has move/read primitives |
| 5-layer safety stack | ✅ Built | **Strong alignment** — safety limits in driver, not prompt |
| MCP server adapters | ✅ Built, 13 runtime tests | **Strong alignment** — one of three control mechanisms |
| Reference file compiler | ✅ Built, 13 tests | **Strong alignment** — auto-generates from driver tags |
| Tamper-evident audit log | ✅ Built, 24 tests | **Beyond MHS spec** — forensic trail |
| Forward kinematics + Cartesian envelope | ✅ Built, 36 tests | **Beyond MHS spec** — physics-based safety |
| Integration test (multi-device) | ✅ Built, 14 tests | **Strong alignment** — multi-device orchestration |
| CLI tool | ❌ Not built | **Gap** — one of three control mechanisms |
| Code file API | ❌ Not built | **Gap** — one of three control mechanisms |
| Network discovery | ❌ Not built | **Gap** — devices don't discover each other across network |
| Natural-language tags | ⚠️ Partial | Reference file has description + capabilities, but not the full tag → reference file pipeline MHS describes |
| Read/write primitives | ⚠️ Partial | Our drivers use domain-specific methods (move_to, capture_still) not generic read/write |

---

## Gap Analysis

### GAP 1: Generic read/write primitives (CRITICAL)
**MHS spec:** Drivers expose simple `read` and `write` primitives.
**Our implementation:** Drivers expose domain-specific methods (`move_to`, `capture_still`, `read_pin`, `write_pin`).
**Impact:** An MHS agent expecting generic `read("temperature")` / `write("temperature", 25)` won't find them.
**Fix:** Add a generic `read(param)` / `write(param, value)` dispatch layer to each driver that maps to the domain-specific methods. This is a thin adapter, not a rewrite.
**Priority:** HIGH — this is the core MHS primitive.

### GAP 2: CLI tool (HIGH)
**MHS spec:** Three control mechanisms: MCP, CLI, code files.
**Our implementation:** MCP only. No CLI, no code file API.
**Impact:** Operators can't control devices from the command line without MCP. Code files can't chain driver commands.
**Fix:** Build a CLI tool (`mhs-cli`) that wraps each driver's methods. This is Phase 5 of tonight's R&D.
**Priority:** HIGH — planned for Phase 5.

### GAP 3: Code file API (HIGH)
**MHS spec:** Agents chain driver commands in code files for long-running/high-speed tasks.
**Our implementation:** No code file API. Each driver call is a one-shot RPC.
**Impact:** Can't run deterministic scripts that chain commands across devices without the agent reasoning at each step.
**Fix:** Expose a Python API that accepts a list of (driver, method, args) tuples and executes them as a batch. This is straightforward — the drivers already have the methods.
**Priority:** HIGH — natural follow-on from the CLI.

### GAP 4: Network discovery (MEDIUM)
**MHS spec:** Devices are discoverable in a standard format across networks.
**Our implementation:** Drivers are local objects. No network discovery, no service advertisement.
**Impact:** An agent on one machine can't discover drivers on another machine.
**Fix:** Wrap drivers in a network discovery layer (mDNS, Zeroconf, or a simple HTTP registry). This is a significant addition but not safety-critical.
**Priority:** MEDIUM — needed for multi-machine orchestration, not for single-device safety.

### GAP 5: Natural-language tag pipeline (MEDIUM)
**MHS spec:** Users write natural-language tags (or an agent interviews them). The driver auto-generates a reference file from tags.
**Our implementation:** The reference file is generated from hardcoded driver attributes (description, capabilities, safety_tags). There's no "tag" input format that users edit.
**Impact:** Users can't customize the natural-language description without editing Python code.
**Fix:** Add a YAML or JSON tag file that drivers load at connect time. The reference file compiler already generates from driver attributes — just make those attributes loadable from a file.
**Priority:** MEDIUM — the reference file exists, but the tag input format doesn't match MHS.

### GAP 6: Physical characteristics tags (LOW)
**MHS spec:** Tags carry physical characteristics not discernible from code (weight of robot arm, safety envelope of laser stage).
**Our implementation:** The arm driver has link lengths and workspace envelope in code (kinematics.py). No user-editable physical characteristics tags.
**Impact:** The weight of the arm, payload capacity, power consumption, etc. are not exposed to the agent.
**Fix:** Add a physical_characteristics section to the tag file (weight, payload, power, dimensions).
**Priority:** LOW — the kinematics constants cover the safety-critical physical properties.

### GAP 7: Multi-device orchestration API (LOW)
**MHS spec:** Agent orchestrates across multiple devices via a single line of code.
**Our implementation:** Each driver is independent. The integration test shows they coexist, but there's no orchestration API.
**Impact:** An agent must call each driver separately. No `fleet.execute([gpio.write, arm.move, camera.capture])` pattern.
**Fix:** Build a FleetOrchestrator that accepts a sequence of driver commands and executes them (sequentially or in parallel).
**Priority:** LOW — the integration test proves the drivers work together; the orchestration API is convenience.

---

## What We Have That MHS Doesn't Mention (Beyond-Spec)

### Tamper-evident audit log
Our SafetyAuditLog (extracted from Strands Robots) provides HMAC-signed, append-only, tamper-evident forensic trail for all safety events. MHS doesn't mention this — but it's critical for any physical AI deployment where safety events need post-incident analysis. This is a contribution we can make back to the MHS ecosystem.

### Cartesian safety envelope
Our forward kinematics + workspace envelope check adds a physics-based safety layer on top of per-joint angle limits. MHS mentions "safety envelope of a laser stage" as an example tag, but doesn't specify how the driver enforces it. Our implementation is a concrete answer.

### 5-layer safety stack
MHS says "safety limits live inside the driver, not the prompt." Our 5-layer stack (constants, backend validation, firmware fence, MCP validation, HITL) is a concrete architecture for how to structure those safety limits. MHS doesn't prescribe a specific layer architecture.

### Fail-closed teardown
MHS doesn't mention teardown behavior. Our drivers fail-closed: post-disconnect RPC errors, never silent success. This is a safety property MHS should require but doesn't mention.

### Honest stop reporting
MHS doesn't mention stop semantics. Our drivers report what was halted, not just that they halted. This matters for multi-device orchestration where one device's stop affects others.

---

## Recommendations

1. **Build the CLI tool (Phase 5 tonight)** — closes GAP 2, the easiest of the three control mechanisms to add
2. **Add generic read/write primitives** — closes GAP 1, the core MHS primitive. This is a thin adapter on each driver.
3. **Add code file API** — closes GAP 3, natural follow-on from CLI
4. **Add tag file format** — closes GAP 5, makes the reference file pipeline match MHS
5. **Defer network discovery** — GAP 4 is significant work and not safety-critical
6. **Contribute audit log + Cartesian envelope back to MHS** — these are beyond-spec features that strengthen the ecosystem

## Test Count (verified)

- GPIO: 39 tests (source: `tests/test_gpio_driver.py`)
- Camera: 30 tests (source: `tests/test_camera_driver.py`)
- Arm: 41 tests (source: `tests/test_arm_driver.py` — 36 + 5 Cartesian envelope)
- Kinematics: 31 tests (source: `tests/test_arm_kinematics.py`)
- Integration: 14 tests (source: `tests/test_integration.py`)
- Reference compiler: 13 tests (source: `tests/test_reference_compiler.py`)
- MCP runtime: 13 tests (source: `tests/test_mcp_runtime.py`)
- Safety audit: 24 tests + 1 skipped (source: `tests/test_safety_audit.py`)
- **Full suite: 205/205 passing, 1 skipped** (source: `pytest -q`, 2026-09-04)
