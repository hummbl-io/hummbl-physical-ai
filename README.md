# HUMMBL Physical AI

## Purpose

Research and development workspace for connecting AI agents to physical hardware via the **Model Hardware Standard (MHS)** — Anthropic's provisional standard for safety-tagged driver layers accessed through MCP.

## Current Focus (2026-09-03)

Building three MHS driver prototypes as MCP servers, using patterns extracted from 9 ancestor repos in `mhs-study/`:

1. **GPIO driver** — Raspberry Pi GPIO control with sysfs backend
2. **Camera driver** — RPi Camera Module capture with picamera2 backend
3. **SO-101 arm driver** — LeRobot SO-101 6-DOF robotic arm with Feetech motor bus

Each driver implements a 5-layer safety stack (constants → backend validation → firmware fence → MCP handler validation → tool scope/HITL) with hardware-abstracted backends (mock for development, real for deployment).

## Repository Layout

```
docs/           — form responses, R&D plan, audit history
mhs-study/      — research: STUDY_GUIDE.md + 9 ancestor repo clones (gitignored)
drivers/        — MHS driver implementations (base, gpio, camera, arm)
tests/          — per-driver and integration tests
```

## Governance

- Maintained under HUMMBL governance; canonical repo is on GitHub (hummbl-io org).
- Changes should use branches, pull requests, and bus receipts for consequential updates.
- Do not add secrets, credentials, private keys, or unreviewed vendor code.
- Ancestor repos in `mhs-study/` are third-party reference clones (gitignored) — not our IP.

## License

Dual-licensed MIT OR Apache-2.0 — see [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT), and [LICENSE-APACHE](LICENSE-APACHE).
