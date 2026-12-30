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
    contrast_std: float = 0.0
    lit_frames: int = 0
    total_frames: int = 0
    strobe_detected: bool = False
    error: str = ""


def frame_mean_brightness(frame: Any) -> float:
    """Compute mean pixel brightness (0.0-255.0) for a frame."""
    if frame is None or getattr(frame, "size", 0) == 0:
        return 0.0
    try:
        return float(frame.mean())
    except Exception:
        return 0.0


def frame_contrast(frame: Any) -> float:
    """Compute pixel standard deviation (contrast) for a frame."""
    if frame is None or getattr(frame, "size", 0) == 0:
        return 0.0
    try:
        return float(frame.std())
    except Exception:
        return 0.0


def is_frame_usable(frame: Any, min_brightness: float = 2.0) -> bool:
    """Return True if a frame is non-empty and not effectively all-black."""
    return frame is not None and getattr(frame, "size", 0) > 0 and frame_mean_brightness(frame) >= min_brightness


def enhance_low_light(frame_bgr: Any, force_ir: bool = False) -> Any:
    """Apply gentle CLAHE contrast enhancement for dim RGB or grayscale IR frames."""
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        return frame_bgr
    mean = frame_mean_brightness(frame_bgr)
    if not force_ir and mean >= 55.0:
        return frame_bgr
    import cv2

    clahe = cv2.createCLAHE(clipLimit=2.2 if force_ir else 1.8, tileGridSize=(8, 8))
    if len(frame_bgr.shape) == 2 or frame_bgr.shape[2] == 1:
        gray = frame_bgr if len(frame_bgr.shape) == 2 else frame_bgr[:, :, 0]
        return cv2.cvtColor(clahe.apply(gray), cv2.COLOR_GRAY2BGR)
    if force_ir:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        return cv2.cvtColor(clahe.apply(gray), cv2.COLOR_GRAY2BGR)
    lab = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    l_ch = clahe.apply(l_ch)
    return cv2.cvtColor(cv2.merge((l_ch, a_ch, b_ch)), cv2.COLOR_LAB2BGR)


def _is_ir_path(path: str) -> bool:
    for cam in list_cameras():
        if cam.path == path:
            return cam.is_ir
    return "ir" in path.lower()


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
        self.active_is_ir: bool = False

    def open(self) -> tuple[bool, str]:
        """Try opening the preferred or auto-detected camera device.

        In ``auto`` mode, RGB cameras are tried first and dark/unlit cameras
        (such as covered RGB lenses or unlit IR emitters) are skipped in favor
        of a brighter readable camera, while keeping the first camera as fallback.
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
            best_brightness = -1.0
            for _ in range(8):
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    b = frame_mean_brightness(frame)
                    if b > best_brightness:
                        best_brightness = b
                        sample_frame = frame
                    if b >= 12.0:
                        break
            if sample_frame is not None:
                if not auto_mode or is_frame_usable(sample_frame, min_brightness=8.0):
                    self.cap = cap
                    self.active_device = dev
                    self.active_is_ir = _is_ir_path(dev)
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
                self.active_is_ir = _is_ir_path(fallback_dev)
                return True, fallback_dev
            if cap:
                cap.release()

        return False, "No working camera found (check /dev/video* permissions or close other camera apps)."

    def _normalize_bgr(self, frame: Any) -> Any:
        import cv2

        if len(frame.shape) == 2:
            return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        if frame.shape[2] == 1:
            return cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        return frame

    def read_bgr(self, skip_dark: bool | None = None, max_attempts: int = 4) -> Any | None:
        """Read a frame normalized to 3-channel BGR.

        For strobing IR cameras (which commonly alternate lit and black frames),
        near-black frames are automatically skipped so callers receive lit frames.
        """
        if self.cap is None:
            return None
        should_skip = self.active_is_ir if skip_dark is None else bool(skip_dark)
        attempts = max(1, int(max_attempts)) if should_skip else 1
        last_bgr = None

        for _ in range(attempts):
            ret, frame = self.cap.read()
            if not ret or frame is None or frame.size == 0:
                continue
            bgr = self._normalize_bgr(frame)
            last_bgr = bgr
            if not should_skip or is_frame_usable(bgr):
                return bgr
        return last_bgr

    def close(self) -> None:
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None
        self.active_device = None
        self.active_is_ir = False

    def __enter__(self) -> "CameraStream":
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()


def probe_cameras(sample_frames: int = 8) -> list[CameraProbeResult]:
    """Open each discovered camera briefly and report shape, brightness, contrast, and IR strobe."""
    results: list[CameraProbeResult] = []
    count = max(3, int(sample_frames))
    for dev in list_cameras():
        with CameraStream(preferred_device=dev.path) as stream:
            ok, info = stream.open()
            if not ok or stream.active_device != dev.path:
                results.append(CameraProbeResult(device=dev, opened=False, error=info))
                continue
            best_frame = None
            best_brightness = -1.0
            lit_frames = 0
            total_frames = 0
            for _ in range(count):
                frame = stream.read_bgr(skip_dark=False)
                if frame is None:
                    continue
                total_frames += 1
                b = frame_mean_brightness(frame)
                if b >= 2.0:
                    lit_frames += 1
                if b > best_brightness:
                    best_brightness = b
                    best_frame = frame
            if best_frame is None:
                results.append(
                    CameraProbeResult(device=dev, opened=False, error="Camera opened but returned no frames.")
                )
            else:
                strobe = dev.is_ir and 0 < lit_frames < total_frames
                results.append(
                    CameraProbeResult(
                        device=dev,
                        opened=True,
                        frame_shape=tuple(int(x) for x in best_frame.shape),
                        mean_brightness=round(frame_mean_brightness(best_frame), 1),
                        contrast_std=round(frame_contrast(best_frame), 1),
                        lit_frames=lit_frames,
                        total_frames=total_frames,
                        strobe_detected=strobe,
                    )
                )
    return results
