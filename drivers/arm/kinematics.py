"""Forward kinematics and Cartesian safety envelope for the SO-101 arm.

Computes the end-effector position from joint angles using a simplified
DH (Denavit-Hartenberg) model of the SO-101. This adds a Cartesian workspace
envelope check on top of the per-joint angle limits (Layer 0): even if every
joint is within its angle limit, the end-effector might be in a position we
don't want the arm to reach (e.g. below the table, outside a guarded volume).

The kinematic model is a simplification — the SO-101's actual link lengths
and DH parameters need to be measured from the physical arm before this is
used for real safety enforcement. The model here is sufficient for testing
the safety envelope logic and for simulation.

Link lengths (approximate, from SO-101 spec):
    L1 (base to shoulder):  0.045 m
    L2 (shoulder to elbow): 0.100 m
    L3 (elbow to wrist):    0.100 m
    L4 (wrist to gripper):  0.060 m

Joint mapping (SO-101 6-DOF):
    shoulder_pan  — rotation about vertical (Z) axis
    shoulder_lift — rotation about horizontal axis at shoulder
    elbow_flex    — rotation about horizontal axis at elbow
    wrist_flex    — rotation about horizontal axis at wrist
    wrist_roll    — rotation about gripper axis (doesn't affect position)
    gripper       — 0-100% opening (doesn't affect position)

So the end-effector position depends on 4 joints (shoulder_pan, shoulder_lift,
elbow_flex, wrist_flex). wrist_roll and gripper affect orientation and grip
but not the Cartesian position of the gripper tip.

This module is stdlib-only (math). It does NOT depend on numpy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

# =========================================================================
# LAYER 0 — KINEMATIC CONSTANTS (meters, radians)
#
# These define the physical model of the SO-101 arm. Like the joint angle
# limits, they are module-level constants with no setter. A different arm
# requires different constants — replace after measuring the physical arm.
# =========================================================================

#: Link lengths (meters). Approximate SO-101 values.
LINK_LENGTHS: dict[str, float] = {
    "L1": 0.045,  # base to shoulder
    "L2": 0.100,  # shoulder to elbow
    "L3": 0.100,  # elbow to wrist
    "L4": 0.060,  # wrist to gripper tip
}

#: Default Cartesian safety envelope (meters), relative to the base.
#: The arm's end-effector must stay within this box.
#: X: left/right, Y: forward/back, Z: up/down (base at origin, Z up)
WORKSPACE_ENVELOPE: dict[str, tuple[float, float]] = {
    "x": (-0.30, 0.30),
    "y": (-0.30, 0.30),
    "z": (-0.05, 0.35),  # z min slightly below base (table level), max above
}

#: Maximum reach (meters) — the arm cannot physically reach further than this.
#: Measured from the base origin (not the shoulder), so includes L1.
MAX_REACH: float = math.sqrt(
    (LINK_LENGTHS["L2"] + LINK_LENGTHS["L3"] + LINK_LENGTHS["L4"]) ** 2
    + LINK_LENGTHS["L1"] ** 2
)  # sqrt(0.260^2 + 0.045^2) ≈ 0.264 m


@dataclass(frozen=True)
class Position3D:
    """A 3D position in meters, relative to the arm base."""
    x: float
    y: float
    z: float

    def distance_from(self, other: "Position3D") -> float:
        """Euclidean distance from another position."""
        return math.sqrt(
            (self.x - other.x) ** 2
            + (self.y - other.y) ** 2
            + (self.z - other.z) ** 2
        )

    def as_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "z": self.z}


@dataclass(frozen=True)
class JointAngles:
    """Joint angles in degrees, matching the SO-101 joint names."""
    shoulder_pan: float
    shoulder_lift: float
    elbow_flex: float
    wrist_flex: float
    wrist_roll: float = 0.0
    gripper: float = 0.0

    @classmethod
    def from_dict(cls, d: dict[str, float]) -> "JointAngles":
        """Build from a pose dict (missing joints default to 0)."""
        return cls(
            shoulder_pan=d.get("shoulder_pan", 0.0),
            shoulder_lift=d.get("shoulder_lift", 0.0),
            elbow_flex=d.get("elbow_flex", 0.0),
            wrist_flex=d.get("wrist_flex", 0.0),
            wrist_roll=d.get("wrist_roll", 0.0),
            gripper=d.get("gripper", 0.0),
        )


def forward_kinematics(joints: JointAngles) -> Position3D:
    """Compute the end-effector (gripper tip) position from joint angles.

    Uses a planar arm model with base rotation:
    1. shoulder_pan rotates the entire arm about the Z axis
    2. shoulder_lift, elbow_flex, wrist_flex are all rotations in the
       vertical plane (after the base rotation)

    Args:
        joints: Joint angles in degrees

    Returns:
        Position3D in meters relative to the arm base
    """
    # Convert to radians
    pan = math.radians(joints.shoulder_pan)
    lift = math.radians(joints.shoulder_lift)
    elbow = math.radians(joints.elbow_flex)
    wrist = math.radians(joints.wrist_flex)

    L1 = LINK_LENGTHS["L1"]
    L2 = LINK_LENGTHS["L2"]
    L3 = LINK_LENGTHS["L3"]
    L4 = LINK_LENGTHS["L4"]

    # Vertical plane (before base rotation):
    # Start at shoulder height (L1 above base)
    # Each joint angle is measured from the previous link's direction
    # Positive lift = arm up, positive elbow/wrist = flex downward
    # (This is a simplification — real DH convention would be more precise)

    # Angle of each link from horizontal
    angle1 = lift              # shoulder link angle from horizontal
    angle2 = angle1 + elbow    # elbow link angle
    angle3 = angle2 + wrist    # wrist link angle

    # Position in the vertical plane (r = horizontal, z = vertical)
    r = L2 * math.cos(angle1) + L3 * math.cos(angle2) + L4 * math.cos(angle3)
    z = L1 + L2 * math.sin(angle1) + L3 * math.sin(angle2) + L4 * math.sin(angle3)

    # Apply base rotation (shoulder_pan about Z axis)
    x = r * math.cos(pan)
    y = r * math.sin(pan)

    return Position3D(x=x, y=y, z=z)


def _finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _envelope_errors(envelope: dict[str, tuple[float, float]]) -> list[str]:
    errors = []
    for axis in ("x", "y", "z"):
        bounds = envelope.get(axis)
        if (not isinstance(bounds, (list, tuple)) or len(bounds) != 2
                or not all(_finite_number(v) for v in bounds) or bounds[0] > bounds[1]):
            errors.append(f"Invalid or missing bounds for {axis}")
    return errors


def _workspace_violations(
    position: Position3D, envelope: dict[str, tuple[float, float]]
) -> list[str]:
    errors = _envelope_errors(envelope)
    if errors:
        return errors
    for axis in ("x", "y", "z"):
        lo, hi = envelope[axis]
        val = getattr(position, axis)
        if not _finite_number(val):
            errors.append(f"{axis} must be a finite number")
        elif val < lo:
            errors.append(f"{axis}={val:.3f} below minimum {lo:.3f}")
        elif val > hi:
            errors.append(f"{axis}={val:.3f} above maximum {hi:.3f}")
    return errors


def check_workspace_envelope(
    position: Position3D,
    envelope: dict[str, tuple[float, float]] | None = None,
) -> tuple[bool, str]:
    """Check if a position is within the Cartesian safety envelope.

    Args:
        position: The end-effector position to check
        envelope: Optional custom envelope. Defaults to WORKSPACE_ENVELOPE.

    Returns:
        (within_envelope, reason) — reason is "" if within, else a description
        of which axis is out of bounds.
    """
    env = WORKSPACE_ENVELOPE if envelope is None else envelope
    errors = _workspace_violations(position, env)
    return (False, errors[0]) if errors else (True, "")


def check_reach(position: Position3D, max_reach: float = MAX_REACH) -> tuple[bool, str]:
    """Check if a position is within the arm's maximum physical reach.

    Args:
        position: The end-effector position to check
        max_reach: Maximum reach in meters. Defaults to MAX_REACH.

    Returns:
        (within_reach, reason) — reason is "" if within, else a description.
    """
    if not _finite_number(max_reach) or max_reach <= 0:
        return False, "Maximum reach must be finite and positive"
    coordinates = (position.x, position.y, position.z)
    if not all(_finite_number(v) for v in coordinates):
        return False, "Position must contain only finite coordinates"
    dist = math.hypot(*coordinates)
    if dist > max_reach:
        return False, f"distance {dist:.3f}m exceeds max reach {max_reach:.3f}m"
    return True, ""


def validate_pose_cartesian(
    joints: JointAngles,
    envelope: dict[str, tuple[float, float]] | None = None,
) -> tuple[bool, str, Position3D]:
    """Validate that a pose keeps the end-effector in the safe workspace.

    This is a Layer 1 enhancement: in addition to per-joint angle limits,
    the driver can reject poses that would put the end-effector outside
    the Cartesian safety envelope or beyond physical reach.

    Args:
        joints: Target joint angles
        envelope: Optional custom envelope. Defaults to WORKSPACE_ENVELOPE.

    Returns:
        (is_safe, reason, position) — position is always computed;
        is_safe is True if within envelope AND within reach.
    """
    position = forward_kinematics(joints)
    ok_env, reason_env = check_workspace_envelope(position, envelope)
    if not ok_env:
        return False, reason_env, position
    ok_reach, reason_reach = check_reach(position)
    if not ok_reach:
        return False, reason_reach, position
    return True, "", position


def compute_workspace_sweep(
    n_samples: int = 20,
    envelope: dict[str, tuple[float, float]] | None = None,
) -> list[Position3D]:
    """Sample the workspace by sweeping joint angles and collecting reachable
    positions that are within the envelope.

    Useful for visualization and for verifying that the envelope is not
    overly restrictive (i.e. the arm can actually reach useful positions
    within it).

    Args:
        n_samples: Number of samples per joint (4 position-affecting joints)
        envelope: Optional custom envelope

    Returns:
        List of Position3D points within the envelope
    """
    from drivers.arm import JOINT_LIMITS

    points: list[Position3D] = []
    # Sample the 4 position-affecting joints
    pan_range = JOINT_LIMITS["shoulder_pan"]
    lift_range = JOINT_LIMITS["shoulder_lift"]
    elbow_range = JOINT_LIMITS["elbow_flex"]
    wrist_range = JOINT_LIMITS["wrist_flex"]

    # Use fewer samples for the inner loops to keep total manageable
    n_pan = min(n_samples, 10)
    n_lift = n_samples
    n_elbow = min(n_samples, 10)
    n_wrist = min(n_samples, 8)

    for i in range(n_pan):
        pan = pan_range["min"] + (pan_range["max"] - pan_range["min"]) * i / max(n_pan - 1, 1)
        for j in range(n_lift):
            lift = lift_range["min"] + (lift_range["max"] - lift_range["min"]) * j / max(n_lift - 1, 1)
            for k in range(n_elbow):
                elbow = elbow_range["min"] + (elbow_range["max"] - elbow_range["min"]) * k / max(n_elbow - 1, 1)
                for l in range(n_wrist):
                    wrist = wrist_range["min"] + (wrist_range["max"] - wrist_range["min"]) * l / max(n_wrist - 1, 1)
                    joints = JointAngles(
                        shoulder_pan=pan,
                        shoulder_lift=lift,
                        elbow_flex=elbow,
                        wrist_flex=wrist,
                    )
                    pos = forward_kinematics(joints)
                    ok, _ = check_workspace_envelope(pos, envelope)
                    if ok:
                        points.append(pos)
    return points


__all__ = [
    "JointAngles",
    "LINK_LENGTHS",
    "MAX_REACH",
    "Position3D",
    "WORKSPACE_ENVELOPE",
    "check_reach",
    "check_workspace_envelope",
    "compute_workspace_sweep",
    "forward_kinematics",
    "validate_pose_cartesian",
]
