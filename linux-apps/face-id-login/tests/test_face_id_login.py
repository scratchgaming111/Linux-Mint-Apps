"""Unit and GUI integration tests for Face ID Login."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from face_id_login.auth import is_pam_service_allowed
from face_id_login.camera import (
    CameraStream,
    enhance_low_light,
    frame_mean_brightness,
    is_frame_usable,
    list_cameras,
)
from face_id_login.cli import run_delete, run_list, run_set_camera, run_set_threshold
from face_id_login.config import AppConfig, FaceProfile, UserStore
from face_id_login.engine import FaceEngine, YUNET_MODEL_NAME
from face_id_login.matcher import (
    calibrate_focal_scale,
    cosine_similarity,
    enroll_pose_hint,
    estimate_distance_cm,
    estimate_pose_yaw,
    estimate_sharpness,
    evaluate_face_match,
    is_diverse_embedding,
    normalize_vector,
)
from face_id_login.pam_auth import authenticate_pam_env


class MatcherTests(unittest.TestCase):
    def test_distance_estimation_and_calibration(self) -> None:
        # Frame width 640, eyes 63px apart -> ~50 cm at 65 deg FOV
        dist = estimate_distance_cm(
            frame_width=640,
            right_eye=(288.5, 220.0),
            left_eye=(351.5, 220.0),
            face_width_px=140.0,
        )
        self.assertGreater(dist, 40.0)
        self.assertLess(dist, 60.0)

        # Calibrate so that exact eye spacing corresponds to 40.0 cm
        scale = calibrate_focal_scale(
            known_distance_cm=40.0,
            right_eye=(288.5, 220.0),
            left_eye=(351.5, 220.0),
            face_width_px=140.0,
            frame_width=640,
        )
        calibrated = estimate_distance_cm(
            frame_width=640,
            right_eye=(288.5, 220.0),
            left_eye=(351.5, 220.0),
            face_width_px=140.0,
            focal_scale=scale,
        )
        self.assertAlmostEqual(calibrated, 40.0, places=0)

    def test_evaluate_face_match_threshold_and_distance(self) -> None:
        base = normalize_vector([1.0, 0.5, 0.25, 0.0])
        profile = FaceProfile.create("Primary", [base], avg_distance_cm=50.0)

        # Exact match inside distance range
        ok = evaluate_face_match(base, 50.0, [profile], threshold=0.38, distance_enabled=True, min_distance_cm=20.0, max_distance_cm=85.0)
        self.assertTrue(ok.matched)
        self.assertTrue(ok.threshold_ok)
        self.assertTrue(ok.distance_ok)

        # Too close -> fails distance gate
        too_close = evaluate_face_match(base, 14.0, [profile], threshold=0.38, distance_enabled=True, min_distance_cm=20.0, max_distance_cm=85.0)
        self.assertFalse(too_close.matched)
        self.assertTrue(too_close.threshold_ok)
        self.assertFalse(too_close.distance_ok)

        # Too far -> fails distance gate
        too_far = evaluate_face_match(base, 110.0, [profile], threshold=0.38, distance_enabled=True, min_distance_cm=20.0, max_distance_cm=85.0)
        self.assertFalse(too_far.matched)
        self.assertFalse(too_far.distance_ok)

        # Distance disabled -> matches even at 110 cm
        no_dist_gate = evaluate_face_match(base, 110.0, [profile], threshold=0.38, distance_enabled=False, min_distance_cm=20.0, max_distance_cm=85.0)
        self.assertTrue(no_dist_gate.matched)

        # Different vector below threshold -> fails threshold gate
        other = normalize_vector([0.0, 0.0, 0.1, 1.0])
        no_match = evaluate_face_match(other, 50.0, [profile], threshold=0.38, distance_enabled=True, min_distance_cm=20.0, max_distance_cm=85.0)
        self.assertFalse(no_match.matched)
        self.assertFalse(no_match.threshold_ok)

        # Disabled profile -> never matches
        profile.enabled = False
        disabled = evaluate_face_match(base, 50.0, [profile], threshold=0.38, distance_enabled=True, min_distance_cm=20.0, max_distance_cm=85.0)
        self.assertFalse(disabled.matched)

    def test_cosine_similarity_bounds(self) -> None:
        v = [3.0, 4.0]
        self.assertAlmostEqual(cosine_similarity(v, v), 1.0, places=5)
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0, places=5)


class ConfigAndAuthTests(unittest.TestCase):
    def test_user_store_crud_and_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "face-id-login"
            store = UserStore(base_dir=data_dir)
            cfg = AppConfig(threshold=0.44, min_distance_cm=90.0, max_distance_cm=30.0)
            saved = store.save_config(cfg)
            # min/max swapped cleanly when inverted
            self.assertEqual(saved.min_distance_cm, 30.0)
            self.assertEqual(saved.max_distance_cm, 90.0)
            self.assertEqual(store.load_config().threshold, 0.44)

            p1 = FaceProfile.create("Desk", [[0.1, 0.2, 0.3]], avg_distance_cm=45.0)
            store.add_profile(p1)
            self.assertEqual(len(store.load_profiles()), 1)

            store.set_profile_enabled(p1.id, False)
            self.assertFalse(store.load_profiles()[0].enabled)

            store.delete_profile(p1.id)
            self.assertEqual(len(store.load_profiles()), 0)
            self.assertTrue(store.is_safe_for_pam())

            os.chmod(data_dir, 0o777)
            self.assertFalse(store.is_safe_for_pam())

    def test_pam_service_rules_and_fast_fail(self) -> None:
        cfg = AppConfig(enabled=True)
        self.assertFalse(is_pam_service_allowed("face-id-login-app", cfg))
        self.assertFalse(is_pam_service_allowed("chfn", cfg))
        self.assertFalse(is_pam_service_allowed("sshd", cfg))
        self.assertTrue(is_pam_service_allowed("lightdm", cfg))
        self.assertTrue(is_pam_service_allowed("cinnamon", cfg))
        self.assertTrue(is_pam_service_allowed("cinnamon-screensaver", cfg))
        self.assertTrue(is_pam_service_allowed("sudo", cfg))
        self.assertTrue(is_pam_service_allowed("polkit-1", cfg))

        # Regression: PAM config must use `quiet quiet_log` so fallback does not emit errors
        pkg_root = Path(__file__).resolve().parents[1] / "packaging"
        pam_cfg = (pkg_root / "usr/share/pam-configs/face-id-login").read_text(encoding="utf-8")
        self.assertIn("pam_exec.so quiet quiet_log /usr/lib/face-id-login/pam-face-auth", pam_cfg)
        dropin = (
            pkg_root
            / "usr/lib/systemd/system/polkit-agent-helper@.service.d/50-face-id-login.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("ProtectHome=read-only", dropin)
        self.assertIn("PrivateDevices=no", dropin)
        self.assertIn("DeviceAllow=char-video4linux rw", dropin)

        # PAM helper must immediately fail on SSH or app gate
        self.assertEqual(authenticate_pam_env({"PAM_TYPE": "auth", "PAM_USER": "linux", "PAM_SERVICE": "face-id-login-app"}), 1)
        self.assertEqual(authenticate_pam_env({"PAM_TYPE": "auth", "PAM_USER": "linux", "PAM_SERVICE": "lightdm", "PAM_RHOST": "10.0.0.5"}), 1)
        self.assertEqual(authenticate_pam_env({"PAM_TYPE": "account", "PAM_USER": "linux", "PAM_SERVICE": "lightdm"}), 1)

    def test_camera_discovery(self) -> None:
        cams = list_cameras()
        # No duplicate index=1 metadata nodes
        paths = [c.path for c in cams]
        self.assertEqual(len(paths), len(set(paths)))

    def test_frame_brightness_helpers(self) -> None:
        import numpy as np

        dark = np.zeros((10, 10, 3), dtype=np.uint8)
        bright = np.full((10, 10, 3), 120, dtype=np.uint8)
        self.assertEqual(frame_mean_brightness(dark), 0.0)
        self.assertFalse(is_frame_usable(dark))
        self.assertFalse(is_frame_usable(None))
        self.assertAlmostEqual(frame_mean_brightness(bright), 120.0, places=1)
        self.assertTrue(is_frame_usable(bright))

    def test_ir_strobe_skip_and_low_light_enhance(self) -> None:
        import numpy as np

        dark = np.zeros((32, 32, 3), dtype=np.uint8)
        lit = np.full((32, 32, 3), 40, dtype=np.uint8)
        lit[:, 16:, :] = 80

        class _FakeCap:
            def __init__(self, frames):
                self._frames = list(frames)
                self._idx = 0

            def read(self):
                frame = self._frames[self._idx % len(self._frames)]
                self._idx += 1
                return True, frame

        stream = CameraStream(preferred_device="/dev/video2")
        stream.cap = _FakeCap([dark, lit])
        stream.active_is_ir = True
        got = stream.read_bgr()
        self.assertIsNotNone(got)
        self.assertTrue(is_frame_usable(got))

        # Bright RGB frame left untouched; dim/IR frame enhanced cleanly
        bright = np.full((32, 32, 3), 140, dtype=np.uint8)
        self.assertIs(enhance_low_light(bright, force_ir=False), bright)
        enhanced = enhance_low_light(lit, force_ir=True)
        self.assertEqual(enhanced.shape, (32, 32, 3))

    def test_pose_sharpness_diversity_and_cli_helpers(self) -> None:
        import io
        from contextlib import redirect_stdout
        import numpy as np

        # Pose yaw centered vs turned
        self.assertAlmostEqual(estimate_pose_yaw((100, 100), (200, 100), (150, 130)), 0.0, places=3)
        self.assertGreater(estimate_pose_yaw((100, 100), (200, 100), (175, 130)), 0.4)
        self.assertLess(estimate_pose_yaw((100, 100), (200, 100), (125, 130)), -0.4)

        # Sharpness differentiates flat vs high-contrast texture
        flat = np.full((80, 80, 3), 100, dtype=np.uint8)
        checker = flat.copy()
        checker[::4, ::4] = 250
        self.assertLess(estimate_sharpness(flat, (10, 10, 50, 50)), 1.0)
        self.assertGreater(estimate_sharpness(checker, (10, 10, 50, 50)), 100.0)

        # Diversity helper
        v1 = normalize_vector([1.0, 0.0, 0.0])
        v2 = normalize_vector([0.999, 0.01, 0.0])
        v3 = normalize_vector([0.8, 0.6, 0.0])
        self.assertFalse(is_diverse_embedding(v2, [v1]))
        self.assertTrue(is_diverse_embedding(v3, [v1]))
        self.assertTrue(enroll_pose_hint(0, 6))
        self.assertNotEqual(enroll_pose_hint(0, 6), enroll_pose_hint(2, 6))

        # CLI settings/delete helpers + backwards-compat config without low_light_boost
        with tempfile.TemporaryDirectory() as tmp:
            store = UserStore(base_dir=Path(tmp) / "store")
            store.data_dir.mkdir(parents=True)
            store.config_path.write_text('{"threshold": 0.41}', encoding="utf-8")
            self.assertTrue(store.load_config().low_light_boost)
            p = FaceProfile.create("Desk", [[0.1, 0.2]])
            store.add_profile(p)
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(run_set_threshold(0.45, store=store), 0)
                self.assertEqual(run_set_camera("/dev/video2", store=store), 0)
                self.assertEqual(run_delete(p.id, store=store), 0)
            cfg = store.load_config()
            self.assertAlmostEqual(cfg.threshold, 0.45, places=2)
            self.assertEqual(cfg.threshold_preset, "strict")
            self.assertEqual(cfg.camera_device, "/dev/video2")
            self.assertEqual(len(store.load_profiles()), 0)

    def test_engine_yunet_2023mar_regression(self) -> None:
        import numpy as np

        models_dir = Path(__file__).resolve().parents[1] / "models"
        self.assertEqual(YUNET_MODEL_NAME, "face_detection_yunet_2023mar.onnx")
        self.assertTrue((models_dir / YUNET_MODEL_NAME).is_file())
        engine = FaceEngine(models_dir=models_dir, det_score_threshold=0.65)
        # Regression: legacy 2022mar throws cv2.error getLayerData on OpenCV 4.10+
        faces = engine.detect_faces(np.zeros((240, 320, 3), dtype=np.uint8))
        self.assertEqual(faces, [])

    def test_cli_list_smoke(self) -> None:
        import io
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp:
            store = UserStore(base_dir=Path(tmp) / "store")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = run_list(store=store)
            self.assertEqual(rc, 0)
            self.assertIn("No Face ID profiles enrolled.", buf.getvalue())

            store.add_profile(FaceProfile.create("Desk", [[0.1, 0.2]], avg_distance_cm=35.0, camera_device="/dev/video0"))
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = run_list(store=store)
            self.assertEqual(rc, 0)
            self.assertIn("Desk", buf.getvalue())
            self.assertIn("/dev/video0", buf.getvalue())


class GuiOffscreenTests(unittest.TestCase):
    def test_password_gate_and_setup_first_routing(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from face_id_login.gui import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            win = MainWindow(username="linux")
            win.store = UserStore(base_dir=Path(tmp) / "store")
            win.create_page.store = win.store
            win.profiles_page.store = win.store
            win.test_page.store = win.store
            win.settings_page.store = win.store

            # Starts on Password Gate
            self.assertEqual(win.root_stack.currentIndex(), 0)
            win.gate.password_edit.setText("")
            win.gate._attempt_unlock()
            self.assertEqual(win.root_stack.currentIndex(), 0)

            # Once unlocked with 0 profiles -> routes straight to Setup Face ID First (tab index 0)
            win._on_unlocked()
            self.assertEqual(win.root_stack.currentIndex(), 1)
            self.assertEqual(win.tab_stack.currentIndex(), 0)
            self.assertIn("Setup Your Face ID First", win.create_page.banner_title.text())

            # Cleanly deactivate camera timers
            win.create_page.deactivate()

            # Save custom threshold & distance in settings
            win.switch_tab("settings")
            self.assertEqual(win.tab_stack.currentIndex(), 3)
            win.settings_page.thresh_spin.setValue(0.47)
            win.settings_page.min_dist_spin.setValue(25.0)
            win.settings_page.max_dist_spin.setValue(75.0)
            win.settings_page.save()

            loaded = win.store.load_config()
            self.assertAlmostEqual(loaded.threshold, 0.47, places=2)
            self.assertEqual(loaded.min_distance_cm, 25.0)
            self.assertEqual(loaded.max_distance_cm, 75.0)

            # With an existing profile, unlocking routes to Manage Face IDs (tab index 1)
            win.store.add_profile(FaceProfile.create("Test", [[0.5, 0.5]], 45.0))
            win._lock_app()
            self.assertEqual(win.root_stack.currentIndex(), 0)
            win._on_unlocked()
            self.assertEqual(win.tab_stack.currentIndex(), 1)
            win.close()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
