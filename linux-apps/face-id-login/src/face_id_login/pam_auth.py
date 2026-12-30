"""PAM authentication entrypoint executed by pam_exec.so during login/unlock/sudo."""

from __future__ import annotations

import os
import sys
import syslog
import time

from .auth import is_pam_service_allowed
from .camera import CameraStream, enhance_low_light, is_frame_usable
from .config import UserStore
from .engine import FaceEngine
from .matcher import evaluate_face_match


def _log(level: int, message: str) -> None:
    try:
        syslog.syslog(level, f"face-id-login: {message}")
    except Exception:
        pass


def authenticate_pam_env(env: dict[str, str] | None = None) -> int:
    """Run Face ID authentication from PAM_EXEC environment. Returns 0 on match, 1 otherwise."""
    environ = env if env is not None else os.environ
    syslog.openlog("face-id-login", syslog.LOG_PID, syslog.LOG_AUTHPRIV)

    pam_type = environ.get("PAM_TYPE", "")
    pam_user = environ.get("PAM_USER", "").strip()
    pam_service = environ.get("PAM_SERVICE", "").strip()
    pam_rhost = environ.get("PAM_RHOST", "").strip()

    if pam_type and pam_type != "auth":
        return 1
    if not pam_user:
        return 1

    # Never allow remote SSH sessions to trigger local webcam auth
    if pam_rhost or environ.get("SSH_CONNECTION") or environ.get("SSH_TTY"):
        return 1

    try:
        store = UserStore(username=pam_user)
    except Exception as exc:
        _log(syslog.LOG_WARNING, f"Unknown user '{pam_user}': {exc}")
        return 1

    try:
        safe = store.is_safe_for_pam()
    except OSError as exc:
        _log(syslog.LOG_WARNING, f"Cannot access Face ID data for {pam_user} ({pam_service}): {exc}")
        return 1
    if not safe:
        try:
            exists = store.data_dir.exists()
        except OSError:
            exists = False
        if exists:
            _log(syslog.LOG_WARNING, f"Unsafe Face ID data permissions for {pam_user} ({pam_service}): {store.data_dir}")
        return 1

    config = store.load_config()
    if not is_pam_service_allowed(pam_service, config):
        return 1

    profiles = [p for p in store.load_profiles() if p.enabled]
    if not profiles:
        return 1

    try:
        engine = FaceEngine(det_score_threshold=0.65)
    except Exception as exc:
        _log(syslog.LOG_ERR, f"Failed to initialize face engine: {exc}")
        return 1

    stream = CameraStream(preferred_device=config.camera_device)
    ok, cam_info = stream.open()
    if not ok:
        _log(syslog.LOG_WARNING, f"Camera unavailable for {pam_user} ({pam_service}): {cam_info}")
        return 1

    deadline = time.monotonic() + float(config.auth_timeout_sec)
    consecutive_matches = 0
    best_decision = None

    try:
        while time.monotonic() < deadline:
            frame = stream.read_bgr()
            if frame is None or not is_frame_usable(frame):
                time.sleep(0.03)
                continue

            if config.low_light_boost:
                frame = enhance_low_light(frame, force_ir=stream.active_is_ir)

            try:
                face = engine.detect_primary_face(
                    frame,
                    hfov_deg=config.camera_hfov_deg,
                    focal_scale=config.focal_scale,
                )
            except Exception as exc:
                _log(syslog.LOG_ERR, f"Face detection error for {pam_user} ({pam_service}): {exc}")
                return 1
            if face is None:
                consecutive_matches = 0
                continue

            try:
                embedding = engine.extract_embedding(frame, face)
            except Exception as exc:
                _log(syslog.LOG_ERR, f"Embedding error for {pam_user} ({pam_service}): {exc}")
                return 1
            decision = evaluate_face_match(
                candidate_embedding=embedding,
                distance_cm=face.distance_cm,
                profiles=profiles,
                threshold=config.threshold,
                distance_enabled=config.distance_enabled,
                min_distance_cm=config.min_distance_cm,
                max_distance_cm=config.max_distance_cm,
            )
            best_decision = decision
            if decision.matched:
                consecutive_matches += 1
                if consecutive_matches >= config.required_matches:
                    _log(
                        syslog.LOG_INFO,
                        f"Matched {pam_user} on {pam_service} "
                        f"(cam={stream.active_device}, profile={decision.profile_name}, "
                        f"score={decision.similarity:.3f}, dist={decision.distance_cm:.1f}cm)",
                    )
                    return 0
            else:
                consecutive_matches = 0
    finally:
        stream.close()

    if best_decision is not None:
        _log(
            syslog.LOG_INFO,
            f"No unlock for {pam_user} on {pam_service}: {best_decision.reason}",
        )
    else:
        _log(syslog.LOG_INFO, f"No face detected for {pam_user} on {pam_service} within timeout")
    return 1


def main() -> int:
    return authenticate_pam_env()


if __name__ == "__main__":
    raise SystemExit(main())
