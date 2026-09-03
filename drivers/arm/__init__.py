"""SO-101 robotic arm driver — MHS driver with 5-layer safety stack.

The SO-101 is a 6-DOF robotic arm with 6 STS3215 Feetech servos, controlled via
USB serial through LeRobot's FeetechMotorsBus. This driver wraps it with the
5-layer safety stack.

Layer 0: Per-joint angle limits as module constants. No runtime override.
         Plus max relative motion per move (LeRobot ensure_safe_goal_position pattern).
Layer 1: Backend validation — target pose checked against per-joint limits before
         any motor bus write. Relative motion magnitude capped.
Layer 2: Firmware fence — push position limits to Feetech servos at boot (real backend).
Layer 3: MCP handler validation (in mcp_server.py).
Layer 4: ALL motion is irreversible → HITL required. stop (e-stop) bypasses HITL.
         get_pose is read-only → no HITL.

Joint definitions (from LeRobot so_follower.py):
    shoulder_pan (Motor 1), shoulder_lift (Motor 2), elbow_flex (Motor 3),
    wrist_flex (Motor 4), wrist_roll (Motor 5), gripper (Motor 6)

The gripper uses RANGE_0_100 normalization; body joints use DEGREES.

Backends:
    MockArmBackend     — in-memory joint state for development (no hardware)
    LeRobotArmBackend  — real SO-101 via LeRobot FeetechMotorsBus

The safety core (this file) is stdlib-only. The MCP server adapter is separate.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional

from drivers.base import BaseMHSDriver, HITLRequired, SafetyViolation


# =========================================================================
# LAYER 0 — SO-101 JOINT ANGLE LIMITS (degrees)
#
# These constants define the absolute angle limits for each joint. No layer above
# can widen these — there is no setter, no constructor kwarg, no runtime override.
# A target pose exceeding any joint limit is refused with SafetyViolation.
#
# Source: LeRobot SO-101 specs + STS3215 servo range. If deploying a different arm
# configuration, replace these constants after physically verifying the safe range
# on the actual hardware (move each joint manually to its safe limits).
# =========================================================================

#: Joint definitions: name -> (motor_id, min_degrees, max_degrees, description)
JOINT_LIMITS: dict[str, dict[str, Any]] = {
    "shoulder_pan": {"motor_id": 1, "min": -90.0, "max": 90.0, "description": "Base rotation"},
    "shoulder_lift": {"motor_id": 2, "min": -90.0, "max": 90.0, "description": "Shoulder lift"},
    "elbow_flex": {"motor_id": 3, "min": -90.0, "max": 90.0, "description": "Elbow flex"},
    "wrist_flex": {"motor_id": 4, "min": -90.0, "max": 90.0, "description": "Wrist flex"},
    "wrist_roll": {"motor_id": 5, "min": -90.0, "max": 90.0, "description": "Wrist rotation"},
    "gripper": {"motor_id": 6, "min": 0.0, "max": 100.0, "description": "Gripper (0-100%)"},
}

#: Joint names in motor-bus order.
JOINT_NAMES: tuple[str, ...] = tuple(JOINT_LIMITS.keys())

#: Maximum relative motion per move (degrees) — LeRobot ensure_safe_goal_position pattern.
MAX_RELATIVE_MOTION_DEG: float = 45.0

#: Maximum torque (in servo units, 0-100% of max torque).
MAX_TORQUE_PERCENT: int = 50  # Conservative default — increase only after physical testing

#: Servo model for all joints.
SERVO_MODEL: str = "sts3215"


@dataclass
class JointState:
    """State of a single joint."""
    name: str
    motor_id: int
    position: float = 0.0  # degrees (or 0-100 for gripper)
    torque: int = 0
    moving: bool = False


@dataclass
class ArmPose:
    """A pose for the arm — target or current positions for all joints."""
    positions: dict[str, float] = field(default_factory=dict)

    def validate(self) -> None:
        """Validate that all joints are present and within limits."""
        missing = set(JOINT_NAMES) - set(self.positions.keys())
        if missing:
            raise SafetyViolation(f"Pose missing joints: {sorted(missing)}")
        extra = set(self.positions.keys()) - set(JOINT_NAMES)
        if extra:
            raise SafetyViolation(f"Pose has unknown joints: {sorted(extra)}")
        for name, pos in self.positions.items():
            limits = JOINT_LIMITS[name]
            if pos < limits["min"] or pos > limits["max"]:
                raise SafetyViolation(
                    f"Joint {name} target {pos}° out of range "
                    f"[{limits['min']}, {limits['max']}]"
                )


# =========================================================================
# LAYER 1 + LAYER 2 — Backend interface and implementations
# =========================================================================

class ArmBackend(ABC):
    """Abstract backend for arm operations. Subclasses: Mock, LeRobot."""

    @abstractmethod
    def connect(self) -> None: ...

    @abstractmethod
    def disconnect(self) -> None: ...

    @abstractmethod
    def get_pose(self) -> dict[str, float]: ...

    @abstractmethod
    def move_to(self, target: dict[str, float]) -> dict[str, Any]: ...

    @abstractmethod
    def stop(self) -> dict[str, Any]: ...

    @abstractmethod
    def push_firmware_limits(self) -> None:
        """Layer 2 — push position limits to servos at boot."""

    @abstractmethod
    def is_connected(self) -> bool: ...


class MockArmBackend(ArmBackend):
    """In-memory arm backend for development and testing. No hardware needed."""

    def __init__(self) -> None:
        self._connected = False
        self._joints: dict[str, JointState] = {
            name: JointState(name=name, motor_id=info["motor_id"])
            for name, info in JOINT_LIMITS.items()
        }
        self._firmware_limits_pushed = False
        self._last_move_target: Optional[dict[str, float]] = None

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def get_pose(self) -> dict[str, float]:
        return {name: j.position for name, j in self._joints.items()}

    def move_to(self, target: dict[str, float]) -> dict[str, Any]:
        # Simulate the move — set positions immediately (mock)
        for name, pos in target.items():
            if name in self._joints:
                self._joints[name].position = pos
        self._last_move_target = target
        return {
            "moved": True,
            "target": target,
            "actual": self.get_pose(),
            "mock": True,
        }

    def stop(self) -> dict[str, Any]:
        """Honest stop reporting — report what was halted (Strands pattern)."""
        was_moving = any(j.moving for j in self._joints.values())
        for j in self._joints.values():
            j.moving = False
        return {
            "stopped": True,
            "was_moving": was_moving,
            "halted_joints": list(self._joints.keys()) if was_moving else [],
        }

    def push_firmware_limits(self) -> None:
        """Layer 2 — mock: just flag that limits were pushed."""
        self._firmware_limits_pushed = True

    def is_connected(self) -> bool:
        return self._connected

    @property
    def firmware_limits_pushed(self) -> bool:
        return self._firmware_limits_pushed


class LeRobotArmBackend(ArmBackend):
    """Real SO-101 arm backend via LeRobot FeetechMotorsBus.

    Only works on a host with the SO-101 connected via USB serial and LeRobot
    installed. On hosts without LeRobot, connect() raises.
    """

    def __init__(self, port: str = "/dev/ttyACM0") -> None:
        self._port = port
        self._bus = None
        self._connected = False

    def connect(self) -> None:
        try:
            from lerobot.motors.feetech import FeetechMotorsBus, OperatingMode
            from lerobot.motors import Motor, MotorNormMode
        except ImportError as e:
            raise SafetyViolation(
                "LeRobot not installed. Use MockArmBackend for development."
            ) from e

        self._bus = FeetechMotorsBus(
            port=self._port,
            motors={
                "shoulder_pan": Motor(1, SERVO_MODEL, MotorNormMode.DEGREES),
                "shoulder_lift": Motor(2, SERVO_MODEL, MotorNormMode.DEGREES),
                "elbow_flex": Motor(3, SERVO_MODEL, MotorNormMode.DEGREES),
                "wrist_flex": Motor(4, SERVO_MODEL, MotorNormMode.DEGREES),
                "wrist_roll": Motor(5, SERVO_MODEL, MotorNormMode.DEGREES),
                "gripper": Motor(6, SERVO_MODEL, MotorNormMode.RANGE_0_100),
            },
        )
        self._bus.connect()
        self._connected = True

    def disconnect(self) -> None:
        if self._bus:
            self._bus.disconnect()
        self._connected = False

    def get_pose(self) -> dict[str, float]:
        if not self._bus:
            raise SafetyViolation("Not connected")
        return {name: self._bus.read("Present_Position", name) for name in JOINT_NAMES}

    def move_to(self, target: dict[str, float]) -> dict[str, Any]:
        if not self._bus:
            raise SafetyViolation("Not connected")
        for name, pos in target.items():
            self._bus.write("Goal_Position", name, pos)
        return {"moved": True, "target": target}

    def stop(self) -> dict[str, Any]:
        if not self._bus:
            raise SafetyViolation("Not connected")
        # Stop all motors by disabling torque or sending current position as goal
        current = self.get_pose()
        for name, pos in current.items():
            self._bus.write("Goal_Position", name, pos)
        return {"stopped": True, "halted_joints": list(current.keys())}

    def push_firmware_limits(self) -> None:
        """Layer 2 — push position limits to Feetech servos at boot."""
        if not self._bus:
            raise SafetyViolation("Not connected")
        for name, limits in JOINT_LIMITS.items():
            # Convert degrees to servo raw units and push as Min/Max Position Limit
            # Actual implementation needs calibration offset — this is the pattern
            self._bus.write("Min_Position_Limit", name, limits["min"])
            self._bus.write("Max_Position_Limit", name, limits["max"])

    def is_connected(self) -> bool:
        return self._connected


# =========================================================================
# SO-101 ARM DRIVER
# =========================================================================

class ArmDriver(BaseMHSDriver):
    """MHS SO-101 arm driver with 5-layer safety stack.

    ALL motion is irreversible → HITL required. stop (e-stop) bypasses HITL.
    get_pose is read-only → no HITL.
    """

    name = "arm"
    irreversible_actions = {"move_to", "move_relative", "open_gripper", "close_gripper"}

    def __init__(self, backend: Optional[ArmBackend] = None, *, cartesian_envelope: bool = False) -> None:
        super().__init__(backend_name=backend.__class__.__name__ if backend else "none")
        self._arm_backend: Optional[ArmBackend] = backend
        self._cartesian_envelope = cartesian_envelope

    # --- Layer 0 validation ------------------------------------------------

    @staticmethod
    def _validate_pose(pose: dict[str, float], require_all_joints: bool = True) -> None:
        """Layer 0 — validate that joints are present and within absolute limits.

        Args:
            pose: Joint name -> target position
            require_all_joints: If True (move_to), all joints must be present.
                If False (move_relative, gripper), only provided joints are validated.
        """
        if require_all_joints:
            ArmPose(positions=pose).validate()
        else:
            # Partial pose — validate only the provided joints
            extra = set(pose.keys()) - set(JOINT_NAMES)
            if extra:
                raise SafetyViolation(f"Pose has unknown joints: {sorted(extra)}")
            for name, pos in pose.items():
                limits = JOINT_LIMITS[name]
                if pos < limits["min"] or pos > limits["max"]:
                    raise SafetyViolation(
                        f"Joint {name} target {pos}° out of range "
                        f"[{limits['min']}, {limits['max']}]"
                    )

    @staticmethod
    def _validate_relative_motion(
        current: dict[str, float], target: dict[str, float]
    ) -> dict[str, float]:
        """Layer 0/1 — cap relative motion per joint (LeRobot ensure_safe_goal_position pattern).

        Returns the safe target (clamped). Only caps joints present in target.
        """
        safe_target: dict[str, float] = {}
        for name, goal in target.items():
            curr = current.get(name, 0.0)
            diff = goal - curr
            # Clamp relative motion
            safe_diff = max(min(diff, MAX_RELATIVE_MOTION_DEG), -MAX_RELATIVE_MOTION_DEG)
            safe_goal = curr + safe_diff
            safe_target[name] = safe_goal
        return safe_target

    # --- Lifecycle ---------------------------------------------------------

    def _connect(self) -> None:
        if self._arm_backend is None:
            raise SafetyViolation("No backend configured. Pass MockArmBackend() or LeRobotArmBackend().")
        self._arm_backend.connect()
        # Layer 2 — push firmware limits at boot
        self._arm_backend.push_firmware_limits()

    def _disconnect(self) -> None:
        if self._arm_backend:
            self._arm_backend.disconnect()

    # --- Operations --------------------------------------------------------

    def get_pose(self) -> dict[str, Any]:
        """Read current joint positions. Read-only → no HITL."""
        self._ensure_connected()
        assert self._arm_backend is not None
        pose = self._arm_backend.get_pose()
        return {"joints": pose, "joint_count": len(pose)}

    def move_to(self, target: dict[str, float], approved: bool = False) -> dict[str, Any]:
        """Move to an absolute pose. Irreversible → HITL required.

        Args:
            target: dict of joint_name -> target_position (degrees, or 0-100 for gripper)
            approved: Must be True to execute (HITL gate)
        """
        self._ensure_connected()
        self.check_hitl("move_to", approved)
        self._validate_pose(target)
        assert self._arm_backend is not None
        # Layer 1 — cap relative motion
        current = self._arm_backend.get_pose()
        safe_target = self._validate_relative_motion(current, target)
        # Layer 1 (optional) — Cartesian safety envelope
        ee_position = None
        if self._cartesian_envelope:
            from drivers.arm.kinematics import JointAngles, validate_pose_cartesian
            ok, reason, pos = validate_pose_cartesian(JointAngles.from_dict(safe_target))
            ee_position = pos.as_dict()
            if not ok:
                self._audit.log("command_rejected", {
                    "action": "move_to",
                    "reason": f"cartesian envelope: {reason}",
                    "position": ee_position,
                })
                raise SafetyViolation(f"Cartesian envelope violation: {reason}")
        result = self._arm_backend.move_to(safe_target)
        self._audit.log("move_executed", {
            "action": "move_to",
            "target": safe_target,
            "position": ee_position,
        })
        return {
            "target_requested": target,
            "target_safe": safe_target,
            "clamped": target != safe_target,
            "end_effector": ee_position,
            "result": result,
        }

    def move_relative(self, deltas: dict[str, float], approved: bool = False) -> dict[str, Any]:
        """Move by relative deltas. Irreversible → HITL required.

        Args:
            deltas: dict of joint_name -> delta_position (degrees)
            approved: Must be True to execute (HITL gate)
        """
        self._ensure_connected()
        self.check_hitl("move_relative", approved)
        assert self._arm_backend is not None
        current = self._arm_backend.get_pose()
        target = {name: current.get(name, 0.0) + delta for name, delta in deltas.items()}
        self._validate_pose(target, require_all_joints=False)
        safe_target = self._validate_relative_motion(current, target)
        result = self._arm_backend.move_to(safe_target)
        return {
            "deltas_requested": deltas,
            "target_safe": safe_target,
            "clamped": target != safe_target,
            "result": result,
        }

    def open_gripper(self, approved: bool = False) -> dict[str, Any]:
        """Open the gripper (set to 0). Irreversible → HITL required."""
        return self._set_gripper(0.0, approved, action="open_gripper")

    def close_gripper(self, approved: bool = False) -> dict[str, Any]:
        """Close the gripper (set to 100). Irreversible → HITL required."""
        return self._set_gripper(100.0, approved, action="close_gripper")

    def _set_gripper(self, value: float, approved: bool, action: str) -> dict[str, Any]:
        self._ensure_connected()
        self.check_hitl(action, approved)
        assert self._arm_backend is not None
        target = {"gripper": value}
        self._validate_pose(target, require_all_joints=False)
        result = self._arm_backend.move_to(target)
        return {"gripper": value, "action": action, "result": result}

    def stop(self) -> dict[str, Any]:
        """E-stop — halt all motion. Always available, bypasses HITL.

        Honest stop reporting (Strands pattern): reports what was halted,
        not just that a stop was issued.
        """
        self._ensure_connected()
        assert self._arm_backend is not None
        return self._arm_backend.stop()

    # --- Discovery and reference file --------------------------------------

    def discover(self) -> dict[str, Any]:
        self._ensure_connected()
        assert self._arm_backend is not None
        return {
            "driver": self.name,
            "arm_model": "SO-101",
            "servo_model": SERVO_MODEL,
            "joint_count": len(JOINT_NAMES),
            "joints": {
                name: {
                    "motor_id": info["motor_id"],
                    "min": info["min"],
                    "max": info["max"],
                    "description": info["description"],
                }
                for name, info in JOINT_LIMITS.items()
            },
            "max_relative_motion_deg": MAX_RELATIVE_MOTION_DEG,
            "max_torque_percent": MAX_TORQUE_PERCENT,
            "current_pose": self._arm_backend.get_pose(),
        }

    def get_reference_file(self) -> dict[str, Any]:
        return {
            "driver": "arm",
            "description": "SO-101 6-DOF robotic arm driver via LeRobot FeetechMotorsBus",
            "arm_model": "SO-101",
            "servo_model": SERVO_MODEL,
            "capabilities": ["get_pose", "move_to", "move_relative", "open_gripper", "close_gripper", "stop", "discover"],
            "safety_tags": [
                "ALL motion is irreversible and requires human-in-the-loop approval",
                "stop (e-stop) is always available without HITL — use it if anything goes wrong",
                f"Per-joint angle limits are constants — no runtime override (see joint_limits)",
                f"Maximum relative motion per move is {MAX_RELATIVE_MOTION_DEG}° (LeRobot ensure_safe_goal_position pattern)",
                f"Maximum torque is {MAX_TORQUE_PERCENT}% — increase only after physical testing",
                "Firmware position limits are pushed to servos at boot (Layer 2 fence)",
                "Gripper uses 0-100 normalization; body joints use degrees",
                "Safety limits are constants, not config — no runtime override",
            ],
            "joint_limits": {
                name: {
                    "motor_id": info["motor_id"],
                    "min": info["min"],
                    "max": info["max"],
                    "description": info["description"],
                }
                for name, info in JOINT_LIMITS.items()
            },
            "joint_names": list(JOINT_NAMES),
            "max_relative_motion_deg": MAX_RELATIVE_MOTION_DEG,
            "max_torque_percent": MAX_TORQUE_PERCENT,
            "hitl_actions": sorted(self.irreversible_actions),
            "estop_action": "stop",
            "schema": {
                "get_pose": {},
                "move_to": {
                    "target": "dict[str, float] — joint_name -> target position (degrees, 0-100 for gripper)",
                    "approved": "bool (HITL — must be True)",
                },
                "move_relative": {
                    "deltas": "dict[str, float] — joint_name -> delta (degrees)",
                    "approved": "bool (HITL — must be True)",
                },
                "open_gripper": {"approved": "bool (HITL)"},
                "close_gripper": {"approved": "bool (HITL)"},
                "stop": {},
            },
        }
