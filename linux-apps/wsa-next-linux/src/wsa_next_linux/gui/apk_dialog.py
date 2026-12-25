"""Standalone PyQt6 APK Installer dialog invoked when double-clicking or dropping an .apk."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_TITLE, __version__
from ..apk import ApkInfo, extract_apk_icon, inspect_apk
from ..backend_detect import detect_host
from ..backends import AdbBackend, QemuKvmBackend, WaydroidBackend
from ..config import Settings, default_icons_dir, load_settings
from ..desktop_integration import create_app_shortcut
from ..manifest import human_bytes
from .theme import DARK_STYLESHEET, badge_style


class ApkInstallWorker(QThread):
    finished_result = pyqtSignal(bool, str, str)  # (ok, message, shortcut_path)

    def __init__(
        self,
        backend,
        apk_info: ApkInfo,
        create_shortcut: bool,
    ) -> None:
        super().__init__()
        self.backend = backend
        self.apk_info = apk_info
        self.create_shortcut = create_shortcut

    def run(self) -> None:
        ok, msg = self.backend.install_apk(self.apk_info.path)
        shortcut_str = ""
        if ok and self.create_shortcut and self.apk_info.package:
            try:
                icon_file = None
                if self.apk_info.icon_entry:
                    icon_file = extract_apk_icon(
                        self.apk_info.path,
                        default_icons_dir() / f"wsa-next-{self.apk_info.package}.png",
                    )
                sc = create_app_shortcut(
                    self.apk_info.package,
                    self.apk_info.display_name,
                    activity=self.apk_info.launchable_activity,
                    icon_source=icon_file,
                )
                shortcut_str = str(sc.desktop_file)
            except Exception as exc:
                msg = f"{msg}\n(Shortcut warning: {exc})"
        self.finished_result.emit(ok, msg, shortcut_str)


def _select_backend(settings: Settings):
    choice = settings.backend
    if choice == "auto":
        choice = detect_host().recommended_backend
    if choice == "qemu-kvm":
        return QemuKvmBackend(settings)
    if choice == "waydroid":
        return WaydroidBackend()
    return AdbBackend(target=settings.adb_target)


class ApkInstallDialog(QDialog):
    """TokyoNight-Sapphire dialog for installing a double-clicked .apk file."""

    def __init__(
        self,
        apk_path: Path | str,
        parent: QWidget | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings or load_settings()
        self.backend = _select_backend(self.settings)
        self.apk_path = Path(apk_path).expanduser().resolve()
        self.apk_info: ApkInfo | None = None
        self._worker: ApkInstallWorker | None = None
        self._icon_tmp: tempfile.TemporaryDirectory[str] | None = None

        self.setWindowTitle(f"Install APK — {APP_TITLE}")
        self.resize(560, 520)
        self.setMinimumSize(460, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        # Header card with icon + app name + package
        header_card = QFrame()
        header_card.setObjectName("Card")
        header_row = QHBoxLayout(header_card)
        header_row.setContentsMargins(16, 14, 16, 14)
        header_row.setSpacing(14)

        self.icon_label = QLabel("APK")
        self.icon_label.setFixedSize(64, 64)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setStyleSheet(
            "background-color: #172a45; color: #7dcfff; border: 1px solid #333b54;"
            "border-radius: 14px; font-weight: 700; font-size: 14px;"
        )
        header_row.addWidget(self.icon_label)

        title_col = QVBoxLayout()
        title_col.setSpacing(4)
        self.name_label = QLabel(self.apk_path.name)
        self.name_label.setObjectName("PageTitle")
        self.pkg_label = QLabel("Inspecting package…")
        self.pkg_label.setObjectName("Muted")
        title_col.addWidget(self.name_label)
        title_col.addWidget(self.pkg_label)
        header_row.addLayout(title_col, 1)
        layout.addWidget(header_card)

        # Metadata card
        meta_card = QFrame()
        meta_card.setObjectName("Card")
        form = QFormLayout(meta_card)
        form.setContentsMargins(16, 12, 16, 12)
        form.setSpacing(6)
        self.lbl_version = QLabel("—")
        self.lbl_sdk = QLabel("—")
        self.lbl_abis = QLabel("—")
        self.lbl_size = QLabel("—")
        self.lbl_sha = QLabel("—")
        self.lbl_sha.setObjectName("Muted")
        self.lbl_sha.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_backend = QLabel("—")

        form.addRow("Version:", self.lbl_version)
        form.addRow("Android SDK:", self.lbl_sdk)
        form.addRow("ABIs:", self.lbl_abis)
        form.addRow("File Size:", self.lbl_size)
        form.addRow("SHA-256:", self.lbl_sha)
        form.addRow("Target Backend:", self.lbl_backend)
        layout.addWidget(meta_card)

        # Permissions box
        self.perm_box = QPlainTextEdit()
        self.perm_box.setReadOnly(True)
        self.perm_box.setMaximumHeight(110)
        self.perm_box.setPlaceholderText("No permissions declared in AndroidManifest.xml.")
        layout.addWidget(self.perm_box)

        # Options
        self.chk_shortcut = QCheckBox("Create Linux desktop launcher (.desktop) after install")
        self.chk_shortcut.setChecked(self.settings.auto_create_shortcut_on_install)
        layout.addWidget(self.chk_shortcut)

        # Status / progress
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        layout.addStretch()

        # Buttons
        btn_row = QHBoxLayout()
        self.btn_start_backend = QPushButton("Start Android")
        self.btn_start_backend.clicked.connect(self._on_start_backend)
        self.btn_refresh_status = QPushButton("Refresh")
        self.btn_refresh_status.clicked.connect(self._refresh_backend_status)
        self.btn_launch = QPushButton("Launch App")
        self.btn_launch.setObjectName("PrimaryButton")
        self.btn_launch.setVisible(False)
        self.btn_launch.clicked.connect(self._on_launch)
        self.btn_install = QPushButton("Install APK")
        self.btn_install.setObjectName("PrimaryButton")
        self.btn_install.clicked.connect(self._on_install)
        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_start_backend)
        btn_row.addWidget(self.btn_refresh_status)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_close)
        btn_row.addWidget(self.btn_launch)
        btn_row.addWidget(self.btn_install)
        layout.addLayout(btn_row)

        self._load_apk()
        self._refresh_backend_status()

    def _load_apk(self) -> None:
        try:
            info = inspect_apk(self.apk_path)
            self.apk_info = info
            self.name_label.setText(info.display_name)
            self.pkg_label.setText(info.package or str(self.apk_path))
            self.lbl_version.setText(f"{info.version_name or '—'} (code {info.version_code})")
            self.lbl_sdk.setText(f"min {info.min_sdk or '—'} / target {info.target_sdk or '—'}")
            self.lbl_abis.setText(", ".join(info.abis) if info.abis else "Pure DEX (universal)")
            self.lbl_size.setText(human_bytes(info.file_size))
            self.lbl_sha.setText(f"{info.sha256[:24]}…")
            if info.permissions:
                self.perm_box.setPlainText(
                    f"Permissions ({len(info.permissions)}):\n" + "\n".join(f"• {p}" for p in info.permissions)
                )
            if info.icon_entry:
                self._icon_tmp = tempfile.TemporaryDirectory()
                icon_out = extract_apk_icon(self.apk_path, Path(self._icon_tmp.name) / "icon.png")
                if icon_out and icon_out.is_file():
                    pix = QPixmap(str(icon_out))
                    if not pix.isNull():
                        self.icon_label.setPixmap(
                            pix.scaled(
                                56,
                                56,
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation,
                            )
                        )
        except Exception as exc:
            self.apk_info = None
            self.pkg_label.setText(f"Failed to parse APK: {exc}")
            self.status_label.setText(f"Error reading APK: {exc}")
            self.status_label.setStyleSheet(badge_style("error"))
            self.btn_install.setEnabled(False)

    def _refresh_backend_status(self) -> None:
        st = self.backend.status()
        adb_st = getattr(self.backend, "adb", self.backend).status()
        if st.running or adb_st.running:
            active_detail = adb_st.detail if adb_st.running else st.detail
            self.lbl_backend.setText(f"{st.name} — Online ({active_detail})")
            self.lbl_backend.setStyleSheet(badge_style("ok"))
            self.btn_start_backend.setVisible(False)
            self.status_label.setText("")
            self.status_label.setStyleSheet("")
            if self.apk_info:
                self.btn_install.setEnabled(True)
        else:
            self.lbl_backend.setText(f"{st.name} — Offline ({st.detail})")
            self.lbl_backend.setStyleSheet(badge_style("warn"))
            self.btn_start_backend.setVisible(st.available)
            self.status_label.setText(
                "No Android VM or ADB device is running right now.\n"
                "• Start Android (or connect a USB / wireless ADB device), then press Refresh or Install APK.\n"
                "• First time on QEMU/KVM? Download images in WSA-Next Linux → Releases & Images."
            )
            self.status_label.setStyleSheet(badge_style("warn"))
            if self.apk_info:
                self.btn_install.setEnabled(True)

    def _on_start_backend(self) -> None:
        ok, msg = self.backend.start()
        self.status_label.setText(msg)
        self.status_label.setStyleSheet(badge_style("ok" if ok else "error"))
        self._refresh_backend_status()

    def _on_install(self) -> None:
        if not self.apk_info:
            return
        self.btn_install.setEnabled(False)
        self.btn_start_backend.setEnabled(False)
        self.progress.setVisible(True)
        self.status_label.setText(f"Installing {self.apk_info.display_name} via {self.backend.name}…")
        self.status_label.setStyleSheet(badge_style("info"))

        self._worker = ApkInstallWorker(
            self.backend,
            self.apk_info,
            self.chk_shortcut.isChecked(),
        )
        self._worker.finished_result.connect(self._on_install_done)
        self._worker.start()

    def _on_install_done(self, ok: bool, msg: str, shortcut_path: str) -> None:
        self.progress.setVisible(False)
        self.btn_start_backend.setEnabled(True)
        if ok:
            detail = f"Installed successfully!\n{msg}"
            if shortcut_path:
                detail += f"\nDesktop launcher: {shortcut_path}"
            self.status_label.setText(detail)
            self.status_label.setStyleSheet(badge_style("ok"))
            self.btn_launch.setVisible(bool(self.apk_info and self.apk_info.package))
            self.btn_install.setText("Reinstall")
            self.btn_install.setEnabled(True)
        else:
            self.status_label.setText(f"Install failed: {msg}")
            self.status_label.setStyleSheet(badge_style("error"))
            self.btn_install.setEnabled(True)

    def _on_launch(self) -> None:
        if not self.apk_info or not self.apk_info.package:
            return
        ok, msg = self.backend.launch_app(
            self.apk_info.package,
            activity=self.apk_info.launchable_activity,
        )
        self.status_label.setText(msg)
        self.status_label.setStyleSheet(badge_style("ok" if ok else "error"))

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._icon_tmp is not None:
            self._icon_tmp.cleanup()
            self._icon_tmp = None
        super().closeEvent(event)


def launch_apk_dialog(apk_path: str | Path) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(f"{APP_TITLE} v{__version__}")
    app.setStyleSheet(DARK_STYLESHEET)
    dlg = ApkInstallDialog(apk_path)
    dlg.show()
    return app.exec()
