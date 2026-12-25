"""OpenCV YuNet + SFace face detection, distance estimation, and embedding extraction."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import DEFAULT_HFOV_DEG
from .matcher import estimate_distance_cm, normalize_vector

YUNET_MODEL_NAME = "face_detection_yunet_2023mar.onnx"
SFACE_MODEL_NAME = "face_recognition_sface_2021dec.onnx"


def find_models_dir() -> Path:
    """Locate ONNX models directory for installed .deb or local source checkout."""
    candidates = [
        Path("/usr/share/face-id-login/models"),
        Path(__file__).resolve().parents[2] / "models",
        Path("/usr/lib/face-id-login/models"),
    ]
    for path in candidates:
        if (path / YUNET_MODEL_NAME).is_file() and (path / SFACE_MODEL_NAME).is_file():
            return path
    raise FileNotFoundError(
        f"ONNX face models ({YUNET_MODEL_NAME}, {SFACE_MODEL_NAME}) not found. "
        f"Looked in: {', '.join(str(p) for p in candidates)}"
    )


@dataclass
class DetectedFace:
    """Single detected face with bounding box, 5 landmarks, score, and estimated distance."""

    bbox: tuple[int, int, int, int]
    score: float
    right_eye: tuple[float, float]
    left_eye: tuple[float, float]
    nose: tuple[float, float]
    right_mouth: tuple[float, float]
    left_mouth: tuple[float, float]
    distance_cm: float
    raw_row: Any


class FaceEngine:
    """Wraps OpenCV FaceDetectorYN (YuNet) and FaceRecognizerSF (SFace)."""

    def __init__(self, models_dir: Path | None = None, det_score_threshold: float = 0.65) -> None:
        import cv2

        self.models_dir = models_dir or find_models_dir()
        yunet_path = str(self.models_dir / YUNET_MODEL_NAME)
        sface_path = str(self.models_dir / SFACE_MODEL_NAME)

        self._cv2 = cv2
        self._detector = cv2.FaceDetectorYN.create(
            yunet_path,
            "",
            (320, 320),
            float(det_score_threshold),
            0.3,
            5000,
        )
        self._recognizer = cv2.FaceRecognizerSF.create(sface_path, "")
        self._input_size: tuple[int, int] | None = None

    def detect_faces(
        self,
        frame_bgr: Any,
        hfov_deg: float = DEFAULT_HFOV_DEG,
        focal_scale: float = 1.0,
    ) -> list[DetectedFace]:
        """Detect all faces in a BGR frame and compute each face's distance in cm."""
        if frame_bgr is None or frame_bgr.size == 0:
            return []
        height, width = frame_bgr.shape[:2]
        if self._input_size != (width, height):
            self._detector.setInputSize((width, height))
            self._input_size = (width, height)

        _retval, faces = self._detector.detect(frame_bgr)
        if faces is None or len(faces) == 0:
            return []

        results: list[DetectedFace] = []
        for row in faces:
            x, y, w, h = int(row[0]), int(row[1]), int(row[2]), int(row[3])
            re = (float(row[4]), float(row[5]))
            le = (float(row[6]), float(row[7]))
            nose = (float(row[8]), float(row[9]))
            rm = (float(row[10]), float(row[11]))
            lm = (float(row[12]), float(row[13]))
            score = float(row[14])
            dist_cm = estimate_distance_cm(
                frame_width=width,
                right_eye=re,
                left_eye=le,
                face_width_px=max(w, 1),
                hfov_deg=hfov_deg,
                focal_scale=focal_scale,
            )
            results.append(
                DetectedFace(
                    bbox=(x, y, w, h),
                    score=score,
                    right_eye=re,
                    left_eye=le,
                    nose=nose,
                    right_mouth=rm,
                    left_mouth=lm,
                    distance_cm=dist_cm,
                    raw_row=row,
                )
            )

        # Largest/closest face first
        results.sort(key=lambda f: f.bbox[2] * f.bbox[3], reverse=True)
        return results

    def detect_primary_face(
        self,
        frame_bgr: Any,
        hfov_deg: float = DEFAULT_HFOV_DEG,
        focal_scale: float = 1.0,
    ) -> DetectedFace | None:
        """Return the largest detected face in the frame, or None."""
        faces = self.detect_faces(frame_bgr, hfov_deg=hfov_deg, focal_scale=focal_scale)
        return faces[0] if faces else None

    def extract_embedding(self, frame_bgr: Any, face: DetectedFace) -> list[float]:
        """Align face using 5 landmarks and extract 128-D normalized SFace embedding."""
        aligned = self._recognizer.alignCrop(frame_bgr, face.raw_row)
        feature = self._recognizer.feature(aligned)
        return normalize_vector(feature.flatten().tolist())
