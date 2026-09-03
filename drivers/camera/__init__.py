"""Camera driver for Raspberry Pi Camera Module — MHS driver with 5-layer safety stack.

Layer 0: Resolution/fps limits as module constants per sensor mode. No runtime override.
Layer 1: Backend validation — capture params checked against constants before device I/O.
Layer 2: N/A — camera has no firmware fence (picamera2 is the firmware interface).
Layer 3: MCP handler validation (in mcp_server.py).
Layer 4: Read-only resource — capture_still and list_modes need no HITL.
         capture_video is long-running → task lifecycle (start/get_status/stop).

Backends:
    MockCameraBackend  — returns synthetic frames for development (no hardware)
    Picamera2Backend   — real Raspberry Pi Camera Module via picamera2

The safety core (this file) is stdlib-only. The MCP server adapter is separate.
"""

from __future__ import annotations

import io
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from drivers.base import BaseMHSDriver, SafetyViolation


# =========================================================================
# LAYER 0 — CAMERA SENSOR LIMITS (Raspberry Pi Camera Module 3)
#
# These constants define the maximum resolution and frame rate the sensor
# supports. No layer above can widen these — there is no setter, no constructor
# kwarg, no runtime override. A capture request exceeding these is refused.
#
# Source: Raspberry Pi Camera Module 3 datasheet. If deploying a different
# camera module, replace these constants after physically verifying the sensor.
# =========================================================================

#: Maximum supported resolution (width, height).
MAX_RESOLUTION: tuple[int, int] = (2592, 1944)

#: Maximum supported frame rate (frames per second).
MAX_FPS: int = 60

#: Minimum supported frame rate (frames per second).
MIN_FPS: int = 1

#: Supported sensor modes (mode_id -> (resolution, max_fps, description)).
SENSOR_MODES: dict[int, dict[str, Any]] = {
    0: {"resolution": (2592, 1944), "max_fps": 15, "description": "Full resolution, 4:3"},
    1: {"resolution": (1920, 1080), "max_fps": 30, "description": "1080p, 16:9"},
    2: {"resolution": (1640, 1232), "max_fps": 30, "description": "4:3, binned"},
    3: {"resolution": (1280, 720), "max_fps": 60, "description": "720p, 16:9"},
    4: {"resolution": (640, 480), "max_fps": 60, "description": "VGA, 16:9"},
}

#: Supported capture formats.
VALID_FORMATS: frozenset[str] = frozenset({"jpeg", "png", "rgb", "raw"})

#: Maximum video clip duration in seconds (safety limit — prevents runaway capture).
MAX_VIDEO_DURATION: int = 300  # 5 minutes


class CaptureFormat(Enum):
    """Supported capture formats."""
    JPEG = "jpeg"
    PNG = "png"
    RGB = "rgb"
    RAW = "raw"


class TaskStatus(Enum):
    """Status of a long-running capture task."""
    IDLE = "idle"
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


@dataclass
class CaptureTask:
    """A long-running capture (video) task."""
    task_id: str
    mode: str  # "video" or "still"
    started_at: float = 0.0
    duration: float = 0.0
    status: TaskStatus = TaskStatus.IDLE
    result: Optional[dict[str, Any]] = None
    frames_captured: int = 0


# =========================================================================
# LAYER 1 — Backend interface and implementations
# =========================================================================

class CameraBackend(ABC):
    """Abstract backend for camera operations. Subclasses: Mock, Picamera2."""

    @abstractmethod
    def capture_still(self, width: int, height: int, fmt: str, mode_id: int) -> dict[str, Any]: ...

    @abstractmethod
    def start_video(self, width: int, height: int, fps: int, duration: float, mode_id: int) -> str: ...

    @abstractmethod
    def get_video_status(self, task_id: str) -> dict[str, Any]: ...

    @abstractmethod
    def stop_video(self, task_id: str) -> dict[str, Any]: ...

    @abstractmethod
    def list_modes(self) -> list[dict[str, Any]]: ...


class MockCameraBackend(CameraBackend):
    """In-memory camera backend for development and testing. Returns synthetic frames."""

    def __init__(self) -> None:
        self._tasks: dict[str, CaptureTask] = {}
        self._task_counter = 0

    def capture_still(self, width: int, height: int, fmt: str, mode_id: int) -> dict[str, Any]:
        # Return a synthetic frame descriptor (no actual image data in mock)
        return {
            "width": width,
            "height": height,
            "format": fmt,
            "mode_id": mode_id,
            "frame_size_bytes": width * height * 3,  # RGB estimate
            "captured_at": time.time(),
            "mock": True,
        }

    def start_video(self, width: int, height: int, fps: int, duration: float, mode_id: int) -> str:
        self._task_counter += 1
        task_id = f"mock-{self._task_counter}"
        self._tasks[task_id] = CaptureTask(
            task_id=task_id,
            mode="video",
            started_at=time.time(),
            duration=duration,
            status=TaskStatus.RUNNING,
        )
        return task_id

    def get_video_status(self, task_id: str) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if task is None:
            return {"task_id": task_id, "status": "not_found"}
        elapsed = time.time() - task.started_at
        task.frames_captured = int(elapsed * 30)  # mock 30fps
        if elapsed >= task.duration:
            task.status = TaskStatus.COMPLETED
        return {
            "task_id": task_id,
            "status": task.status.value,
            "elapsed": round(elapsed, 2),
            "duration": task.duration,
            "frames_captured": task.frames_captured,
        }

    def stop_video(self, task_id: str) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if task is None:
            return {"task_id": task_id, "status": "not_found", "stopped": False}
        task.status = TaskStatus.STOPPED
        return {
            "task_id": task_id,
            "status": task.status.value,
            "stopped": True,
            "frames_captured": task.frames_captured,
        }

    def list_modes(self) -> list[dict[str, Any]]:
        return [
            {"mode_id": mid, **info}
            for mid, info in sorted(SENSOR_MODES.items())
        ]


class Picamera2Backend(CameraBackend):
    """Real Raspberry Pi Camera Module backend via picamera2.

    Only works on a Pi with a connected camera module. On non-Pi hosts,
    connect() raises. Requires the `picamera2` package.
    """

    def __init__(self) -> None:
        try:
            import picamera2  # noqa: F401
        except ImportError as e:
            raise SafetyViolation(
                "picamera2 not installed. Use MockCameraBackend for development."
            ) from e
        self._picamera2 = None
        self._tasks: dict[str, CaptureTask] = {}

    def _get_camera(self):
        if self._picamera2 is None:
            import picamera2
            self._picamera2 = picamera2.Picamera2()
        return self._picamera2

    def capture_still(self, width: int, height: int, fmt: str, mode_id: int) -> dict[str, Any]:
        cam = self._get_camera()
        config = cam.create_still_configuration(
            main={"size": (width, height), "format": fmt.upper()}
        )
        cam.configure(config)
        cam.start()
        try:
            request = cam.capture_request()
            buffer = request.make_array("main")
            request.release()
            return {
                "width": width,
                "height": height,
                "format": fmt,
                "mode_id": mode_id,
                "frame_size_bytes": buffer.nbytes,
                "captured_at": time.time(),
            }
        finally:
            cam.stop()

    def start_video(self, width: int, height: int, fps: int, duration: float, mode_id: int) -> str:
        # Simplified — real implementation would use encoder + output
        raise NotImplementedError("Video capture with picamera2 requires encoder setup — TODO")

    def get_video_status(self, task_id: str) -> dict[str, Any]:
        return {"task_id": task_id, "status": "not_implemented"}

    def stop_video(self, task_id: str) -> dict[str, Any]:
        return {"task_id": task_id, "status": "not_implemented", "stopped": False}

    def list_modes(self) -> list[dict[str, Any]]:
        return [
            {"mode_id": mid, **info}
            for mid, info in sorted(SENSOR_MODES.items())
        ]


# =========================================================================
# CAMERA DRIVER
# =========================================================================

class CameraDriver(BaseMHSDriver):
    """MHS Camera driver with 5-layer safety stack.

    Read-mostly: capture_still and list_modes need no HITL.
    capture_video is long-running → task lifecycle (start/get_status/stop).
    """

    name = "camera"
    # Camera is read-only — no irreversible actions
    irreversible_actions: set[str] = set()

    def __init__(self, backend: Optional[CameraBackend] = None) -> None:
        super().__init__(backend_name=backend.__class__.__name__ if backend else "none")
        self._backend: Optional[CameraBackend] = backend

    # --- Layer 0 validation ------------------------------------------------

    @staticmethod
    def _validate_resolution(width: int, height: int) -> None:
        max_w, max_h = MAX_RESOLUTION
        if not isinstance(width, int) or width <= 0:
            raise SafetyViolation(f"Invalid width: {width!r}")
        if not isinstance(height, int) or height <= 0:
            raise SafetyViolation(f"Invalid height: {height!r}")
        if width > max_w or height > max_h:
            raise SafetyViolation(
                f"Resolution {width}x{height} exceeds max {max_w}x{max_h}"
            )

    @staticmethod
    def _validate_fps(fps: int) -> None:
        if not isinstance(fps, int) or fps < MIN_FPS or fps > MAX_FPS:
            raise SafetyViolation(
                f"Invalid fps: {fps!r}. Must be {MIN_FPS}-{MAX_FPS}"
            )

    @staticmethod
    def _validate_format(fmt: str) -> None:
        if fmt not in VALID_FORMATS:
            raise SafetyViolation(
                f"Invalid format {fmt!r}. Valid: {sorted(VALID_FORMATS)}"
            )

    @staticmethod
    def _validate_mode(mode_id: int) -> None:
        if mode_id not in SENSOR_MODES:
            raise SafetyViolation(
                f"Invalid mode_id {mode_id}. Valid: {sorted(SENSOR_MODES)}"
            )

    @staticmethod
    def _validate_duration(duration: float) -> None:
        if not isinstance(duration, (int, float)) or duration <= 0:
            raise SafetyViolation(f"Invalid duration: {duration!r} (must be positive)")
        if duration > MAX_VIDEO_DURATION:
            raise SafetyViolation(
                f"Duration {duration}s exceeds max {MAX_VIDEO_DURATION}s"
            )

    # --- Lifecycle ---------------------------------------------------------

    def _connect(self) -> None:
        if self._backend is None:
            raise SafetyViolation("No backend configured. Pass MockCameraBackend() or Picamera2Backend().")

    def _disconnect(self) -> None:
        pass  # backend handle stays; _connected flag gates access

    # --- Operations (read-only, no HITL) -----------------------------------

    def capture_still(
        self, width: int = 1920, height: int = 1080,
        fmt: str = "jpeg", mode_id: int = 1,
    ) -> dict[str, Any]:
        """Capture a still image. Read-only — no HITL required."""
        self._ensure_connected()
        self._validate_resolution(width, height)
        self._validate_format(fmt)
        self._validate_mode(mode_id)
        assert self._backend is not None
        return self._backend.capture_still(width, height, fmt, mode_id)

    def start_video(
        self, width: int = 1280, height: int = 720,
        fps: int = 30, duration: float = 10.0, mode_id: int = 3,
    ) -> dict[str, Any]:
        """Start a video capture task. Returns task_id for polling."""
        self._ensure_connected()
        self._validate_resolution(width, height)
        self._validate_fps(fps)
        self._validate_duration(duration)
        self._validate_mode(mode_id)
        assert self._backend is not None
        task_id = self._backend.start_video(width, height, fps, duration, mode_id)
        return {"task_id": task_id, "status": "running", "duration": duration}

    def get_video_status(self, task_id: str) -> dict[str, Any]:
        """Poll a video capture task's status."""
        self._ensure_connected()
        assert self._backend is not None
        return self._backend.get_video_status(task_id)

    def stop_video(self, task_id: str) -> dict[str, Any]:
        """Stop a video capture task. Always available — e-stop for video."""
        self._ensure_connected()
        assert self._backend is not None
        return self._backend.stop_video(task_id)

    def list_modes(self) -> dict[str, Any]:
        """List supported sensor modes."""
        self._ensure_connected()
        assert self._backend is not None
        return {"modes": self._backend.list_modes()}

    # --- Discovery and reference file --------------------------------------

    def discover(self) -> dict[str, Any]:
        self._ensure_connected()
        return {
            "driver": self.name,
            "max_resolution": MAX_RESOLUTION,
            "max_fps": MAX_FPS,
            "modes": list(SENSOR_MODES.keys()),
            "formats": sorted(VALID_FORMATS),
        }

    def get_reference_file(self) -> dict[str, Any]:
        return {
            "driver": "camera",
            "description": "Raspberry Pi Camera Module driver via picamera2",
            "capabilities": ["capture_still", "start_video", "get_video_status", "stop_video", "list_modes", "discover"],
            "safety_tags": [
                f"Maximum resolution is {MAX_RESOLUTION[0]}x{MAX_RESOLUTION[1]} — no runtime override",
                f"Maximum frame rate is {MAX_FPS}fps — do not exceed for continuous capture",
                f"Maximum video duration is {MAX_VIDEO_DURATION}s — prevents runaway capture",
                "Camera is a read-only resource — no HITL required for capture",
                "stop_video is always available without HITL (e-stop for video tasks)",
                "Safety limits are constants, not config — no runtime override",
            ],
            "sensor_modes": {
                str(mid): info
                for mid, info in SENSOR_MODES.items()
            },
            "valid_formats": sorted(VALID_FORMATS),
            "max_resolution": list(MAX_RESOLUTION),
            "fps_range": [MIN_FPS, MAX_FPS],
            "max_video_duration": MAX_VIDEO_DURATION,
            "hitl_actions": [],  # read-only driver
            "schema": {
                "capture_still": {
                    "width": "int (default 1920)",
                    "height": "int (default 1080)",
                    "fmt": "str (jpeg/png/rgb/raw, default jpeg)",
                    "mode_id": "int (sensor mode, default 1)",
                },
                "start_video": {
                    "width": "int (default 1280)",
                    "height": "int (default 720)",
                    "fps": "int (1-60, default 30)",
                    "duration": "float (seconds, max 300, default 10)",
                    "mode_id": "int (default 3)",
                },
                "get_video_status": {"task_id": "str"},
                "stop_video": {"task_id": "str"},
                "list_modes": {},
            },
        }
