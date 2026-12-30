"""Pure-Python / NumPy mathematical utilities for distance estimation and face matching."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

from . import AVG_FACE_WIDTH_CM, AVG_IPD_CM, DEFAULT_HFOV_DEG


@dataclass(frozen=True)
class MatchDecision:
    """Result of evaluating a detected face against enrolled profiles and thresholds."""

    matched: bool
    similarity: float
    threshold: float
    threshold_ok: bool
    distance_cm: float
    min_distance_cm: float
    max_distance_cm: float
    distance_ok: bool
    profile_id: str | None
    profile_name: str | None
    reason: str


def focal_length_px(frame_width: int, hfov_deg: float = DEFAULT_HFOV_DEG, focal_scale: float = 1.0) -> float:
    """Compute horizontal focal length in pixels from frame width, FOV, and calibration scale."""
    width = max(int(frame_width), 1)
    half_fov = math.radians(max(min(hfov_deg, 170.0), 10.0) / 2.0)
    return (width / (2.0 * math.tan(half_fov))) * max(float(focal_scale), 0.1)


def estimate_distance_cm(
    frame_width: int,
    right_eye: tuple[float, float],
    left_eye: tuple[float, float],
    face_width_px: float,
    hfov_deg: float = DEFAULT_HFOV_DEG,
    focal_scale: float = 1.0,
) -> float:
    """Estimate face distance from camera in centimeters using inter-pupillary distance."""
    f_px = focal_length_px(frame_width, hfov_deg=hfov_deg, focal_scale=focal_scale)
    eye_px = math.hypot(left_eye[0] - right_eye[0], left_eye[1] - right_eye[1])
    if eye_px >= 4.0:
        dist = (AVG_IPD_CM * f_px) / eye_px
    else:
        dist = (AVG_FACE_WIDTH_CM * f_px) / max(float(face_width_px), 1.0)
    return round(max(min(dist, 500.0), 5.0), 1)


def calibrate_focal_scale(
    known_distance_cm: float,
    right_eye: tuple[float, float],
    left_eye: tuple[float, float],
    face_width_px: float,
    frame_width: int,
    hfov_deg: float = DEFAULT_HFOV_DEG,
) -> float:
    """Calculate focal_scale so estimate_distance_cm matches known_distance_cm."""
    base_f_px = focal_length_px(frame_width, hfov_deg=hfov_deg, focal_scale=1.0)
    eye_px = math.hypot(left_eye[0] - right_eye[0], left_eye[1] - right_eye[1])
    if eye_px >= 4.0:
        needed_f_px = (known_distance_cm * eye_px) / AVG_IPD_CM
    else:
        needed_f_px = (known_distance_cm * max(float(face_width_px), 1.0)) / AVG_FACE_WIDTH_CM
    scale = needed_f_px / max(base_f_px, 1e-6)
    return round(max(min(scale, 5.0), 0.2), 4)


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute cosine similarity in [-1.0, 1.0] between two embedding vectors."""
    if len(vec_a) != len(vec_b) or not vec_a:
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b):
        fa = float(a)
        fb = float(b)
        dot += fa * fb
        norm_a += fa * fa
        norm_b += fb * fb
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    if denom <= 1e-12:
        return 0.0
    return max(min(dot / denom, 1.0), -1.0)


def normalize_vector(vec: Sequence[float]) -> list[float]:
    """Return L2-normalized list of floats."""
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm <= 1e-12:
        return [0.0 for _ in vec]
    return [float(x) / norm for x in vec]


def estimate_pose_yaw(
    right_eye: tuple[float, float],
    left_eye: tuple[float, float],
    nose: tuple[float, float],
) -> float:
    """Estimate normalized horizontal head yaw in [-1.0, 1.0] from eye/nose landmarks.

    Values near 0.0 indicate looking straight ahead; negative/positive values
    indicate turning left or right.
    """
    eye_mid_x = (float(right_eye[0]) + float(left_eye[0])) / 2.0
    half_eye_span = max(abs(float(left_eye[0]) - float(right_eye[0])) / 2.0, 1e-6)
    raw = (float(nose[0]) - eye_mid_x) / half_eye_span
    return round(max(min(raw, 1.0), -1.0), 3)


def estimate_sharpness(frame_bgr: object, bbox: tuple[int, int, int, int]) -> float:
    """Compute Laplacian variance sharpness inside a detected face bounding box."""
    if frame_bgr is None:
        return 0.0
    import cv2

    h, w = frame_bgr.shape[:2]  # type: ignore[attr-defined]
    x, y, bw, bh = bbox
    x1 = max(0, int(x))
    y1 = max(0, int(y))
    x2 = min(int(w), int(x + bw))
    y2 = min(int(h), int(y + bh))
    if x2 - x1 < 8 or y2 - y1 < 8:
        return 0.0
    crop = frame_bgr[y1:y2, x1:x2]  # type: ignore[index]
    gray = crop if len(crop.shape) == 2 else cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1)


def is_diverse_embedding(
    candidate: Sequence[float],
    existing: Sequence[Sequence[float]],
    max_similarity: float = 0.985,
) -> bool:
    """Return True if candidate embedding differs enough from already-captured samples."""
    if not existing:
        return True
    for stored in existing:
        if cosine_similarity(candidate, stored) > float(max_similarity):
            return False
    return True


def enroll_pose_hint(sample_index: int, total_samples: int) -> str:
    """Return a short pose prompt for guided multi-angle Face ID enrollment."""
    if total_samples <= 1:
        return "Look straight at the camera"
    ratio = sample_index / max(total_samples - 1, 1)
    if ratio < 0.25:
        return "Look straight at the camera"
    if ratio < 0.50:
        return "Turn your head slightly LEFT"
    if ratio < 0.75:
        return "Turn your head slightly RIGHT"
    return "Look straight & tilt slightly up/down"


def evaluate_face_match(
    candidate_embedding: Sequence[float],
    distance_cm: float,
    profiles: Sequence[object],
    threshold: float,
    distance_enabled: bool,
    min_distance_cm: float,
    max_distance_cm: float,
) -> MatchDecision:
    """Evaluate candidate face embedding & distance against all enabled Face ID profiles."""
    best_score = -1.0
    best_id: str | None = None
    best_name: str | None = None

    for prof in profiles:
        if not getattr(prof, "enabled", True):
            continue
        embeddings = getattr(prof, "embeddings", ())
        for stored in embeddings:
            score = cosine_similarity(candidate_embedding, stored)
            if score > best_score:
                best_score = score
                best_id = getattr(prof, "id", None)
                best_name = getattr(prof, "name", None)

    if best_score < 0.0:
        best_score = 0.0

    threshold_ok = best_id is not None and best_score >= float(threshold)
    if distance_enabled:
        low = min(float(min_distance_cm), float(max_distance_cm))
        high = max(float(min_distance_cm), float(max_distance_cm))
        distance_ok = low <= float(distance_cm) <= high
    else:
        low = float(min_distance_cm)
        high = float(max_distance_cm)
        distance_ok = True

    matched = threshold_ok and distance_ok

    if best_id is None:
        reason = "No active Face ID profiles"
    elif matched:
        reason = f"Matched {best_name} ({best_score:.2f} >= {threshold:.2f}, {distance_cm:.0f} cm)"
    elif threshold_ok and not distance_ok:
        if distance_cm < low:
            reason = f"Too close ({distance_cm:.0f} cm < {low:.0f} cm min)"
        else:
            reason = f"Too far ({distance_cm:.0f} cm > {high:.0f} cm max)"
    elif not threshold_ok and not distance_ok:
        reason = f"Score {best_score:.2f} < {threshold:.2f} and distance {distance_cm:.0f} cm out of range"
    else:
        reason = f"No match ({best_score:.2f} < {threshold:.2f} threshold)"

    return MatchDecision(
        matched=matched,
        similarity=round(best_score, 4),
        threshold=float(threshold),
        threshold_ok=threshold_ok,
        distance_cm=float(distance_cm),
        min_distance_cm=low,
        max_distance_cm=high,
        distance_ok=distance_ok,
        profile_id=best_id,
        profile_name=best_name,
        reason=reason,
    )
