"""MHS CLI — command-line interface for operating MHS drivers.

MHS spec: "there are three such mechanisms: MCP, the command line interface,
and code files (APIs)."

This is the CLI control mechanism. It wraps each driver's methods so an
operator can control devices from the command line without MCP.

Usage:
    python -m drivers.mhs_cli discover --driver gpio
    python -m drivers.mhs_cli read --driver gpio --param pin:4
    python -m drivers.mhs_cli write --driver gpio --param pin:4 --value 1 --approved
    python -m drivers.mhs_cli read --driver arm --param pose
    python -m drivers.mhs_cli write --driver arm --param pose --value '{"shoulder_pan": 0}' --approved
    python -m drivers.mhs_cli stop --driver arm
    python -m drivers.mhs_cli status --driver all
    python -m drivers.mhs_cli reference --driver all
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from drivers.mhs_primitives import read as mhs_read, write as mhs_write


def _make_driver(name: str, backend: str = "mock"):
    """Create a driver instance by name."""
    if name == "gpio":
        from drivers.gpio import GPIODriver, MockGPIOBackend
        backend_cls = MockGPIOBackend if backend == "mock" else MockGPIOBackend
        return GPIODriver(backend=backend_cls())
    elif name == "camera":
        from drivers.camera import CameraDriver, MockCameraBackend
        backend_cls = MockCameraBackend if backend == "mock" else MockCameraBackend
        return CameraDriver(backend=backend_cls())
    elif name == "arm":
        from drivers.arm import ArmDriver, MockArmBackend
        backend_cls = MockArmBackend if backend == "mock" else MockArmBackend
        return ArmDriver(backend=backend_cls())
    raise ValueError(f"Unknown driver: {name}")


def _all_drivers(backend: str = "mock"):
    """Create all known drivers."""
    return [_make_driver(name, backend) for name in ("gpio", "camera", "arm")]


def cmd_discover(args):
    if args.driver == "all":
        for d in _all_drivers(args.backend):
            d.connect()
            print(json.dumps(d.discover(), indent=2, default=str))
            d.disconnect()
    else:
        d = _make_driver(args.driver, args.backend)
        d.connect()
        print(json.dumps(d.discover(), indent=2, default=str))
        d.disconnect()


def cmd_read(args):
    d = _make_driver(args.driver, args.backend)
    d.connect()
    try:
        result = mhs_read(d, args.param)
        print(json.dumps(result, indent=2, default=str))
    finally:
        d.disconnect()


def cmd_write(args):
    d = _make_driver(args.driver, args.backend)
    d.connect()
    try:
        # Parse value: try JSON first, then int, then float, then string
        value = _parse_value(args.value)
        result = mhs_write(d, args.param, value, approved=args.approved)
        print(json.dumps(result, indent=2, default=str))
    finally:
        d.disconnect()


def cmd_stop(args):
    d = _make_driver(args.driver, args.backend)
    d.connect()
    try:
        if args.driver == "arm":
            result = d.stop()
        elif args.driver == "camera":
            # Camera stop_video needs a task_id; for CLI, just report status
            result = {"stopped": True, "note": "camera has no global stop; use stop_video with task_id"}
        else:
            result = {"stopped": True, "note": f"{args.driver} has no stop action"}
        print(json.dumps(result, indent=2, default=str))
    finally:
        d.disconnect()


def cmd_status(args):
    if args.driver == "all":
        for d in _all_drivers(args.backend):
            d.connect()
            print(json.dumps(d.get_status().as_dict(), indent=2, default=str))
            d.disconnect()
    else:
        d = _make_driver(args.driver, args.backend)
        d.connect()
        print(json.dumps(d.get_status().as_dict(), indent=2, default=str))
        d.disconnect()


def cmd_reference(args):
    if args.driver == "all":
        from drivers.reference_files import compile_reference_manifest, manifest_to_markdown
        drivers = _all_drivers(args.backend)
        for d in drivers:
            d.connect()
        manifest = compile_reference_manifest(drivers)
        if args.format == "json":
            print(json.dumps(manifest, indent=2, default=str))
        else:
            print(manifest_to_markdown(manifest))
        for d in drivers:
            d.disconnect()
    else:
        d = _make_driver(args.driver, args.backend)
        d.connect()
        ref = d.get_reference_file()
        print(json.dumps(ref, indent=2, default=str))
        d.disconnect()


def cmd_verify(args):
    """Verify audit log integrity."""
    from drivers.safety.audit import verify_audit_integrity
    result = verify_audit_integrity()
    print(json.dumps(result, indent=2, default=str))
    if not result["ok"]:
        sys.exit(1)


def _parse_value(raw: str) -> Any:
    """Parse a CLI value string: JSON, int, float, or string."""
    # Try JSON first (handles dicts, lists, bools, null)
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        pass
    # Try int
    try:
        return int(raw)
    except ValueError:
        pass
    # Try float
    try:
        return float(raw)
    except ValueError:
        pass
    # Return as string
    return raw


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mhs-cli",
        description="MHS CLI — command-line interface for operating MHS drivers",
    )
    parser.add_argument("--backend", default="mock", choices=["mock"],
                        help="Backend type (default: mock — real backends not yet CLI-testable)")
    sub = parser.add_subparsers(dest="command", required=True)

    # discover
    p = sub.add_parser("discover", help="Discover device capabilities")
    p.add_argument("--driver", required=True, choices=["gpio", "camera", "arm", "all"])
    p.set_defaults(func=cmd_discover)

    # read
    p = sub.add_parser("read", help="Read a parameter from a driver")
    p.add_argument("--driver", required=True, choices=["gpio", "camera", "arm"])
    p.add_argument("--param", required=True, help="Parameter name (e.g. pin:4, pose, discover)")
    p.set_defaults(func=cmd_read)

    # write
    p = sub.add_parser("write", help="Write a parameter to a driver")
    p.add_argument("--driver", required=True, choices=["gpio", "camera", "arm"])
    p.add_argument("--param", required=True, help="Parameter name (e.g. pin:4, pose, gripper:open)")
    p.add_argument("--value", required=True, help="Value to write (JSON, int, float, or string)")
    p.add_argument("--approved", action="store_true", help="HITL approval flag")
    p.set_defaults(func=cmd_write)

    # stop
    p = sub.add_parser("stop", help="E-stop a driver (bypasses HITL)")
    p.add_argument("--driver", required=True, choices=["gpio", "camera", "arm"])
    p.set_defaults(func=cmd_stop)

    # status
    p = sub.add_parser("status", help="Get driver health status")
    p.add_argument("--driver", required=True, choices=["gpio", "camera", "arm", "all"])
    p.set_defaults(func=cmd_status)

    # reference
    p = sub.add_parser("reference", help="Generate MHS reference file(s)")
    p.add_argument("--driver", required=True, choices=["gpio", "camera", "arm", "all"])
    p.add_argument("--format", default="json", choices=["json", "markdown"])
    p.set_defaults(func=cmd_reference)

    # verify (audit log)
    p = sub.add_parser("verify", help="Verify audit log integrity")
    p.set_defaults(func=cmd_verify)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
