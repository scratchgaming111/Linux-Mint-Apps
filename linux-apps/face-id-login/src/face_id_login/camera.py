"""V4L2 camera discovery and OpenCV capture wrapper supporting RGB and IR cameras."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class CameraDevice:
    """Represents a V4L2 video capture device."""

    path: str
    name: str
    is_ir: bool

    @property
    def label(self) -> str:
        kind = "IR" if self.is_ir else "RGB"
        return f"{self.path} — {self.name} ({kind})"


def list_cameras() -> list[CameraDevice]:
    """Discover V4L2 capture cameras (index 0 nodes) on the system."""
    sys_v4l = Path("/sys/class/video4linux")
    devices: list[CameraDevice] = []
    if not sys_v4l.exists():
        return devices

    entries = sorted(sys_v4l.glob("video*"), key=lambda p: int(p.name.replace("video", "") or 0))
    for entry in entries:
        index_file = entry / "index"
        if index_file.exists():
            try:
                if index_file.read_text(encoding="utf-8").strip() != "0":
                    continue
            except OSError:
                pass
        dev_path = f"/dev/{entry.name}"
        if not os.path.exists(dev_path):
            continue
        name = entry.name
        name_file = entry / "name"
        if name_file.exists():
            try:
                name = name_file.read_text(encoding="utf-8").strip() or entry.name
            except OSError:
                pass
        is_ir = "ir" in name.lower() or "infrared" in name.lower()
        devices.append(CameraDevice(path=dev_path, name=name, is_ir=is_ir))
    return devices


@dataclass(frozen=True)
class CameraProbeResult:
    """Diagnostic status for a discovered V4L2 camera device."""

    device: CameraDevice
    opened: bool
    frame_shape: tuple[int, ...] | None = None
    mean_brightness: float = 0.0
    error: str = ""


def frame_mean_brightness(frame: Any) -> float:
    """Compute mean pixel brightness (0.0-255.0) for a frame."""
    if frame is None or getattr(frame, "size", 0) == 0:
        return 0.0
    try:
        return float(frame.mean())
    except Exception:
        return 0.0


def is_frame_usable(frame: Any, min_brightness: float = 2.0) -> bool:
    """Return True if a frame is non-empty and not effectively all-black."""
    return frame is not None and getattr(frame, "size", 0) > 0 and frame_mean_brightness(frame) >= min_brightness


def resolve_camera_candidates(preferred: str = "auto") -> list[str]:
    """Return ordered list of camera device paths to try opening."""
    discovered = [cam.path for cam in list_cameras()]
    if preferred and preferred != "auto":
        if preferred in discovered:
            return [preferred] + [d for d in discovered if d != preferred]
        if os.path.exists(preferred):
            return [preferred] + discovered
    return discovered or ["/dev/video0"]


class CameraStream:
    """Managed OpenCV V4L2 camera capture normalizing RGB/IR frames to BGR."""

    def __init__(self, preferred_device: str = "auto", width: int = 640, height: int = 480) -> None:
        self.preferred_device = preferred_device
        self.width = width
        self.height = height
        self.cap: Any = None
        self.active_device: str | None = None

    def open(self) -> tuple[bool, str]:
        """Try opening the preferred or auto-detected camera device.

        In ``auto`` mode, if the first readable camera yields near-black frames
        (common with unlit IR sensors), prefer a later readable camera with
        usable brightness while keeping the first camera as fallback.
        """
        import cv2

        self.close()
        candidates = resolve_camera_candidates(self.preferred_device)
        auto_mode = not self.preferred_device or self.preferred_device == "auto"
        fallback_dev: str | None = None

        for dev in candidates:
            cap = cv2.VideoCapture(dev, cv2.CAP_V4L2)
            if not cap or not cap.isOpened():
                if cap:
                    cap.release()
                continue
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            sample_frame = None
            for _ in range(5):
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    sample_frame = frame
                    if is_frame_usable(frame):
                        break
            if sample_frame is not None:
                if not auto_mode or is_frame_usable(sample_frame):
                    self.cap = cap
                    self.active_device = dev
                    return True, dev
                if fallback_dev is None:
                    fallback_dev = dev
            cap.release()

        if fallback_dev is not None:
            cap = cv2.VideoCapture(fallback_dev, cv2.CAP_V4L2)
            if cap and cap.isOpened():
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
                self.cap = cap
                self.active_device = fallback_dev
                return True, fallback_dev
            if cap:
                cap.release()

        return False, "No working camera found (check /dev/video* permissions or close other camera apps)."

    def read_bgr(self) -> Any | None:
        """Read a single frame and ensure 3-channel BGR output (converting IR grayscale)."""
        if self.cap is None:
            return None
        import cv2

        ret, frame = self.cap.read()
        if not ret or frame is None or frame.size == 0:
            return None
        if len(frame.shape) == 2:
            return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        if frame.shape[2] == 1:
            return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        return frame

    def close(self) -> None:
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None
        self.active_device = None

    def __enter__(self) -> "CameraStream":
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()


def probe_cameras() -> list[CameraProbeResult]:
    """Open each discovered camera briefly and report shape and average brightness."""
    results: list[CameraProbeResult] = []
    for dev in list_cameras():
        with CameraStream(preferred_device=dev.path) as stream:
            ok, info = stream.open()
            if not ok or stream.active_device != dev.path:
                results.append(CameraProbeResult(device=dev, opened=False, error=info))
                continue
            last_frame = None
            for _ in range(5):
                frame = stream.read_bgr()
                if frame is not None:
                    last_frame = frame
            if last_frame is None:
                results.append(
                    CameraProbeResult(device=dev, opened=False, error="Camera opened but returned no frames.")
                )
            else:
                results.append(
                    CameraProbeResult(
                        device=dev,
                        opened=True,
                        frame_shape=tuple(int(x) for x in last_frame.shape),
                        mean_brightness=round(frame_mean_brightness(last_frame), 1),
                    )
                )
    return results
