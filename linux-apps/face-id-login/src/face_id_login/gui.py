"""PyQt6 desktop application for Face ID Login management, setup, testing, and settings."""

from __future__ import annotations

import getpass
import sys
import time
from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import (
    APP_NAME,
    MAX_DISTANCE_BOUND_CM,
    MAX_THRESHOLD,
    MIN_DISTANCE_BOUND_CM,
    MIN_THRESHOLD,
    THRESHOLD_PRESETS,
    __version__,
)
from .auth import enable_system_pam, get_pam_system_status, verify_user_password
from .camera import CameraStream, enhance_low_light, is_frame_usable, list_cameras, probe_cameras
from .config import AppConfig, FaceProfile, UserStore, resolve_user_info
from .matcher import (
    MatchDecision,
    calibrate_focal_scale,
    enroll_pose_hint,
    estimate_sharpness,
    evaluate_face_match,
    is_diverse_embedding,
)

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #161822;
    color: #e2e8f0;
    font-family: "Ubuntu", "Cantarell", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
QFrame#Card {
    background-color: #1e2230;
    border: 1px solid #2d3348;
    border-radius: 12px;
}
QFrame#SideBar {
    background-color: #12141c;
    border-right: 1px solid #272c3f;
}
QLabel#Title {
    font-size: 20px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#SectionTitle {
    font-size: 15px;
    font-weight: 700;
    color: #7dcfff;
}
QLabel#Muted {
    color: #94a3b8;
    font-size: 12px;
}
QLabel#BadgeOk {
    background-color: #14332a;
    color: #4ade80;
    border: 1px solid #22c55e;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 600;
}
QLabel#BadgeWarn {
    background-color: #362814;
    color: #fbbf24;
    border: 1px solid #f59e0b;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 600;
}
QLabel#BadgeErr {
    background-color: #3a1922;
    color: #fb7185;
    border: 1px solid #f43f5e;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 600;
}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #141722;
    color: #f1f5f9;
    border: 1px solid #333b54;
    border-radius: 8px;
    padding: 7px 10px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #7aa2f7;
}
QPushButton {
    background-color: #272d42;
    color: #e2e8f0;
    border: 1px solid #394260;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #313954;
}
QPushButton:disabled {
    background-color: #1c2030;
    color: #64748b;
    border-color: #262b3d;
}
QPushButton#Primary {
    background-color: #3b82f6;
    color: #ffffff;
    border: 1px solid #60a5fa;
}
QPushButton#Primary:hover {
    background-color: #2563eb;
}
QPushButton#Success {
    background-color: #16a34a;
    color: #ffffff;
    border: 1px solid #22c55e;
}
QPushButton#Success:hover {
    background-color: #15803d;
}
QPushButton#Danger {
    background-color: #991b1b;
    color: #fee2e2;
    border: 1px solid #ef4444;
}
QPushButton#Danger:hover {
    background-color: #b91c1c;
}
QPushButton#NavBtn {
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 8px;
    background-color: transparent;
    color: #cbd5e1;
}
QPushButton#NavBtn:hover {
    background-color: #1e2230;
}
QPushButton#NavBtn[active="true"] {
    background-color: #262d44;
    color: #7dcfff;
    border-left: 3px solid #7aa2f7;
}
QProgressBar {
    background-color: #131620;
    border: 1px solid #2d3348;
    border-radius: 7px;
    text-align: center;
    height: 18px;
}
QProgressBar::chunk {
    background-color: #38bdf8;
    border-radius: 6px;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #2d3348;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #7aa2f7;
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}
"""


def _bgr_to_qpixmap(frame_bgr: Any, max_w: int = 560, max_h: int = 400) -> QPixmap:
    import cv2

    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    bytes_per_line = ch * w
    qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg)
    return pix.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def _draw_face_overlay(
    frame_bgr: Any,
    face: Any | None,
    decision: MatchDecision | None = None,
    status_text: str = "",
) -> Any:
    import cv2

    canvas = frame_bgr.copy()
    if face is not None:
        x, y, w, h = face.bbox
        if decision is None:
            color = (255, 200, 60)  # BGR cyan-gold
        elif decision.matched:
            color = (80, 220, 100)  # green
        else:
            color = (90, 140, 255)  # amber/orange

        cv2.rectangle(canvas, (x, y), (x + w, y + h), color, 2)
        # Eye-to-eye distance guide
        re = (int(face.right_eye[0]), int(face.right_eye[1]))
        le = (int(face.left_eye[0]), int(face.left_eye[1]))
        cv2.line(canvas, re, le, (255, 220, 100), 1)
        for pt in (face.right_eye, face.left_eye, face.nose, face.right_mouth, face.left_mouth):
            cv2.circle(canvas, (int(pt[0]), int(pt[1])), 3, color, -1)

        label = f"{face.distance_cm:.0f} cm | det {face.score:.2f}"
        if decision is not None:
            label = f"score {decision.similarity:.2f} | {face.distance_cm:.0f} cm"
        cv2.rectangle(canvas, (x, max(y - 24, 0)), (x + max(w, 210), max(y, 24)), (20, 22, 34), -1)
        cv2.putText(
            canvas,
            label,
            (x + 6, max(y - 7, 17)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.52,
            color,
            1,
            cv2.LINE_AA,
        )

    if status_text:
        cv2.rectangle(canvas, (8, 8), (min(canvas.shape[1] - 8, 520), 36), (18, 20, 30), -1)
        cv2.putText(
            canvas,
            status_text,
            (16, 27),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (240, 244, 255),
            1,
            cv2.LINE_AA,
        )
    return canvas


class PasswordGateWidget(QWidget):
    """Mandatory password verification screen before entering Face ID management."""

    unlocked = pyqtSignal()

    def __init__(self, username: str) -> None:
        super().__init__()
        self.username = username
        self._failures = 0
        self._cooldown_until = 0.0

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setObjectName("Card")
        card.setFixedWidth(430)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(14)

        badge = QLabel("PASSWORD REQUIRED")
        badge.setObjectName("BadgeWarn")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(badge)

        title = QLabel(APP_NAME)
        title.setObjectName("Title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        subtitle = QLabel(
            f"Enter the Linux account password for <b>{username}</b> to create, test, "
            "modify, or delete Face ID profiles."
        )
        subtitle.setWordWrap(True)
        subtitle.setObjectName("Muted")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(subtitle)

        pw_row = QHBoxLayout()
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("Enter account password...")
        self.password_edit.returnPressed.connect(self._attempt_unlock)
        pw_row.addWidget(self.password_edit)

        self.show_btn = QPushButton("Show")
        self.show_btn.setCheckable(True)
        self.show_btn.setFixedWidth(64)
        self.show_btn.toggled.connect(self._toggle_echo)
        pw_row.addWidget(self.show_btn)
        layout.addLayout(pw_row)

        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status_label)

        self.unlock_btn = QPushButton("Unlock Face ID Manager")
        self.unlock_btn.setObjectName("Primary")
        self.unlock_btn.clicked.connect(self._attempt_unlock)
        layout.addWidget(self.unlock_btn)

        note = QLabel("Face ID cannot bypass this screen — your real password is always required.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(note)

        outer.addWidget(card)

    def _toggle_echo(self, checked: bool) -> None:
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.show_btn.setText("Hide" if checked else "Show")

    def _attempt_unlock(self) -> None:
        now = time.monotonic()
        if now < self._cooldown_until:
            wait = int(self._cooldown_until - now) + 1
            self.status_label.setText(f"<span style='color:#fb7185;'>Too many attempts. Wait {wait}s.</span>")
            return

        password = self.password_edit.text()
        ok, msg = verify_user_password(self.username, password)
        if ok:
            self.password_edit.clear()
            self._failures = 0
            self.status_label.setText("")
            self.unlocked.emit()
        else:
            self._failures += 1
            self.password_edit.clear()
            self.password_edit.setFocus()
            if self._failures >= 3:
                self._cooldown_until = time.monotonic() + 5.0
                self._failures = 0
                self.status_label.setText(
                    "<span style='color:#fb7185;'>Incorrect password 3 times. Locked for 5 seconds.</span>"
                )
            else:
                self.status_label.setText(f"<span style='color:#fb7185;'>{msg}</span>")


class CreateAndTestWidget(QWidget):
    """Setup Face ID First wizard: Step 1 scans face first, Step 2 immediately tests it."""

    profile_created = pyqtSignal(str)
    open_settings_requested = pyqtSignal()
    done_requested = pyqtSignal()

    REQUIRED_SAMPLES = 6

    def __init__(self, store: UserStore, get_engine_fn) -> None:
        super().__init__()
        self.store = store
        self.get_engine = get_engine_fn
        self.stream: CameraStream | None = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)

        self._mode = "idle"  # idle | scanning | testing
        self._captured_embeddings: list[list[float]] = []
        self._captured_distances: list[float] = []
        self._last_capture_time = 0.0
        self._sim_active = False
        self._sim_deadline = 0.0
        self._sim_matches = 0
        self._created_profile_name = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        self.banner_title = QLabel("Create Face ID — Step 1: Setup Your Face First")
        self.banner_title.setObjectName("Title")
        root.addWidget(self.banner_title)

        self.banner_sub = QLabel(
            "Look naturally at the camera and click Start Face Scan first. "
            "Once captured, you can immediately test your new Face ID right here."
        )
        self.banner_sub.setObjectName("Muted")
        self.banner_sub.setWordWrap(True)
        root.addWidget(self.banner_sub)

        body = QHBoxLayout()
        body.setSpacing(16)

        # Left: Camera preview card
        cam_card = QFrame()
        cam_card.setObjectName("Card")
        cam_layout = QVBoxLayout(cam_card)
        cam_layout.setContentsMargins(14, 14, 14, 14)
        cam_layout.setSpacing(10)

        self.preview_label = QLabel("Camera preview will start here")
        self.preview_label.setMinimumSize(480, 340)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setStyleSheet("background-color:#0f111a; border-radius:8px; color:#64748b;")
        cam_layout.addWidget(self.preview_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, self.REQUIRED_SAMPLES)
        self.progress.setValue(0)
        self.progress.setFormat("Samples: %v / %m")
        cam_layout.addWidget(self.progress)

        body.addWidget(cam_card, 3)

        # Right: Step controls
        ctrl_card = QFrame()
        ctrl_card.setObjectName("Card")
        ctrl_layout = QVBoxLayout(ctrl_card)
        ctrl_layout.setContentsMargins(18, 18, 18, 18)
        ctrl_layout.setSpacing(12)

        self.step_badge = QLabel("STEP 1 OF 2: CAPTURE FACE")
        self.step_badge.setObjectName("BadgeWarn")
        ctrl_layout.addWidget(self.step_badge)

        self.name_label = QLabel("Face ID Name (optional)")
        self.name_edit = QLineEdit("My Face ID")
        ctrl_layout.addWidget(self.name_label)
        ctrl_layout.addWidget(self.name_edit)

        self.live_distance_label = QLabel("Distance from camera: -- cm")
        self.live_score_label = QLabel("Live match score: --")
        self.live_status_label = QLabel("Position your face inside the frame.")
        self.live_status_label.setWordWrap(True)
        ctrl_layout.addWidget(self.live_distance_label)
        ctrl_layout.addWidget(self.live_score_label)
        ctrl_layout.addWidget(self.live_status_label)

        self.start_scan_btn = QPushButton("Start Face Setup Scan")
        self.start_scan_btn.setObjectName("Primary")
        self.start_scan_btn.clicked.connect(self.start_scan)
        ctrl_layout.addWidget(self.start_scan_btn)

        self.sim_test_btn = QPushButton("Run Login Unlock Simulation")
        self.sim_test_btn.setObjectName("Success")
        self.sim_test_btn.clicked.connect(self._start_simulation)
        self.sim_test_btn.hide()
        ctrl_layout.addWidget(self.sim_test_btn)

        self.rescan_btn = QPushButton("Scan Another / Retake")
        self.rescan_btn.clicked.connect(self.reset_to_setup)
        self.rescan_btn.hide()
        ctrl_layout.addWidget(self.rescan_btn)

        self.tune_btn = QPushButton("Adjust Threshold & Distance")
        self.tune_btn.clicked.connect(self.open_settings_requested.emit)
        self.tune_btn.hide()
        ctrl_layout.addWidget(self.tune_btn)

        self.done_btn = QPushButton("View Saved Face IDs")
        self.done_btn.clicked.connect(self.done_requested.emit)
        self.done_btn.hide()
        ctrl_layout.addWidget(self.done_btn)

        ctrl_layout.addStretch(1)
        body.addWidget(ctrl_card, 2)
        root.addLayout(body)

    def activate(self, first_time: bool = False) -> None:
        self.reset_to_setup(first_time=first_time)
        self._start_camera()

    def deactivate(self) -> None:
        self.timer.stop()
        self._mode = "idle"
        self._sim_active = False
        if self.stream is not None:
            self.stream.close()
            self.stream = None

    def reset_to_setup(self, first_time: bool = False) -> None:
        existing_count = len(self.store.load_profiles())
        default_name = "My Face ID" if existing_count == 0 else f"Face ID #{existing_count + 1}"
        self.name_edit.setText(default_name)
        self._mode = "idle"
        self._sim_active = False
        self._captured_embeddings = []
        self._captured_distances = []
        self.progress.setRange(0, self.REQUIRED_SAMPLES)
        self.progress.setValue(0)
        self.progress.setFormat("Samples: %v / %m")
        if first_time:
            self.banner_title.setText("Welcome! Step 1: Setup Your Face ID First")
            self.banner_sub.setText(
                "No Face ID is set up yet. Scan your face first below, then test it immediately "
                "and customize your threshold & distance."
            )
        else:
            self.banner_title.setText("Create New Face ID — Step 1: Setup Face First")
            self.banner_sub.setText(
                "Scan your face first below. Immediately after capture completes, you can test "
                "how well your new Face ID unlocks."
            )
        self.step_badge.setText("STEP 1 OF 2: CAPTURE FACE")
        self.step_badge.setObjectName("BadgeWarn")
        self.step_badge.style().polish(self.step_badge)
        self.name_label.show()
        self.name_edit.show()
        self.start_scan_btn.show()
        self.start_scan_btn.setEnabled(True)
        self.sim_test_btn.hide()
        self.rescan_btn.hide()
        self.tune_btn.hide()
        self.done_btn.hide()
        self.live_score_label.setText("Live match score: --")
        self.live_status_label.setText("Center your face in the camera and press 'Start Face Setup Scan'.")

    def _start_camera(self) -> None:
        engine, err = self.get_engine()
        if engine is None:
            self.preview_label.setText(f"Face engine unavailable:\n{err}")
            self.start_scan_btn.setEnabled(False)
            return
        cfg = self.store.load_config()
        if self.stream is not None:
            self.stream.close()
        self.stream = CameraStream(preferred_device=cfg.camera_device)
        ok, info = self.stream.open()
        if not ok:
            self.preview_label.setText(f"Camera error:\n{info}")
            self.start_scan_btn.setEnabled(False)
            return
        self.start_scan_btn.setEnabled(True)
        active = self.stream.active_device or cfg.camera_device
        self.live_status_label.setText(
            f"Camera active ({active}). Center your face and press 'Start Face Setup Scan'."
        )
        self.timer.start(40)

    def start_scan(self) -> None:
        if self.stream is None or self.stream.cap is None:
            self._start_camera()
            if self.stream is None or self.stream.cap is None:
                return
        self._captured_embeddings = []
        self._captured_distances = []
        self._last_capture_time = 0.0
        self._mode = "scanning"
        self.start_scan_btn.setEnabled(False)
        self.progress.setValue(0)
        self.live_status_label.setText("Scanning... hold steady and slightly vary your head angle.")

    def _finish_scan(self) -> None:
        self._mode = "testing"
        cfg = self.store.load_config()
        avg_dist = sum(self._captured_distances) / max(len(self._captured_distances), 1)
        profile = FaceProfile.create(
            name=self.name_edit.text(),
            embeddings=self._captured_embeddings,
            avg_distance_cm=avg_dist,
            camera_device=self.stream.active_device if self.stream and self.stream.active_device else cfg.camera_device,
        )
        self.store.add_profile(profile)
        self._created_profile_name = profile.name
        self.profile_created.emit(profile.id)

        self.banner_title.setText(f"Step 2: Test Your New Face ID ('{profile.name}')")
        self.banner_sub.setText(
            "Your new Face ID is saved! Look at the camera below to see live similarity and distance "
            "matching, or run a full login unlock simulation."
        )
        self.step_badge.setText("STEP 2 OF 2: TEST NEW FACE ID")
        self.step_badge.setObjectName("BadgeOk")
        self.step_badge.style().polish(self.step_badge)

        self.name_label.hide()
        self.name_edit.hide()
        self.start_scan_btn.hide()
        self.sim_test_btn.show()
        self.rescan_btn.show()
        self.tune_btn.show()
        self.done_btn.show()
        self.live_status_label.setText("Live testing active! Look at the camera to verify match & distance.")

    def _start_simulation(self) -> None:
        cfg = self.store.load_config()
        self._sim_active = True
        self._sim_matches = 0
        self._sim_deadline = time.monotonic() + float(cfg.auth_timeout_sec)
        self.sim_test_btn.setEnabled(False)
        self.live_status_label.setText(
            f"Simulating PAM login ({cfg.auth_timeout_sec:.1f}s timeout, {cfg.required_matches} frames)..."
        )

    def _on_tick(self) -> None:
        if self.stream is None:
            return
        frame = self.stream.read_bgr()
        if frame is None:
            return
        if not is_frame_usable(frame):
            self.live_status_label.setText(
                "<span style='color:#fbbf24;'>Waiting for a lit camera frame (check lighting / shutter)...</span>"
            )
            return
        engine, _ = self.get_engine()
        if engine is None:
            return

        cfg = self.store.load_config()
        if cfg.low_light_boost:
            frame = enhance_low_light(frame, force_ir=self.stream.active_is_ir)
        try:
            face = engine.detect_primary_face(
                frame,
                hfov_deg=cfg.camera_hfov_deg,
                focal_scale=cfg.focal_scale,
            )
        except Exception as exc:
            self.timer.stop()
            self._mode = "idle"
            self._sim_active = False
            self.preview_label.setText(f"Face detection error:\n{exc}")
            self.live_status_label.setText(f"<span style='color:#fb7185;'>Detection failed: {exc}</span>")
            self.start_scan_btn.setEnabled(False)
            return

        decision: MatchDecision | None = None
        overlay_text = ""

        if face is not None:
            self.live_distance_label.setText(
                f"Distance from camera: <b>{face.distance_cm:.1f} cm</b> "
                f"(allowed: {cfg.min_distance_cm:.0f}–{cfg.max_distance_cm:.0f} cm)"
            )
            if self._mode == "scanning":
                now = time.monotonic()
                hint = enroll_pose_hint(len(self._captured_embeddings), self.REQUIRED_SAMPLES)
                overlay_text = f"{len(self._captured_embeddings)}/{self.REQUIRED_SAMPLES}: {hint}"
                self.live_status_label.setText(f"<b>{hint}</b>")
                if face.score >= 0.72 and (now - self._last_capture_time) >= 0.30:
                    sharpness = estimate_sharpness(frame, face.bbox)
                    if sharpness >= 18.0 or (now - self._last_capture_time) >= 1.2:
                        try:
                            emb = engine.extract_embedding(frame, face)
                        except Exception as exc:
                            self.live_status_label.setText(
                                f"<span style='color:#fb7185;'>Embedding error: {exc}</span>"
                            )
                            return
                        if is_diverse_embedding(emb, self._captured_embeddings) or (now - self._last_capture_time) >= 1.2:
                            self._captured_embeddings.append(emb)
                            self._captured_distances.append(face.distance_cm)
                            self._last_capture_time = now
                            self.progress.setValue(len(self._captured_embeddings))
                            if len(self._captured_embeddings) >= self.REQUIRED_SAMPLES:
                                self._finish_scan()
                                return
            elif self._mode == "testing":
                try:
                    emb = engine.extract_embedding(frame, face)
                except Exception as exc:
                    self.live_status_label.setText(
                        f"<span style='color:#fb7185;'>Embedding error: {exc}</span>"
                    )
                    return
                profiles = [p for p in self.store.load_profiles() if p.enabled]
                decision = evaluate_face_match(
                    candidate_embedding=emb,
                    distance_cm=face.distance_cm,
                    profiles=profiles,
                    threshold=cfg.threshold,
                    distance_enabled=cfg.distance_enabled,
                    min_distance_cm=cfg.min_distance_cm,
                    max_distance_cm=cfg.max_distance_cm,
                )
                self.live_score_label.setText(
                    f"Similarity: <b>{decision.similarity:.3f}</b> (threshold: {cfg.threshold:.2f})"
                )
                overlay_text = "MATCHED — UNLOCK" if decision.matched else decision.reason

                if self._sim_active:
                    if decision.matched:
                        self._sim_matches += 1
                        if self._sim_matches >= cfg.required_matches:
                            self._sim_active = False
                            self.sim_test_btn.setEnabled(True)
                            self.live_status_label.setText(
                                f"<span style='color:#4ade80;'><b>LOGIN TEST PASSED!</b> "
                                f"Matched '{decision.profile_name}' ({decision.similarity:.2f} >= {cfg.threshold:.2f}, "
                                f"{decision.distance_cm:.0f} cm).</span>"
                            )
                    else:
                        self._sim_matches = 0
                else:
                    color = "#4ade80" if decision.matched else "#fbbf24"
                    self.live_status_label.setText(f"<span style='color:{color};'>{decision.reason}</span>")
        else:
            self.live_distance_label.setText("Distance from camera: <b>No face detected</b>")
            if self._mode == "scanning":
                overlay_text = "Look directly at the camera..."
            elif self._mode == "testing":
                self.live_score_label.setText("Similarity: --")
                if self._sim_active:
                    self._sim_matches = 0

        if self._sim_active and time.monotonic() >= self._sim_deadline:
            self._sim_active = False
            self.sim_test_btn.setEnabled(True)
            self.live_status_label.setText(
                "<span style='color:#fb7185;'><b>LOGIN TEST TIMED OUT</b> — would fall back to password. "
                "Try adjusting distance or threshold.</span>"
            )

        drawn = _draw_face_overlay(frame, face, decision=decision, status_text=overlay_text)
        self.preview_label.setPixmap(_bgr_to_qpixmap(drawn, 540, 360))


class ProfilesManageWidget(QWidget):
    """Manage saved Face IDs: create new, enable/disable, test, or delete."""

    create_requested = pyqtSignal()
    test_requested = pyqtSignal()

    def __init__(self, store: UserStore) -> None:
        super().__init__()
        self.store = store

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        top = QHBoxLayout()
        header = QVBoxLayout()
        title = QLabel("Your Face IDs")
        title.setObjectName("Title")
        sub = QLabel("Create new Face IDs, toggle active profiles, test matching, or delete existing ones.")
        sub.setObjectName("Muted")
        header.addWidget(title)
        header.addWidget(sub)
        top.addLayout(header)
        top.addStretch(1)

        create_btn = QPushButton("+ Create New Face ID")
        create_btn.setObjectName("Primary")
        create_btn.clicked.connect(self.create_requested.emit)
        top.addWidget(create_btn)
        root.addLayout(top)

        self.pam_banner = QLabel("")
        self.pam_banner.setWordWrap(True)
        root.addWidget(self.pam_banner)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_container = QWidget()
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setSpacing(10)
        self.list_layout.addStretch(1)
        scroll.setWidget(self.list_container)
        root.addWidget(scroll)

    def refresh(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        pam_status = get_pam_system_status()
        if pam_status.fully_active:
            self.pam_banner.setText("System PAM Face ID login is ACTIVE (LightDM, Lock Screen, sudo, Polkit).")
            self.pam_banner.setObjectName("BadgeOk")
        else:
            self.pam_banner.setText(
                "System PAM integration is not installed/enabled yet. Build & install the local .deb "
                "or enable PAM in Settings."
            )
            self.pam_banner.setObjectName("BadgeWarn")
        self.pam_banner.style().polish(self.pam_banner)

        profiles = self.store.load_profiles()
        if not profiles:
            empty = QFrame()
            empty.setObjectName("Card")
            el = QVBoxLayout(empty)
            el.setContentsMargins(24, 24, 24, 24)
            el.setSpacing(10)
            lbl = QLabel("No Face IDs created yet.")
            lbl.setObjectName("SectionTitle")
            msg = QLabel("Click '+ Create New Face ID' to set up your Face ID first, then test it.")
            msg.setObjectName("Muted")
            btn = QPushButton("Setup Face ID First")
            btn.setObjectName("Primary")
            btn.clicked.connect(self.create_requested.emit)
            el.addWidget(lbl)
            el.addWidget(msg)
            el.addWidget(btn, alignment=Qt.AlignmentFlag.AlignLeft)
            self.list_layout.addWidget(empty)
        else:
            for prof in profiles:
                self.list_layout.addWidget(self._build_card(prof))
        self.list_layout.addStretch(1)

    def _build_card(self, prof: FaceProfile) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        row = QHBoxLayout(card)
        row.setContentsMargins(16, 14, 16, 14)
        row.setSpacing(12)

        info = QVBoxLayout()
        name_lbl = QLabel(prof.name)
        name_lbl.setStyleSheet("font-size:15px; font-weight:700; color:#f8fafc;")
        meta_lbl = QLabel(
            f"Created: {prof.created_at or 'Unknown'}  |  "
            f"Samples: {prof.sample_count}  |  "
            f"Camera: {prof.camera_device}  |  "
            f"Avg Setup Distance: {prof.avg_distance_cm:.0f} cm"
        )
        meta_lbl.setObjectName("Muted")
        info.addWidget(name_lbl)
        info.addWidget(meta_lbl)
        row.addLayout(info, 1)

        enabled_chk = QCheckBox("Active")
        enabled_chk.setChecked(prof.enabled)
        enabled_chk.toggled.connect(lambda checked, pid=prof.id: self._on_toggle(pid, checked))
        row.addWidget(enabled_chk)

        test_btn = QPushButton("Test")
        test_btn.setObjectName("Success")
        test_btn.clicked.connect(self.test_requested.emit)
        row.addWidget(test_btn)

        del_btn = QPushButton("Delete")
        del_btn.setObjectName("Danger")
        del_btn.clicked.connect(lambda _=False, p=prof: self._on_delete(p))
        row.addWidget(del_btn)
        return card

    def _on_toggle(self, profile_id: str, checked: bool) -> None:
        self.store.set_profile_enabled(profile_id, checked)

    def _on_delete(self, prof: FaceProfile) -> None:
        reply = QMessageBox.question(
            self,
            "Delete Face ID",
            f"Delete Face ID '{prof.name}'?\n\nYou can still unlock Linux with your password.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.store.delete_profile(prof.id)
            self.refresh()


class TestFaceWidget(QWidget):
    """Dedicated live Face ID testing view with similarity gauge, distance check, and PAM simulation."""

    def __init__(self, store: UserStore, get_engine_fn) -> None:
        super().__init__()
        self.store = store
        self.get_engine = get_engine_fn
        self.stream: CameraStream | None = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)

        self._sim_active = False
        self._sim_deadline = 0.0
        self._sim_matches = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        title = QLabel("Test Face ID")
        title.setObjectName("Title")
        sub = QLabel(
            "Verify your Face ID in real time against your configured similarity threshold and "
            "camera distance range."
        )
        sub.setObjectName("Muted")
        root.addWidget(title)
        root.addWidget(sub)

        body = QHBoxLayout()
        body.setSpacing(16)

        cam_card = QFrame()
        cam_card.setObjectName("Card")
        cl = QVBoxLayout(cam_card)
        cl.setContentsMargins(14, 14, 14, 14)
        self.preview_label = QLabel("Opening camera...")
        self.preview_label.setMinimumSize(480, 350)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setStyleSheet("background-color:#0f111a; border-radius:8px; color:#64748b;")
        cl.addWidget(self.preview_label)
        body.addWidget(cam_card, 3)

        metrics = QFrame()
        metrics.setObjectName("Card")
        ml = QVBoxLayout(metrics)
        ml.setContentsMargins(18, 18, 18, 18)
        ml.setSpacing(12)

        self.result_badge = QLabel("WAITING FOR FACE")
        self.result_badge.setObjectName("BadgeWarn")
        self.result_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ml.addWidget(self.result_badge)

        self.score_label = QLabel("Match Score: --")
        self.score_bar = QProgressBar()
        self.score_bar.setRange(0, 100)
        self.score_bar.setValue(0)
        self.score_bar.setFormat("%v%")
        ml.addWidget(self.score_label)
        ml.addWidget(self.score_bar)

        self.dist_label = QLabel("Distance from Camera: -- cm")
        self.dist_rule_label = QLabel("Allowed Distance: --")
        self.dist_rule_label.setObjectName("Muted")
        ml.addWidget(self.dist_label)
        ml.addWidget(self.dist_rule_label)

        self.reason_label = QLabel("Position your face in front of the camera.")
        self.reason_label.setWordWrap(True)
        ml.addWidget(self.reason_label)

        self.sim_btn = QPushButton("Simulate Login Unlock")
        self.sim_btn.setObjectName("Primary")
        self.sim_btn.clicked.connect(self._start_simulation)
        ml.addWidget(self.sim_btn)

        self.sim_status = QLabel("")
        self.sim_status.setWordWrap(True)
        ml.addWidget(self.sim_status)
        ml.addStretch(1)

        body.addWidget(metrics, 2)
        root.addLayout(body)

    def activate(self) -> None:
        self._sim_active = False
        self.sim_status.setText("")
        engine, err = self.get_engine()
        if engine is None:
            self.preview_label.setText(f"Face engine unavailable:\n{err}")
            self.sim_btn.setEnabled(False)
            return
        cfg = self.store.load_config()
        if self.stream is not None:
            self.stream.close()
        self.stream = CameraStream(preferred_device=cfg.camera_device)
        ok, info = self.stream.open()
        if not ok:
            self.preview_label.setText(f"Camera error:\n{info}")
            self.sim_btn.setEnabled(False)
            return
        self.sim_btn.setEnabled(True)
        self.timer.start(40)

    def deactivate(self) -> None:
        self.timer.stop()
        self._sim_active = False
        if self.stream is not None:
            self.stream.close()
            self.stream = None

    def _start_simulation(self) -> None:
        profiles = [p for p in self.store.load_profiles() if p.enabled]
        if not profiles:
            self.sim_status.setText("<span style='color:#fbbf24;'>No active Face IDs to test. Create one first!</span>")
            return
        cfg = self.store.load_config()
        self._sim_active = True
        self._sim_matches = 0
        self._sim_deadline = time.monotonic() + float(cfg.auth_timeout_sec)
        self.sim_btn.setEnabled(False)
        self.sim_status.setText(
            f"Testing PAM rules ({cfg.auth_timeout_sec:.1f}s timeout, {cfg.required_matches} frames)..."
        )

    def _on_tick(self) -> None:
        if self.stream is None:
            return
        frame = self.stream.read_bgr()
        if frame is None:
            return
        engine, _ = self.get_engine()
        if engine is None:
            return

        cfg = self.store.load_config()
        if not is_frame_usable(frame):
            self.reason_label.setText("Waiting for a lit camera frame...")
            return
        if cfg.low_light_boost:
            frame = enhance_low_light(frame, force_ir=self.stream.active_is_ir)
        profiles = [p for p in self.store.load_profiles() if p.enabled]
        cam_kind = "IR" if self.stream.active_is_ir else "RGB"
        self.dist_rule_label.setText(
            f"Camera: {self.stream.active_device} ({cam_kind}) | "
            f"Allowed Distance: {cfg.min_distance_cm:.0f}–{cfg.max_distance_cm:.0f} cm "
            f"({'Enabled' if cfg.distance_enabled else 'Disabled'})"
        )

        try:
            face = engine.detect_primary_face(
                frame,
                hfov_deg=cfg.camera_hfov_deg,
                focal_scale=cfg.focal_scale,
            )
        except Exception as exc:
            self.timer.stop()
            self._sim_active = False
            self.preview_label.setText(f"Face detection error:\n{exc}")
            self.reason_label.setText(f"Detection failed: {exc}")
            self.sim_btn.setEnabled(False)
            return

        decision: MatchDecision | None = None
        if face is not None:
            self.dist_label.setText(f"Distance from Camera: <b>{face.distance_cm:.1f} cm</b>")
            if profiles:
                try:
                    emb = engine.extract_embedding(frame, face)
                except Exception as exc:
                    self.reason_label.setText(f"Embedding error: {exc}")
                    return
                decision = evaluate_face_match(
                    candidate_embedding=emb,
                    distance_cm=face.distance_cm,
                    profiles=profiles,
                    threshold=cfg.threshold,
                    distance_enabled=cfg.distance_enabled,
                    min_distance_cm=cfg.min_distance_cm,
                    max_distance_cm=cfg.max_distance_cm,
                )
                self.score_label.setText(
                    f"Match Score: <b>{decision.similarity:.3f}</b> (threshold: {cfg.threshold:.2f})"
                )
                self.score_bar.setValue(int(max(0.0, min(decision.similarity, 1.0)) * 100))
                self.reason_label.setText(decision.reason)
                if decision.matched:
                    self.result_badge.setText("MATCHED — WOULD UNLOCK")
                    self.result_badge.setObjectName("BadgeOk")
                else:
                    self.result_badge.setText("NO UNLOCK")
                    self.result_badge.setObjectName("BadgeErr")
                self.result_badge.style().polish(self.result_badge)

                if self._sim_active:
                    if decision.matched:
                        self._sim_matches += 1
                        if self._sim_matches >= cfg.required_matches:
                            self._sim_active = False
                            self.sim_btn.setEnabled(True)
                            self.sim_status.setText(
                                f"<span style='color:#4ade80;'><b>SIMULATION PASSED!</b> "
                                f"Unlocked via '{decision.profile_name}'.</span>"
                            )
                    else:
                        self._sim_matches = 0
            else:
                self.score_label.setText("Match Score: -- (no active Face ID)")
                self.result_badge.setText("NO FACE ID SAVED")
                self.result_badge.setObjectName("BadgeWarn")
                self.result_badge.style().polish(self.result_badge)
                self.reason_label.setText("Create a Face ID first to test matching.")
        else:
            self.dist_label.setText("Distance from Camera: <b>No face detected</b>")
            self.score_label.setText("Match Score: --")
            self.score_bar.setValue(0)
            self.result_badge.setText("NO FACE DETECTED")
            self.result_badge.setObjectName("BadgeWarn")
            self.result_badge.style().polish(self.result_badge)
            if self._sim_active:
                self._sim_matches = 0

        if self._sim_active and time.monotonic() >= self._sim_deadline:
            self._sim_active = False
            self.sim_btn.setEnabled(True)
            self.sim_status.setText(
                "<span style='color:#fb7185;'><b>SIMULATION TIMED OUT</b> — PAM would fall back to password.</span>"
            )

        drawn = _draw_face_overlay(frame, face, decision=decision)
        self.preview_label.setPixmap(_bgr_to_qpixmap(drawn, 540, 360))


class SettingsWidget(QWidget):
    """Threshold presets/manual input, camera distance bounds & calibration, and PAM toggles."""

    def __init__(self, store: UserStore, get_engine_fn) -> None:
        super().__init__()
        self.store = store
        self.get_engine = get_engine_fn
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        title = QLabel("Threshold, Distance & System Login Settings")
        title.setObjectName("Title")
        layout.addWidget(title)

        # 1. Match Threshold Card
        thresh_card = QFrame()
        thresh_card.setObjectName("Card")
        tl = QVBoxLayout(thresh_card)
        tl.setContentsMargins(18, 16, 18, 16)
        tl.setSpacing(10)

        t_hdr = QLabel("Face Match Threshold (Recommended or Custom Input)")
        t_hdr.setObjectName("SectionTitle")
        tl.addWidget(t_hdr)

        preset_row = QHBoxLayout()
        self.preset_group = QButtonGroup(self)
        self.preset_radios: dict[str, QRadioButton] = {}
        for key in ("lenient", "recommended", "strict"):
            info = THRESHOLD_PRESETS[key]
            rb = QRadioButton(info["label"])
            rb.clicked.connect(lambda _=False, k=key: self._apply_preset(k))
            self.preset_group.addButton(rb)
            self.preset_radios[key] = rb
            preset_row.addWidget(rb)
        self.custom_radio = QRadioButton("Custom")
        self.preset_group.addButton(self.custom_radio)
        preset_row.addWidget(self.custom_radio)
        preset_row.addStretch(1)
        tl.addLayout(preset_row)

        input_row = QHBoxLayout()
        input_row.addWidget(QLabel("Exact Threshold:"))
        self.thresh_slider = QSlider(Qt.Orientation.Horizontal)
        self.thresh_slider.setRange(int(MIN_THRESHOLD * 100), int(MAX_THRESHOLD * 100))
        self.thresh_slider.valueChanged.connect(self._on_slider_changed)
        input_row.addWidget(self.thresh_slider, 1)

        self.thresh_spin = QDoubleSpinBox()
        self.thresh_spin.setRange(MIN_THRESHOLD, MAX_THRESHOLD)
        self.thresh_spin.setSingleStep(0.01)
        self.thresh_spin.setDecimals(2)
        self.thresh_spin.valueChanged.connect(self._on_spin_changed)
        input_row.addWidget(self.thresh_spin)
        tl.addLayout(input_row)

        self.thresh_desc = QLabel("")
        self.thresh_desc.setObjectName("Muted")
        self.thresh_desc.setWordWrap(True)
        tl.addWidget(self.thresh_desc)
        layout.addWidget(thresh_card)

        # 2. Distance from Camera Card
        dist_card = QFrame()
        dist_card.setObjectName("Card")
        dl = QVBoxLayout(dist_card)
        dl.setContentsMargins(18, 16, 18, 16)
        dl.setSpacing(10)

        d_hdr = QLabel("Distance from Camera Matching")
        d_hdr.setObjectName("SectionTitle")
        dl.addWidget(d_hdr)

        self.dist_enabled_chk = QCheckBox("Only unlock when face is within allowed distance range (cm)")
        dl.addWidget(self.dist_enabled_chk)

        d_grid = QGridLayout()
        d_grid.addWidget(QLabel("Minimum Distance (cm):"), 0, 0)
        self.min_dist_spin = QDoubleSpinBox()
        self.min_dist_spin.setRange(MIN_DISTANCE_BOUND_CM, MAX_DISTANCE_BOUND_CM)
        self.min_dist_spin.setSingleStep(5.0)
        self.min_dist_spin.setDecimals(0)
        self.min_dist_spin.setSuffix(" cm")
        d_grid.addWidget(self.min_dist_spin, 0, 1)

        d_grid.addWidget(QLabel("Maximum Distance (cm):"), 1, 0)
        self.max_dist_spin = QDoubleSpinBox()
        self.max_dist_spin.setRange(MIN_DISTANCE_BOUND_CM, MAX_DISTANCE_BOUND_CM)
        self.max_dist_spin.setSingleStep(5.0)
        self.max_dist_spin.setDecimals(0)
        self.max_dist_spin.setSuffix(" cm")
        d_grid.addWidget(self.max_dist_spin, 1, 1)
        dl.addLayout(d_grid)

        cal_row = QHBoxLayout()
        cal_row.addWidget(QLabel("Calibrate at known distance:"))
        self.cal_dist_spin = QDoubleSpinBox()
        self.cal_dist_spin.setRange(15.0, 200.0)
        self.cal_dist_spin.setValue(50.0)
        self.cal_dist_spin.setDecimals(0)
        self.cal_dist_spin.setSuffix(" cm")
        cal_row.addWidget(self.cal_dist_spin)

        self.cal_btn = QPushButton("Calibrate From Camera")
        self.cal_btn.clicked.connect(self._calibrate_distance)
        cal_row.addWidget(self.cal_btn)

        self.reset_cal_btn = QPushButton("Reset Lens Scale")
        self.reset_cal_btn.clicked.connect(self._reset_calibration)
        cal_row.addWidget(self.reset_cal_btn)
        cal_row.addStretch(1)
        dl.addLayout(cal_row)

        self.cal_status = QLabel("Lens scale: 1.0000")
        self.cal_status.setObjectName("Muted")
        dl.addWidget(self.cal_status)
        layout.addWidget(dist_card)

        # 3. Camera & PAM Login Card
        pam_card = QFrame()
        pam_card.setObjectName("Card")
        pl = QVBoxLayout(pam_card)
        pl.setContentsMargins(18, 16, 18, 16)
        pl.setSpacing(10)

        p_hdr = QLabel("Camera & Linux Login Integration")
        p_hdr.setObjectName("SectionTitle")
        pl.addWidget(p_hdr)

        cam_row = QHBoxLayout()
        cam_row.addWidget(QLabel("Camera Device:"))
        self.cam_combo = QComboBox()
        cam_row.addWidget(self.cam_combo, 1)
        self.probe_btn = QPushButton("Probe Cameras")
        self.probe_btn.clicked.connect(self._probe_cameras)
        cam_row.addWidget(self.probe_btn)
        pl.addLayout(cam_row)

        self.low_light_chk = QCheckBox("Enable low-light & IR contrast boost (CLAHE)")
        pl.addWidget(self.low_light_chk)

        self.cam_probe_label = QLabel("")
        self.cam_probe_label.setObjectName("Muted")
        self.cam_probe_label.setWordWrap(True)
        pl.addWidget(self.cam_probe_label)

        timing_row = QHBoxLayout()
        timing_row.addWidget(QLabel("Login Scan Timeout:"))
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(1.0, 15.0)
        self.timeout_spin.setSingleStep(0.5)
        self.timeout_spin.setDecimals(1)
        self.timeout_spin.setSuffix(" s")
        timing_row.addWidget(self.timeout_spin)

        timing_row.addWidget(QLabel("Required Confirm Frames:"))
        self.frames_spin = QSpinBox()
        self.frames_spin.setRange(1, 5)
        timing_row.addWidget(self.frames_spin)
        timing_row.addStretch(1)
        pl.addLayout(timing_row)

        self.master_enable_chk = QCheckBox("Enable Face ID authentication for Linux login & unlock")
        pl.addWidget(self.master_enable_chk)

        svc_row = QHBoxLayout()
        self.svc_checks = {
            "login": QCheckBox("Desktop Login (LightDM)"),
            "screensaver": QCheckBox("Lock Screen (Cinnamon)"),
            "sudo": QCheckBox("Terminal sudo"),
            "polkit": QCheckBox("Admin Prompts (Polkit)"),
        }
        for chk in self.svc_checks.values():
            svc_row.addWidget(chk)
        svc_row.addStretch(1)
        pl.addLayout(svc_row)

        sys_row = QHBoxLayout()
        self.sys_pam_label = QLabel("")
        self.enable_pam_btn = QPushButton("Activate System PAM")
        self.enable_pam_btn.clicked.connect(self._activate_system_pam)
        sys_row.addWidget(self.sys_pam_label, 1)
        sys_row.addWidget(self.enable_pam_btn)
        pl.addLayout(sys_row)

        layout.addWidget(pam_card)

        # Save bar
        save_row = QHBoxLayout()
        self.save_status = QLabel("")
        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("Primary")
        save_btn.clicked.connect(self.save)
        save_row.addWidget(self.save_status, 1)
        save_row.addWidget(save_btn)
        layout.addLayout(save_row)
        layout.addStretch(1)

        scroll.setWidget(container)
        outer.addWidget(scroll)
        self._focal_scale = 1.0

    def load(self) -> None:
        self._loading = True
        cfg = self.store.load_config()
        self._focal_scale = cfg.focal_scale

        self.thresh_spin.setValue(cfg.threshold)
        self.thresh_slider.setValue(int(round(cfg.threshold * 100)))
        self._sync_preset_radio(cfg.threshold)

        self.dist_enabled_chk.setChecked(cfg.distance_enabled)
        self.min_dist_spin.setValue(cfg.min_distance_cm)
        self.max_dist_spin.setValue(cfg.max_distance_cm)
        self.cal_status.setText(f"Current lens calibration scale: {cfg.focal_scale:.4f}")

        self.cam_combo.clear()
        self.cam_combo.addItem("Auto-detect (RGB preferred, IR fallback)", "auto")
        for cam in list_cameras():
            self.cam_combo.addItem(cam.label, cam.path)
        idx = self.cam_combo.findData(cfg.camera_device)
        if idx >= 0:
            self.cam_combo.setCurrentIndex(idx)
        self.low_light_chk.setChecked(cfg.low_light_boost)
        self.cam_probe_label.setText("")

        self.timeout_spin.setValue(cfg.auth_timeout_sec)
        self.frames_spin.setValue(cfg.required_matches)
        self.master_enable_chk.setChecked(cfg.enabled)
        for key, chk in self.svc_checks.items():
            chk.setChecked(bool(cfg.services.get(key, True)))

        pam_st = get_pam_system_status()
        if pam_st.fully_active:
            self.sys_pam_label.setText("System PAM status: Active in /etc/pam.d/common-auth")
            self.sys_pam_label.setObjectName("BadgeOk")
            self.enable_pam_btn.setEnabled(False)
        else:
            self.sys_pam_label.setText("System PAM status: Inactive (install .deb or click Activate)")
            self.sys_pam_label.setObjectName("BadgeWarn")
            self.enable_pam_btn.setEnabled(pam_st.pam_config_installed)
        self.sys_pam_label.style().polish(self.sys_pam_label)
        self.save_status.setText("")
        self._loading = False

    def _sync_preset_radio(self, val: float) -> None:
        matched_key = None
        for key, info in THRESHOLD_PRESETS.items():
            if abs(val - info["value"]) < 0.005:
                matched_key = key
                self.preset_radios[key].setChecked(True)
                self.thresh_desc.setText(info["description"])
                break
        if matched_key is None:
            self.custom_radio.setChecked(True)
            self.thresh_desc.setText(
                f"Custom threshold ({val:.2f}): higher = stricter security, lower = easier match."
            )

    def _apply_preset(self, key: str) -> None:
        val = THRESHOLD_PRESETS[key]["value"]
        self._loading = True
        self.thresh_spin.setValue(val)
        self.thresh_slider.setValue(int(round(val * 100)))
        self.thresh_desc.setText(THRESHOLD_PRESETS[key]["description"])
        self._loading = False

    def _on_slider_changed(self, raw: int) -> None:
        if self._loading:
            return
        val = round(raw / 100.0, 2)
        self._loading = True
        self.thresh_spin.setValue(val)
        self._sync_preset_radio(val)
        self._loading = False

    def _on_spin_changed(self, val: float) -> None:
        if self._loading:
            return
        self._loading = True
        self.thresh_slider.setValue(int(round(val * 100)))
        self._sync_preset_radio(val)
        self._loading = False

    def _probe_cameras(self) -> None:
        results = probe_cameras()
        if not results:
            self.cam_probe_label.setText("No V4L2 cameras detected.")
            return
        lines = []
        for r in results:
            if not r.opened:
                lines.append(f"{r.device.path}: failed ({r.error})")
            else:
                strobe = " [IR strobe auto-skip]" if r.strobe_detected else ""
                lines.append(
                    f"{r.device.path} ({'IR' if r.device.is_ir else 'RGB'}): "
                    f"brightness={r.mean_brightness:.1f}, contrast={r.contrast_std:.1f}, "
                    f"lit={r.lit_frames}/{r.total_frames}{strobe}"
                )
        self.cam_probe_label.setText("\n".join(lines))

    def _calibrate_distance(self) -> None:
        engine, err = self.get_engine()
        if engine is None:
            QMessageBox.warning(self, "Calibration", f"Face engine unavailable: {err}")
            return
        cfg = self.store.load_config()
        dev = self.cam_combo.currentData() or "auto"
        with CameraStream(preferred_device=dev) as stream:
            ok, info = stream.open()
            if not ok:
                QMessageBox.warning(self, "Calibration", f"Could not open camera: {info}")
                return
            face = None
            frame_w = 640
            for _ in range(25):
                frame = stream.read_bgr()
                if frame is None or not is_frame_usable(frame):
                    continue
                if self.low_light_chk.isChecked():
                    frame = enhance_low_light(frame, force_ir=stream.active_is_ir)
                frame_w = frame.shape[1]
                face = engine.detect_primary_face(frame, hfov_deg=cfg.camera_hfov_deg)
                if face is not None:
                    break
            if face is None:
                QMessageBox.warning(self, "Calibration", "No face detected. Look directly at the camera and retry.")
                return
            known = float(self.cal_dist_spin.value())
            self._focal_scale = calibrate_focal_scale(
                known_distance_cm=known,
                right_eye=face.right_eye,
                left_eye=face.left_eye,
                face_width_px=face.bbox[2],
                frame_width=frame_w,
                hfov_deg=cfg.camera_hfov_deg,
            )
            self.cal_status.setText(
                f"Calibrated at {known:.0f} cm -> lens scale = {self._focal_scale:.4f} (click Save Settings)"
            )

    def _reset_calibration(self) -> None:
        self._focal_scale = 1.0
        self.cal_status.setText("Lens scale reset to 1.0000 (click Save Settings)")

    def _activate_system_pam(self) -> None:
        ok, msg = enable_system_pam()
        if ok:
            QMessageBox.information(self, "PAM Activated", msg)
            self.load()
        else:
            QMessageBox.warning(self, "PAM Activation Failed", msg)

    def save(self) -> None:
        val = round(float(self.thresh_spin.value()), 2)
        preset = "custom"
        for key, info in THRESHOLD_PRESETS.items():
            if abs(val - info["value"]) < 0.005:
                preset = key
                break
        existing_cfg = self.store.load_config()
        cfg = AppConfig(
            enabled=self.master_enable_chk.isChecked(),
            threshold=val,
            threshold_preset=preset,
            distance_enabled=self.dist_enabled_chk.isChecked(),
            min_distance_cm=float(self.min_dist_spin.value()),
            max_distance_cm=float(self.max_dist_spin.value()),
            camera_hfov_deg=existing_cfg.camera_hfov_deg,
            focal_scale=self._focal_scale,
            camera_device=str(self.cam_combo.currentData() or "auto"),
            low_light_boost=self.low_light_chk.isChecked(),
            auth_timeout_sec=float(self.timeout_spin.value()),
            required_matches=int(self.frames_spin.value()),
            services={k: chk.isChecked() for k, chk in self.svc_checks.items()},
        )
        saved = self.store.save_config(cfg)
        self.min_dist_spin.setValue(saved.min_distance_cm)
        self.max_dist_spin.setValue(saved.max_distance_cm)
        self.save_status.setText(
            f"<span style='color:#4ade80;'>Saved! Threshold={saved.threshold:.2f}, "
            f"Distance={saved.min_distance_cm:.0f}–{saved.max_distance_cm:.0f} cm.</span>"
        )


class MainWindow(QMainWindow):
    """Main window gating access via password, then routing to Setup-First / Manage / Test / Settings."""

    def __init__(self, username: str | None = None) -> None:
        super().__init__()
        self.username = username or resolve_user_info()[0]
        self.store = UserStore(username=self.username)
        self._engine: Any = None
        self._engine_error: str | None = None

        self.setWindowTitle(f"{APP_NAME} v{__version__}")
        self.resize(980, 650)
        self.setMinimumSize(860, 560)

        from pathlib import Path

        installed_icon = Path("/usr/share/icons/hicolor/scalable/apps/face-id-login.svg")
        dev_icon = (
            Path(__file__).resolve().parents[2]
            / "packaging/usr/share/icons/hicolor/scalable/apps/face-id-login.svg"
        )
        icon_path = str(installed_icon if installed_icon.exists() else dev_icon)
        self.setWindowIcon(QIcon(icon_path))

        self.root_stack = QStackedWidget()
        self.setCentralWidget(self.root_stack)

        # Page 0: Password Gate
        self.gate = PasswordGateWidget(self.username)
        self.gate.unlocked.connect(self._on_unlocked)
        self.root_stack.addWidget(self.gate)

        # Page 1: Unlocked Workspace
        workspace = QWidget()
        ws_layout = QHBoxLayout(workspace)
        ws_layout.setContentsMargins(0, 0, 0, 0)
        ws_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("SideBar")
        sidebar.setFixedWidth(220)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(14, 18, 14, 18)
        sb_layout.setSpacing(6)

        app_lbl = QLabel(APP_NAME)
        app_lbl.setStyleSheet("font-size:16px; font-weight:700; color:#f8fafc;")
        user_lbl = QLabel(f"User: {self.username}")
        user_lbl.setObjectName("Muted")
        sb_layout.addWidget(app_lbl)
        sb_layout.addWidget(user_lbl)
        sb_layout.addSpacing(12)

        self.nav_buttons: dict[str, QPushButton] = {}
        nav_items = [
            ("create", "Setup / Create Face ID"),
            ("profiles", "Manage Face IDs"),
            ("test", "Test Face ID"),
            ("settings", "Threshold & Distance"),
        ]
        for key, label in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.clicked.connect(lambda _=False, k=key: self.switch_tab(k))
            sb_layout.addWidget(btn)
            self.nav_buttons[key] = btn

        sb_layout.addStretch(1)
        lock_btn = QPushButton("Lock App")
        lock_btn.clicked.connect(self._lock_app)
        sb_layout.addWidget(lock_btn)
        ws_layout.addWidget(sidebar)

        self.tab_stack = QStackedWidget()
        self.create_page = CreateAndTestWidget(self.store, self.get_engine)
        self.profiles_page = ProfilesManageWidget(self.store)
        self.test_page = TestFaceWidget(self.store, self.get_engine)
        self.settings_page = SettingsWidget(self.store, self.get_engine)

        self.create_page.open_settings_requested.connect(lambda: self.switch_tab("settings"))
        self.create_page.done_requested.connect(lambda: self.switch_tab("profiles"))
        self.profiles_page.create_requested.connect(lambda: self.switch_tab("create"))
        self.profiles_page.test_requested.connect(lambda: self.switch_tab("test"))

        self.tab_stack.addWidget(self.create_page)   # 0
        self.tab_stack.addWidget(self.profiles_page) # 1
        self.tab_stack.addWidget(self.test_page)     # 2
        self.tab_stack.addWidget(self.settings_page) # 3
        ws_layout.addWidget(self.tab_stack, 1)

        self.root_stack.addWidget(workspace)

    def get_engine(self) -> tuple[Any | None, str | None]:
        if self._engine is not None:
            return self._engine, None
        try:
            from .engine import FaceEngine

            self._engine = FaceEngine(det_score_threshold=0.65)
            return self._engine, None
        except Exception as exc:
            self._engine_error = str(exc)
            return None, self._engine_error

    def _on_unlocked(self) -> None:
        self.root_stack.setCurrentIndex(1)
        profiles = self.store.load_profiles()
        # Requirement: when creating / first-time, allow setting up Face ID first!
        if not profiles:
            self.switch_tab("create", first_time=True)
        else:
            self.switch_tab("profiles")

    def _lock_app(self) -> None:
        self.create_page.deactivate()
        self.test_page.deactivate()
        self.root_stack.setCurrentIndex(0)
        self.gate.password_edit.setFocus()

    def switch_tab(self, tab_key: str, first_time: bool = False) -> None:
        self.create_page.deactivate()
        self.test_page.deactivate()

        for key, btn in self.nav_buttons.items():
            btn.setProperty("active", key == tab_key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if tab_key == "create":
            self.tab_stack.setCurrentIndex(0)
            self.create_page.activate(first_time=first_time)
        elif tab_key == "profiles":
            self.profiles_page.refresh()
            self.tab_stack.setCurrentIndex(1)
        elif tab_key == "test":
            self.tab_stack.setCurrentIndex(2)
            self.test_page.activate()
        elif tab_key == "settings":
            self.settings_page.load()
            self.tab_stack.setCurrentIndex(3)

    def closeEvent(self, event) -> None:
        self.create_page.deactivate()
        self.test_page.deactivate()
        super().closeEvent(event)


def run_gui() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(DARK_STYLESHEET)
    font = QFont()
    font.setPointSize(10)
    app.setFont(font)
    window = MainWindow()
    window.show()
    return app.exec()
