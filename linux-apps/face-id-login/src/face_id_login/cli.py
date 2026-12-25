"""CLI commands for Face ID Login (--doctor, --list, --enroll, --test)."""

from __future__ import annotations

import getpass
import os
import sys
import time
from pathlib import Path

from .auth import get_pam_system_status, verify_user_password
from .camera import CameraStream, frame_mean_brightness, is_frame_usable, probe_cameras
from .config import FaceProfile, UserStore
from .engine import SFACE_MODEL_NAME, YUNET_MODEL_NAME, FaceEngine, find_models_dir
from .matcher import evaluate_face_match


def run_doctor(store: UserStore | None = None) -> int:
    """Print diagnostics for OpenCV, models, cameras, PAM status, profiles, and keyring."""
    store = store or UserStore()
    ok = True

    print(f"=== Face ID Login Doctor (user={store.username}) ===")

    # 1. OpenCV
    try:
        import cv2

        print(f"[OK] OpenCV: {cv2.__version__}")
    except Exception as exc:
        print(f"[ERR] OpenCV import failed: {exc}")
        ok = False

    # 2. Models & engine
    try:
        models_dir = find_models_dir()
        print(f"[OK] Models directory: {models_dir}")
        print(f"     - {YUNET_MODEL_NAME}")
        print(f"     - {SFACE_MODEL_NAME}")
        engine = FaceEngine(models_dir=models_dir, det_score_threshold=0.65)
        import numpy as np

        engine.detect_faces(np.zeros((240, 320, 3), dtype=np.uint8))
        print("[OK] FaceEngine initialized & YuNet inference succeeded")
    except Exception as exc:
        print(f"[ERR] FaceEngine check failed: {exc}")
        ok = False

    # 3. Cameras
    probes = probe_cameras()
    if not probes:
        print("[ERR] No V4L2 camera devices found (/dev/video*)")
        ok = False
    else:
        usable_count = 0
        for res in probes:
            if not res.opened:
                print(f"[WARN] {res.device.label}: failed ({res.error})")
                continue
            status = "OK" if res.mean_brightness >= 2.0 else "WARN (very dark/blank frame)"
            if res.mean_brightness >= 2.0:
                usable_count += 1
            print(
                f"[{status}] {res.device.label}: "
                f"shape={res.frame_shape}, mean_brightness={res.mean_brightness:.1f}"
            )
        if usable_count == 0:
            print("[WARN] No bright/usable camera frame detected (check lens shutter or IR emitter).")

    # 4. PAM status
    pam = get_pam_system_status()
    if pam.fully_active:
        print("[OK] System PAM integration: ACTIVE (/etc/pam.d/common-auth)")
    else:
        print(
            "[WARN] System PAM integration: incomplete "
            f"(pam_config={pam.pam_config_installed}, "
            f"common_auth={pam.common_auth_active}, "
            f"helper={pam.helper_installed})"
        )

    # 5. User store & profiles
    cfg = store.load_config()
    profiles = store.load_profiles()
    active_profiles = [p for p in profiles if p.enabled]
    print(
        f"[{'OK' if store.is_safe_for_pam() or not store.data_dir.exists() else 'ERR'}] "
        f"Data dir: {store.data_dir} "
        f"(safe_for_pam={store.is_safe_for_pam()})"
    )
    print(
        f"[INFO] Profiles: {len(profiles)} total, {len(active_profiles)} active | "
        f"camera={cfg.camera_device} | threshold={cfg.threshold:.2f} | "
        f"distance={cfg.min_distance_cm:.0f}-{cfg.max_distance_cm:.0f} cm "
        f"({'enabled' if cfg.distance_enabled else 'disabled'})"
    )
    if not active_profiles:
        print("[WARN] No active Face ID profile enrolled yet (run `face-id-login --enroll` or use the GUI).")

    # 6. Keyring reminder (metadata check only — never reads keyring contents)
    login_keyring = Path.home() / ".local" / "share" / "keyrings" / "login.keyring"
    if login_keyring.exists():
        print(
            "[INFO] Encrypted login.keyring detected. Face ID login cannot supply your password to "
            "unlock GNOME Keyring; consider using a blank-password default keyring in Seahorse "
            "if you see 'Unlock Login Keyring' prompts."
        )

    return 0 if ok else 1


def run_list(store: UserStore | None = None) -> int:
    """List enrolled Face ID profiles and active settings."""
    store = store or UserStore()
    cfg = store.load_config()
    profiles = store.load_profiles()

    print(
        f"User: {store.username} | Enabled: {cfg.enabled} | Camera: {cfg.camera_device} | "
        f"Threshold: {cfg.threshold:.2f} | Distance: {cfg.min_distance_cm:.0f}-{cfg.max_distance_cm:.0f} cm "
        f"({'on' if cfg.distance_enabled else 'off'})"
    )
    if not profiles:
        print("No Face ID profiles enrolled.")
        return 0

    for prof in profiles:
        state = "active" if prof.enabled else "disabled"
        print(
            f"- {prof.name} (id={prof.id}, {state}, samples={prof.sample_count}, "
            f"avg_dist={prof.avg_distance_cm:.1f} cm, camera={prof.camera_device}, created={prof.created_at})"
        )
    return 0


def run_enroll(
    name: str | None = None,
    samples: int = 6,
    camera: str | None = None,
    timeout_sec: float = 15.0,
    store: UserStore | None = None,
) -> int:
    """Enroll a new Face ID profile from the terminal (password-gated for non-root)."""
    store = store or UserStore()
    target_samples = max(min(int(samples), 15), 3)
    timeout = max(min(float(timeout_sec), 60.0), 3.0)

    if os.geteuid() != 0:
        if not sys.stdin.isatty():
            print("ERROR: Interactive terminal required for password verification.", file=sys.stderr)
            return 1
        password = getpass.getpass(f"Linux password for {store.username}: ")
        ok, msg = verify_user_password(store.username, password)
        if not ok:
            print(f"ERROR: {msg}", file=sys.stderr)
            return 1

    cfg = store.load_config()
    preferred_camera = camera or cfg.camera_device

    try:
        engine = FaceEngine(det_score_threshold=0.65)
    except Exception as exc:
        print(f"ERROR: Failed to initialize FaceEngine: {exc}", file=sys.stderr)
        return 1

    with CameraStream(preferred_device=preferred_camera) as stream:
        ok, info = stream.open()
        if not ok:
            print(f"ERROR: {info}", file=sys.stderr)
            return 1

        active_cam = stream.active_device or preferred_camera
        print(f"Enrolling on camera {active_cam}. Look directly at the camera...")
        embeddings: list[list[float]] = []
        distances: list[float] = []
        last_capture = 0.0
        deadline = time.monotonic() + timeout

        while len(embeddings) < target_samples and time.monotonic() < deadline:
            frame = stream.read_bgr()
            if frame is None:
                time.sleep(0.03)
                continue
            if not is_frame_usable(frame):
                brightness = frame_mean_brightness(frame)
                print(
                    f"WAIT: Dark/blank frame on {active_cam} (brightness={brightness:.1f})...",
                    end="\r",
                    flush=True,
                )
                time.sleep(0.1)
                continue

            try:
                face = engine.detect_primary_face(
                    frame,
                    hfov_deg=cfg.camera_hfov_deg,
                    focal_scale=cfg.focal_scale,
                )
            except Exception as exc:
                print(f"\nERROR: Face detection failed: {exc}", file=sys.stderr)
                return 1

            now = time.monotonic()
            if face is not None and face.score >= 0.72 and (now - last_capture) >= 0.25:
                try:
                    emb = engine.extract_embedding(frame, face)
                except Exception as exc:
                    print(f"\nERROR: Embedding extraction failed: {exc}", file=sys.stderr)
                    return 1
                embeddings.append(emb)
                distances.append(face.distance_cm)
                last_capture = now
                print(
                    f"  Captured {len(embeddings)}/{target_samples} "
                    f"(det={face.score:.2f}, dist={face.distance_cm:.1f} cm)"
                )
            else:
                time.sleep(0.03)

        if len(embeddings) < target_samples:
            print(
                f"ERROR: Only captured {len(embeddings)}/{target_samples} samples before timeout.",
                file=sys.stderr,
            )
            return 2

        existing = len(store.load_profiles())
        profile_name = name or ("My Face ID" if existing == 0 else f"Face ID #{existing + 1}")
        avg_dist = sum(distances) / len(distances)
        profile = FaceProfile.create(
            name=profile_name,
            embeddings=embeddings,
            avg_distance_cm=avg_dist,
            camera_device=active_cam,
        )
        store.add_profile(profile)
        print(
            f"Saved Face ID '{profile.name}' (id={profile.id}, samples={profile.sample_count}, "
            f"avg_dist={profile.avg_distance_cm:.1f} cm, camera={active_cam})."
        )
        if cfg.distance_enabled and avg_dist < cfg.min_distance_cm + 5.0:
            print(
                f"TIP: Your avg distance ({avg_dist:.1f} cm) is close to min_distance_cm "
                f"({cfg.min_distance_cm:.0f} cm). Consider lowering Minimum Distance or calibrating in the GUI."
            )

    return 0


def run_test(timeout_sec: float | None = None, store: UserStore | None = None) -> int:
    """Run a live PAM-equivalent Face ID match test from the terminal."""
    store = store or UserStore()
    cfg = store.load_config()
    profiles = [p for p in store.load_profiles() if p.enabled]
    if not profiles:
        print("No active Face ID profiles found. Run `face-id-login --enroll` first.", file=sys.stderr)
        return 1

    timeout = float(timeout_sec) if timeout_sec is not None else float(cfg.auth_timeout_sec)
    timeout = max(min(timeout, 30.0), 1.0)

    try:
        engine = FaceEngine(det_score_threshold=0.65)
    except Exception as exc:
        print(f"ERROR: Failed to initialize FaceEngine: {exc}", file=sys.stderr)
        return 1

    with CameraStream(preferred_device=cfg.camera_device) as stream:
        ok, info = stream.open()
        if not ok:
            print(f"ERROR: {info}", file=sys.stderr)
            return 1

        print(
            f"Testing on {stream.active_device} "
            f"(timeout={timeout:.1f}s, threshold={cfg.threshold:.2f}, "
            f"required_matches={cfg.required_matches})..."
        )
        deadline = time.monotonic() + timeout
        consecutive = 0
        last_reason = "No face detected"

        while time.monotonic() < deadline:
            frame = stream.read_bgr()
            if frame is None:
                time.sleep(0.03)
                continue
            try:
                face = engine.detect_primary_face(
                    frame,
                    hfov_deg=cfg.camera_hfov_deg,
                    focal_scale=cfg.focal_scale,
                )
            except Exception as exc:
                print(f"ERROR: Face detection failed: {exc}", file=sys.stderr)
                return 1
            if face is None:
                consecutive = 0
                continue
            try:
                emb = engine.extract_embedding(frame, face)
            except Exception as exc:
                print(f"ERROR: Embedding extraction failed: {exc}", file=sys.stderr)
                return 1

            decision = evaluate_face_match(
                candidate_embedding=emb,
                distance_cm=face.distance_cm,
                profiles=profiles,
                threshold=cfg.threshold,
                distance_enabled=cfg.distance_enabled,
                min_distance_cm=cfg.min_distance_cm,
                max_distance_cm=cfg.max_distance_cm,
            )
            last_reason = decision.reason
            print(
                f"  score={decision.similarity:.3f} | dist={decision.distance_cm:.1f} cm | {decision.reason}"
            )
            if decision.matched:
                consecutive += 1
                if consecutive >= cfg.required_matches:
                    print(f"PASS: Would unlock via '{decision.profile_name}'.")
                    return 0
            else:
                consecutive = 0

        print(f"NO UNLOCK: {last_reason} (would fall back to password).")
        return 1
