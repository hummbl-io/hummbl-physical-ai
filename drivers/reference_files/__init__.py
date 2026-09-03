"""MHS reference-file compiler.

Generates a combined MHS reference manifest from all connected drivers.
This is the auto-generate-tool-surface pattern from Janelia's modular_client.py:
a driver introspects itself and emits a machine-readable reference file that
an agent reads to understand the device's capabilities and safety constraints.

When MHS access arrives, this manifest is what the MHS reference-file compiler
consumes to register the driver with the MHS ecosystem.

Usage:
    from drivers.reference_files import compile_reference_manifest
    from drivers.gpio import GPIODriver, MockGPIOBackend
    from drivers.camera import CameraDriver, MockCameraBackend
    from drivers.arm import ArmDriver, MockArmBackend

    drivers = [
        GPIODriver(backend=MockGPIOBackend()),
        CameraDriver(backend=MockCameraBackend()),
        ArmDriver(backend=MockArmBackend()),
    ]
    for d in drivers:
        d.connect()
    manifest = compile_reference_manifest(drivers)
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from drivers.base import BaseMHSDriver


def compile_reference_manifest(drivers: list[BaseMHSDriver]) -> dict[str, Any]:
    """Compile a combined MHS reference manifest from multiple drivers.

    Each driver contributes its reference file (capabilities, safety tags,
    schema). The manifest is the top-level document an agent reads to
    discover what devices are available and how to operate them safely.

    Args:
        drivers: List of connected MHS drivers

    Returns:
        A dict manifest with version, timestamp, and per-driver reference files
    """
    manifest: dict[str, Any] = {
        "mhs_version": "0.1.0-research-preview",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "driver_count": len(drivers),
        "drivers": {},
        "safety_architecture": {
            "layers": [
                "Layer 0 — constants: safety limits as module-level constants, no setter",
                "Layer 1 — backend validation: backend-specific param checks before device I/O",
                "Layer 2 — firmware fence: push limits to firmware at boot (optional, per-device)",
                "Layer 3 — MCP handler validation: validate inputs at the tool/API boundary",
                "Layer 4 — tool scope / HITL: irreversible actions require human approval",
            ],
            "principles": [
                "Safety limits are constants, not config — no runtime override",
                "Fail-closed teardown: post-disconnect RPC errors, never silent success",
                "Honest stop reporting: report what was halted, not that you halted",
                "E-stops bypass HITL unconditionally",
                "Read-only operations do not need HITL",
            ],
        },
    }

    for driver in drivers:
        ref = driver.get_reference_file()
        driver_name = ref["driver"]
        manifest["drivers"][driver_name] = {
            **ref,
            "connected": driver.is_connected,
            "backend": driver._backend_name,
        }

    return manifest


def manifest_to_json(manifest: dict[str, Any], indent: int = 2) -> str:
    """Serialize a reference manifest to JSON."""
    return json.dumps(manifest, indent=indent, sort_keys=False, default=str)


def manifest_to_markdown(manifest: dict[str, Any]) -> str:
    """Serialize a reference manifest to Markdown for human reading.

    This is the natural-language-tag surface of the MHS reference file —
    what a human operator or agent reads to understand the device fleet.
    """
    lines = [
        f"# MHS Reference Manifest",
        f"",
        f"**MHS version:** {manifest['mhs_version']}  ",
        f"**Generated:** {manifest['generated_at']}  ",
        f"**Drivers:** {manifest['driver_count']}",
        f"",
        f"## Safety Architecture",
        f"",
        f"### Layers",
        f"",
    ]
    for layer in manifest["safety_architecture"]["layers"]:
        lines.append(f"- {layer}")
    lines.append("")
    lines.append("### Principles")
    lines.append("")
    for principle in manifest["safety_architecture"]["principles"]:
        lines.append(f"- {principle}")
    lines.append("")

    for driver_name, ref in manifest["drivers"].items():
        lines.append(f"## Driver: {driver_name}")
        lines.append("")
        lines.append(f"**Description:** {ref.get('description', 'N/A')}  ")
        lines.append(f"**Backend:** {ref.get('backend', 'N/A')}  ")
        lines.append(f"**Connected:** {ref.get('connected', False)}")
        lines.append("")
        lines.append("### Safety Tags")
        lines.append("")
        for tag in ref.get("safety_tags", []):
            lines.append(f"- {tag}")
        lines.append("")
        lines.append("### Capabilities")
        lines.append("")
        for cap in ref.get("capabilities", []):
            lines.append(f"- `{cap}`")
        lines.append("")
        if ref.get("hitl_actions"):
            lines.append("### HITL-Required Actions")
            lines.append("")
            for action in ref["hitl_actions"]:
                lines.append(f"- `{action}`")
            lines.append("")
        if ref.get("estop_action"):
            lines.append(f"**E-stop action:** `{ref['estop_action']}` (bypasses HITL)")
            lines.append("")
        lines.append("### Schema")
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(ref.get("schema", {}), indent=2, default=str))
        lines.append("```")
        lines.append("")

    return "\n".join(lines)
