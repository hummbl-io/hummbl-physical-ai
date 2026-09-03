# MHS Access Form — HUMMBL, LLC Submission

**Date:** 2026-09-02 (evening)
**Submitted by:** Reuben Bowlby, HUMMBL, LLC
**Form:** "Using the Model Hardware Standard" (Anthropic MHS research preview)
**Source:** Clipboard history on Delta (`~/.local/state/omarchy/clipboard-history.json`)
**Purpose:** Durable record of the access request responses before clipboard history rolls over.

---

## Context

Anthropic announced **MHS (Model Hardware Standard)** — a provisional research-preview standard for connecting AI agents (Claude Code) to physical hardware via a standardized, safety-tagged driver layer accessed through MCP. HUMMBL, LLC filled out the Google Form to request access.

## Form Responses

### When could you or your team start testing MHS?

Immediately

### How do you or your organization intend to use MHS?

Both:
- Use AI agents to operate our equipment
- Add native MHS support to devices we manufacture

### Describe the devices and workflows you want to use with MHS, and what a successful outcome looks like.

> We are building a governed multi-agent AI operating system for autonomous 24/7/365 agent fleets. Our immediate interest is twofold: (1) using AI agents to orchestrate heterogeneous physical hardware — primarily Raspberry Pi-controlled devices, cameras, and small-scale robotics — through a standardized, safety-tagged driver layer, and (2) contributing MHS driver implementations for devices in our stack that lack one.
>
> Specific devices we want to connect: Raspberry Pi Camera (we noted the existing MHS Camera Driver — we'd extend this), GPIO-controlled actuators/sensors, USB serial instruments, and LeRobot-supported robotic arms (SO-100 class). We're also exploring MCP-connected lab-style workflows for local-first experimentation.
>
> A successful outcome: an agent discovers a device on the network via MHS, reads its reference file, operates it within declared safety limits without bespoke integration code, and chains multi-device workflows — all governed by our orchestration layer with audit trails. We'd consider it a win if a new device can be integrated in under an hour, matching the integration times reported by CMU and UW partners.
>
> We are particularly interested in the safety architecture: driver-enforced limits, interlocks, and emergency stops that operate independently of the model. This aligns with our governance-first design philosophy — we want safety in the driver, not the prompt.

### What outcomes are you most interested in?

- Faster device integration
- Safety evaluation of AI agents on physical equipment

### Anything else we should know?

> We have done extensive research into the MHS design lineage — including the Gently project at HHMI Janelia, the Model Context Protocol (which we already use), SiLA 2, PyLabRobot, and the Strands Robots library. We understand MHS is in a provisional research-preview state and that the spec is not yet open-source. We're prepared to work with a provisional specification, provide concrete feedback on the driver abstraction and safety-tag model, and contribute driver implementations back to the ecosystem.
>
> Our team is neurodivergent-founded and governance-first in approach — we care less about flashy demos and more about the audit trail, safety enforcement, and the boundary between model authority and driver authority. We'd be particularly useful partners for stress-testing the safety architecture and the natural-language tag → reference file generation pipeline.
>
> We are also interested in the open-source governance path: we understand MCP was donated to the Agentic AI Foundation under the Linux Foundation, and we'd want to contribute to MHS's eventual open-source release in a similar vendor-neutral model.

### If you work with an Anthropic account team, who is your point of contact?

(Not captured in clipboard — left blank or filled outside the copied text)

---

## Research Artifacts

The research underpinning these responses lives in `mhs-study/STUDY_GUIDE.md` — a curated reading path through 9 cloned ancestor repos (Gently, Gently-meta, MCP spec/SDK, PyLabRobot, Strands Robots, LeRobot, Janelia modular/serial clients) organized into 6 phases covering the 5-layer safety architecture, driver Protocol pattern, MCP access path, discovery/auto-method-creation, target hardware APIs, and the registry pattern.

## Next Steps

1. Build the three MCP driver prototypes (GPIO, RPi Camera, SO-101 arm) while waiting for MHS access — see `docs/RND-PLAN-2026-09-03.md`.
2. When MHS access arrives, wrap existing drivers with the MHS reference-file compiler.
3. Contribute driver implementations back to the MHS ecosystem.
