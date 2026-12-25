"""Main PyQt6 window for WSA-Next Linux (TokyoNight-Sapphire dark theme)."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import APP_TITLE, UPSTREAM_VERSION, __version__
from ..apk import extract_apk_icon, inspect_apk
from ..backend_detect import detect_host
from ..backends import AdbBackend, QemuKvmBackend, WaydroidBackend
from ..bridges.biometrics import LinuxAuthenticator
from ..bridges.host import BridgeHost
from ..config import Settings, default_icons_dir, load_settings, save_settings
from ..core.backup import create_backup, list_backups, verify_backup
from ..core.google_play import refresh_google_play_check, register_google_play
from ..core.keymap_profiles import list_profiles
from ..core.root_tools import find_kernelsu_next, find_latest_magisk, store_root_apk, verified_root_apk
from ..desktop_integration import (
    create_app_shortcut,
    is_default_apk_handler,
    list_app_shortcuts,
    query_default_apk_handler,
    register_apk_file_handler,
    remove_app_shortcut,
)
from ..manifest import Manifest, fetch_manifest, human_bytes
from ..protocols import ALL_PORTS
from .apk_dialog import ApkInstallDialog
from .theme import DARK_STYLESHEET, badge_style


class ManifestWorker(QThread):
    loaded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    def run(self) -> None:
        try:
            manifest = fetch_manifest(self.url)
            self.loaded.emit(manifest)
        except Exception as exc:
            self.failed.emit(str(exc))


def _make_card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("Card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)
    if title:
        lbl = QLabel(title)
        lbl.setObjectName("CardTitle")
        layout.addWidget(lbl)
    return frame, layout


def _make_badge(text: str, kind: str = "info") -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(badge_style(kind))
    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return lbl


class MainWindow(QMainWindow):
    log_signal = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.settings = load_settings()
        self.bridge_host: BridgeHost | None = None
        self.current_manifest: Manifest | None = None
        self._manifest_worker: ManifestWorker | None = None

        self.setWindowTitle(f"{APP_TITLE} v{__version__}")
        self.resize(1140, 740)
        self.setMinimumSize(940, 620)
        self.setAcceptDrops(True)
        self.log_signal.connect(self._append_bridge_log)

        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Sidebar
        sidebar = QWidget()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(14, 18, 14, 14)
        side_layout.setSpacing(6)

        title = QLabel("WSA-Next Linux")
        title.setObjectName("SidebarTitle")
        subtitle = QLabel(f"v{__version__} · upstream {UPSTREAM_VERSION}")
        subtitle.setObjectName("SidebarSubtitle")
        side_layout.addWidget(title)
        side_layout.addWidget(subtitle)
        side_layout.addSpacing(12)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.stack = QStackedWidget()

        pages = [
            ("Dashboard", self._build_dashboard_page),
            ("Releases & Images", self._build_releases_page),
            ("Apps & APKs", self._build_apps_page),
            ("Bridges & vsock", self._build_bridges_page),
            ("Root & Auth", self._build_root_page),
            ("Keymaps", self._build_keymap_page),
            ("Backups & Settings", self._build_settings_page),
        ]
        for idx, (label, builder) in enumerate(pages):
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _c, i=idx: self.stack.setCurrentIndex(i))
            self.nav_group.addButton(btn, idx)
            side_layout.addWidget(btn)
            self.stack.addWidget(builder())

        side_layout.addStretch()
        self.side_status_badge = _make_badge("Idle", "info")
        side_layout.addWidget(self.side_status_badge)

        outer.addWidget(sidebar)
        outer.addWidget(self.stack, 1)

        first = self.nav_group.button(0)
        if first:
            first.setChecked(True)
        self.refresh_dashboard()

    # ------------------------------------------------------------------
    # Page 0: Dashboard
    # ------------------------------------------------------------------
    def _build_dashboard_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header = QLabel("Dashboard")
        header.setObjectName("PageTitle")
        sub = QLabel("Linux host diagnostics, Android 15 runtime controls, and Google Play status.")
        sub.setObjectName("PageSubtitle")
        layout.addWidget(header)
        layout.addWidget(sub)

        # Quick action row
        act_card, act_layout = _make_card("Android Subsystem Control")
        row = QHBoxLayout()
        btn_start = QPushButton("Start Android")
        btn_start.setObjectName("PrimaryButton")
        btn_start.clicked.connect(self._on_start_backend)
        btn_stop = QPushButton("Stop Android")
        btn_stop.clicked.connect(self._on_stop_backend)
        btn_reg = QPushButton("Register Google Play…")
        btn_reg.clicked.connect(self._on_register_play)
        btn_refresh_gp = QPushButton("Refresh Play Check")
        btn_refresh_gp.clicked.connect(self._on_refresh_play)
        btn_rescan = QPushButton("Rescan Host")
        btn_rescan.clicked.connect(self.refresh_dashboard)
        for b in (btn_start, btn_stop, btn_reg, btn_refresh_gp, btn_rescan):
            row.addWidget(b)
        row.addStretch()
        act_layout.addLayout(row)
        self.backend_status_label = QLabel("Ready")
        self.backend_status_label.setObjectName("Muted")
        act_layout.addWidget(self.backend_status_label)
        layout.addWidget(act_card)

        # Host capabilities grid
        cap_card, cap_layout = _make_card("This PC — Linux Host Diagnostics")
        self.cap_grid = QGridLayout()
        self.cap_grid.setSpacing(8)
        cap_layout.addLayout(self.cap_grid)
        layout.addWidget(cap_card)

        # Hints box
        hints_card, hints_layout = _make_card("Setup Recommendations")
        self.hints_box = QPlainTextEdit()
        self.hints_box.setReadOnly(True)
        self.hints_box.setMaximumHeight(130)
        hints_layout.addWidget(self.hints_box)
        layout.addWidget(hints_card)

        layout.addStretch()
        return page

    def refresh_dashboard(self) -> None:
        caps = detect_host()
        while self.cap_grid.count():
            item = self.cap_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        rows = [
            ("Operating System", caps.os_name, "info"),
            ("Kernel & Arch", f"{caps.kernel_release} ({caps.arch}, {caps.cpu_count} CPUs, {caps.total_ram_mb} MiB)", "info"),
            ("KVM Virtualization", "READY (/dev/kvm)" if caps.kvm_accessible else ("NO ACCESS" if caps.kvm_present else "MISSING"), "ok" if caps.kvm_accessible else "warn"),
            ("vhost-vsock", "LOADED (/dev/vhost-vsock)" if caps.vhost_vsock_present else "MISSING", "ok" if caps.vhost_vsock_present else "warn"),
            ("QEMU / qemu-img", caps.qemu_path or "Not installed", "ok" if caps.qemu_path else "warn"),
            ("Waydroid (LXC)", caps.waydroid_path or "Not installed", "ok" if caps.waydroid_path else "info"),
            ("ADB Tool", caps.adb_path or "Not installed", "ok" if caps.adb_path else "warn"),
            ("zstd / pkexec / g++", f"{'zstd' if caps.zstd_path else 'no-zstd'} · {'pkexec' if caps.pkexec_path else 'no-pkexec'} · {'g++' if caps.gxx_path else 'no-g++'}", "ok" if (caps.zstd_path and caps.pkexec_path) else "warn"),
            ("Recommended Backend", caps.recommended_backend, "info"),
        ]
        for r, (label, val, kind) in enumerate(rows):
            lbl = QLabel(label)
            lbl.setObjectName("Muted")
            badge = _make_badge(val, kind)
            self.cap_grid.addWidget(lbl, r, 0)
            self.cap_grid.addWidget(badge, r, 1, Qt.AlignmentFlag.AlignLeft)

        if caps.hints:
            self.hints_box.setPlainText("\n".join(f"• {h}" for h in caps.hints))
        else:
            self.hints_box.setPlainText("All recommended Linux host dependencies are ready!")

        backend = self._active_backend()
        st = backend.status()
        self.backend_status_label.setText(f"Backend [{st.name}]: {st.detail}")
        self.side_status_badge.setText(f"{st.name}: {'Running' if st.running else 'Idle'}")
        self.side_status_badge.setStyleSheet(badge_style("ok" if st.running else "info"))

    def _active_backend(self):
        choice = self.settings.backend
        if choice == "auto":
            choice = detect_host().recommended_backend
        if choice == "qemu-kvm":
            return QemuKvmBackend(self.settings)
        if choice == "waydroid":
            return WaydroidBackend()
        return AdbBackend(target=self.settings.adb_target)

    def _on_start_backend(self) -> None:
        ok, msg = self._active_backend().start()
        self.refresh_dashboard()
        QMessageBox.information(self, APP_TITLE, msg) if ok else QMessageBox.warning(self, APP_TITLE, msg)

    def _on_stop_backend(self) -> None:
        ok, msg = self._active_backend().stop()
        self.refresh_dashboard()
        QMessageBox.information(self, APP_TITLE, msg) if ok else QMessageBox.warning(self, APP_TITLE, msg)

    def _on_register_play(self) -> None:
        ok, msg = register_google_play(self.settings)
        QMessageBox.information(self, "Google Play Registration", msg) if ok else QMessageBox.warning(self, "Google Play Registration", msg)

    def _on_refresh_play(self) -> None:
        ok, msg = refresh_google_play_check(self.settings)
        QMessageBox.information(self, "Google Play Check", msg) if ok else QMessageBox.warning(self, "Google Play Check", msg)

    # ------------------------------------------------------------------
    # Page 1: Releases & Images
    # ------------------------------------------------------------------
    def _build_releases_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header = QLabel("Releases & Android 15 Images")
        header.setObjectName("PageTitle")
        sub = QLabel("Inspect live upstream wesmar/wsa-next manifests (Google Play & NoGApps variants).")
        sub.setObjectName("PageSubtitle")
        layout.addWidget(header)
        layout.addWidget(sub)

        ctrl_card, ctrl_layout = _make_card()
        row = QHBoxLayout()
        self.source_combo = QComboBox()
        self.source_combo.addItems(["github", "mirror", "local"])
        self.source_combo.setCurrentText(self.settings.source)
        self.variant_combo = QComboBox()
        self.variant_combo.addItems(["google-play", "nogapps"])
        self.variant_combo.setCurrentText(self.settings.variant)
        btn_fetch = QPushButton("Fetch Live Manifest")
        btn_fetch.setObjectName("PrimaryButton")
        btn_fetch.clicked.connect(self._on_fetch_manifest)
        btn_cmd = QPushButton("Show QEMU Command")
        btn_cmd.clicked.connect(self._on_show_qemu_cmd)
        row.addWidget(QLabel("Source:"))
        row.addWidget(self.source_combo)
        row.addWidget(QLabel("Variant:"))
        row.addWidget(self.variant_combo)
        row.addWidget(btn_fetch)
        row.addWidget(btn_cmd)
        row.addStretch()
        ctrl_layout.addLayout(row)

        self.manifest_summary = QLabel("Click 'Fetch Live Manifest' to query upstream releases.")
        self.manifest_summary.setObjectName("Muted")
        ctrl_layout.addWidget(self.manifest_summary)
        layout.addWidget(ctrl_card)

        self.comp_table = QTableWidget(0, 5)
        self.comp_table.setHorizontalHeaderLabels(["Component", "Kind", "Packed", "Unpacked", "Target"])
        self.comp_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.comp_table.setAlternatingRowColors(True)
        layout.addWidget(self.comp_table, 1)
        return page

    def _on_fetch_manifest(self) -> None:
        self.settings.source = self.source_combo.currentText()
        self.settings.variant = self.variant_combo.currentText()
        save_settings(self.settings)
        url = self.settings.manifest_url()
        self.manifest_summary.setText(f"Fetching {url} ...")
        self._manifest_worker = ManifestWorker(url)
        self._manifest_worker.loaded.connect(self._on_manifest_loaded)
        self._manifest_worker.failed.connect(lambda err: self.manifest_summary.setText(f"Error: {err}"))
        self._manifest_worker.start()

    def _on_manifest_loaded(self, manifest: Manifest) -> None:
        self.current_manifest = manifest
        no_gapps = self.variant_combo.currentText() == "nogapps"
        comps = manifest.components_for(no_gapps=no_gapps, linux_only=True)
        ksu = f" · KernelSU-Next {manifest.kernelsu.tag}" if manifest.kernelsu else ""
        self.manifest_summary.setText(
            f"{manifest.name} {manifest.version} — {manifest.android} ({manifest.arch}){ksu} · "
            f"{human_bytes(manifest.total_packed_bytes(no_gapps=no_gapps))} packed"
        )
        self.comp_table.setRowCount(len(comps))
        for r, c in enumerate(comps):
            self.comp_table.setItem(r, 0, QTableWidgetItem(c.id))
            self.comp_table.setItem(r, 1, QTableWidgetItem(c.kind))
            self.comp_table.setItem(r, 2, QTableWidgetItem(human_bytes(c.packed_size)))
            self.comp_table.setItem(r, 3, QTableWidgetItem(human_bytes(c.size)))
            self.comp_table.setItem(r, 4, QTableWidgetItem(c.target))

    def _on_show_qemu_cmd(self) -> None:
        cmd = " ".join(QemuKvmBackend(self.settings).build_command())
        QMessageBox.information(self, "QEMU/KVM + vhost-vsock Command", cmd)

    # ------------------------------------------------------------------
    # Page 2: Apps & APKs
    # ------------------------------------------------------------------
    def _build_apps_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header = QLabel("Apps & APK Inspector")
        header.setObjectName("PageTitle")
        sub = QLabel("Pure-Python AXML parser, APK installer, and Linux .desktop launcher manager.")
        sub.setObjectName("PageSubtitle")
        layout.addWidget(header)
        layout.addWidget(sub)

        btn_row = QHBoxLayout()
        btn_inspect = QPushButton("Inspect APK…")
        btn_inspect.setObjectName("PrimaryButton")
        btn_inspect.clicked.connect(self._on_inspect_apk)
        btn_install = QPushButton("Install APK…")
        btn_install.clicked.connect(self._on_install_apk)
        btn_refresh = QPushButton("Refresh Shortcuts")
        btn_refresh.clicked.connect(self._refresh_shortcuts)
        btn_remove = QPushButton("Remove Selected Shortcut")
        btn_remove.setObjectName("DangerButton")
        btn_remove.clicked.connect(self._on_remove_shortcut)
        btn_handler = QPushButton("Set as Default .apk Handler")
        btn_handler.clicked.connect(self._on_set_apk_handler)
        for b in (btn_inspect, btn_install, btn_handler, btn_refresh, btn_remove):
            btn_row.addWidget(b)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.apk_handler_badge = _make_badge("", "info")
        layout.addWidget(self.apk_handler_badge, 0, Qt.AlignmentFlag.AlignLeft)
        self._refresh_apk_handler_badge()

        self.apk_output = QPlainTextEdit()
        self.apk_output.setReadOnly(True)
        self.apk_output.setPlaceholderText("Select an APK to inspect its manifest, ABIs, permissions, and icon…")
        self.apk_output.setMaximumHeight(160)
        layout.addWidget(self.apk_output)

        self.shortcuts_table = QTableWidget(0, 3)
        self.shortcuts_table.setHorizontalHeaderLabels(["App Name", "Package", "Desktop File"])
        self.shortcuts_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.shortcuts_table.setAlternatingRowColors(True)
        layout.addWidget(self.shortcuts_table, 1)
        self._refresh_shortcuts()
        return page

    def _on_inspect_apk(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select APK", "", "Android Packages (*.apk)")
        if not path:
            return
        try:
            info = inspect_apk(path)
            lines = [
                f"Package:  {info.package}",
                f"Label:    {info.display_name}",
                f"Version:  {info.version_name} (code {info.version_code})",
                f"SDK:      min={info.min_sdk}, target={info.target_sdk}",
                f"Activity: {info.launchable_activity or '(none)'}",
                f"ABIs:     {', '.join(info.abis) or 'pure DEX'}",
                f"SHA-256:  {info.sha256}",
                f"Icon:     {info.icon_entry or '(none)'}",
                f"Perms:    {len(info.permissions)}",
            ]
            self.apk_output.setPlainText("\n".join(lines))
        except Exception as exc:
            self.apk_output.setPlainText(f"Failed to inspect APK: {exc}")

    def _on_install_apk(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Install APK", "", "Android Packages (*.apk)")
        if not path:
            return
        dlg = ApkInstallDialog(path, self, settings=self.settings)
        dlg.exec()
        self._refresh_shortcuts()

    def _refresh_apk_handler_badge(self) -> None:
        if is_default_apk_handler():
            self.apk_handler_badge.setText("Double-click .apk handler: WSA-Next Linux (Active)")
            self.apk_handler_badge.setStyleSheet(badge_style("ok"))
        else:
            current = query_default_apk_handler() or "none"
            self.apk_handler_badge.setText(f"Double-click .apk handler: {current}")
            self.apk_handler_badge.setStyleSheet(badge_style("warn"))

    def _on_set_apk_handler(self) -> None:
        ok, _path, msg = register_apk_file_handler(set_default=True)
        self._refresh_apk_handler_badge()
        QMessageBox.information(self, APP_TITLE, msg) if ok else QMessageBox.warning(self, APP_TITLE, msg)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(".apk"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local.lower().endswith(".apk"):
                dlg = ApkInstallDialog(local, self, settings=self.settings)
                dlg.exec()
                self._refresh_shortcuts()
        event.acceptProposedAction()

    def _refresh_shortcuts(self) -> None:
        items = list_app_shortcuts()
        self.shortcuts_table.setRowCount(len(items))
        for r, sc in enumerate(items):
            self.shortcuts_table.setItem(r, 0, QTableWidgetItem(sc.name))
            self.shortcuts_table.setItem(r, 1, QTableWidgetItem(sc.package))
            self.shortcuts_table.setItem(r, 2, QTableWidgetItem(str(sc.desktop_file)))

    def _on_remove_shortcut(self) -> None:
        row = self.shortcuts_table.currentRow()
        if row < 0:
            return
        item = self.shortcuts_table.item(row, 1)
        if item:
            remove_app_shortcut(item.text())
            self._refresh_shortcuts()

    # ------------------------------------------------------------------
    # Page 3: Bridges & vsock
    # ------------------------------------------------------------------
    def _build_bridges_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header = QLabel("Host ↔ Guest Bridges (AF_VSOCK / Unix / TCP)")
        header.setObjectName("PageTitle")
        sub = QLabel("Upstream-compatible wire protocols running natively on Linux.")
        sub.setObjectName("PageSubtitle")
        layout.addWidget(header)
        layout.addWidget(sub)

        ctrl_card, ctrl_layout = _make_card()
        row = QHBoxLayout()
        self.transport_combo = QComboBox()
        self.transport_combo.addItems(["vsock", "unix", "tcp"])
        self.transport_combo.setCurrentText(self.settings.bridge_transport)
        self.btn_start_bridge = QPushButton("Start Bridge Daemon")
        self.btn_start_bridge.setObjectName("PrimaryButton")
        self.btn_start_bridge.clicked.connect(self._on_start_bridges)
        self.btn_stop_bridge = QPushButton("Stop Bridges")
        self.btn_stop_bridge.clicked.connect(self._on_stop_bridges)
        row.addWidget(QLabel("Transport:"))
        row.addWidget(self.transport_combo)
        row.addWidget(self.btn_start_bridge)
        row.addWidget(self.btn_stop_bridge)
        row.addStretch()
        ctrl_layout.addLayout(row)
        layout.addWidget(ctrl_card)

        ports_table = QTableWidget(len(ALL_PORTS), 3)
        ports_table.setHorizontalHeaderLabels(["Code", "vsock Port", "Description"])
        ports_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        ports_table.setAlternatingRowColors(True)
        for r, (code, (port, desc)) in enumerate(ALL_PORTS.items()):
            ports_table.setItem(r, 0, QTableWidgetItem(code))
            ports_table.setItem(r, 1, QTableWidgetItem(f"0x{port:08X}"))
            ports_table.setItem(r, 2, QTableWidgetItem(desc))
        layout.addWidget(ports_table, 1)

        self.bridge_log = QPlainTextEdit()
        self.bridge_log.setReadOnly(True)
        self.bridge_log.setMaximumHeight(130)
        self.bridge_log.setPlaceholderText("Bridge daemon log output…")
        layout.addWidget(self.bridge_log)
        return page

    def _append_bridge_log(self, text: str) -> None:
        self.bridge_log.appendPlainText(text)

    def _on_start_bridges(self) -> None:
        if self.bridge_host and self.bridge_host.is_running():
            return
        self.settings.bridge_transport = self.transport_combo.currentText()
        save_settings(self.settings)
        self.bridge_host = BridgeHost(self.settings, log=lambda m: self.log_signal.emit(m))
        started = self.bridge_host.start()
        self.log_signal.emit(f"Started {len(started)} endpoint(s) using {self.settings.bridge_transport}.")

    def _on_stop_bridges(self) -> None:
        if self.bridge_host:
            self.bridge_host.stop()
            self.bridge_host = None

    # ------------------------------------------------------------------
    # Page 4: Root & Auth
    # ------------------------------------------------------------------
    def _build_root_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header = QLabel("Root Modes & Linux Authentication")
        header.setObjectName("PageTitle")
        sub = QLabel("Configure 0 / su / Magisk / KernelSU-Next and Polkit / fprintd biometric verification.")
        sub.setObjectName("PageSubtitle")
        layout.addWidget(header)
        layout.addWidget(sub)

        auth_box = QGroupBox("Biometrics / Polkit Verification (WSFP)")
        af = QFormLayout(auth_box)
        self.bio_combo = QComboBox()
        self.bio_combo.addItems(["auto", "pkexec", "fprintd", "prompt", "deny"])
        self.bio_combo.setCurrentText(self.settings.biometrics_backend)
        btn_check_auth = QPushButton("Check Availability")
        btn_check_auth.clicked.connect(self._on_check_auth)
        af.addRow("Auth Backend:", self.bio_combo)
        af.addRow("", btn_check_auth)
        layout.addWidget(auth_box)

        root_box = QGroupBox("Root Elevation (WSEV)")
        rf = QVBoxLayout(root_box)
        self.chk_elev = QCheckBox("Enable '0' root command (prompted via Linux auth)")
        self.chk_elev.setChecked(self.settings.elevation_enabled)
        self.chk_su = QCheckBox("Enable '/dev/wsa/bin/su' compatibility symlink")
        self.chk_su.setChecked(self.settings.elevation_su_enabled)
        self.chk_magisk = QCheckBox("Enable Magisk mode")
        self.chk_magisk.setChecked(self.settings.magisk_enabled)
        self.chk_ksu = QCheckBox("Enable KernelSU-Next mode")
        self.chk_ksu.setChecked(self.settings.kernelsu_enabled)
        btn_save_root = QPushButton("Save Root Settings")
        btn_save_root.setObjectName("PrimaryButton")
        btn_save_root.clicked.connect(self._on_save_root)
        btn_magisk_dl = QPushButton("Check / Fetch Official Magisk")
        btn_magisk_dl.clicked.connect(self._on_fetch_magisk)
        btn_ksu_dl = QPushButton("Check / Fetch KernelSU-Next")
        btn_ksu_dl.clicked.connect(self._on_fetch_ksu)
        for w in (self.chk_elev, self.chk_su, self.chk_magisk, self.chk_ksu):
            rf.addWidget(w)
        rrow = QHBoxLayout()
        rrow.addWidget(btn_save_root)
        rrow.addWidget(btn_magisk_dl)
        rrow.addWidget(btn_ksu_dl)
        rrow.addStretch()
        rf.addLayout(rrow)
        layout.addWidget(root_box)
        layout.addStretch()
        return page

    def _on_check_auth(self) -> None:
        self.settings.biometrics_backend = self.bio_combo.currentText()
        save_settings(self.settings)
        avail = LinuxAuthenticator(self.settings.biometrics_backend).is_available()
        QMessageBox.information(
            self,
            "Linux Auth Bridge",
            f"Backend '{self.settings.biometrics_backend}' is {'READY' if avail else 'NOT AVAILABLE'}.",
        )

    def _on_save_root(self) -> None:
        self.settings.elevation_enabled = self.chk_elev.isChecked()
        self.settings.elevation_su_enabled = self.chk_su.isChecked()
        self.settings.magisk_enabled = self.chk_magisk.isChecked()
        self.settings.kernelsu_enabled = self.chk_ksu.isChecked()
        self.settings.biometrics_backend = self.bio_combo.currentText()
        save_settings(self.settings)
        QMessageBox.information(self, APP_TITLE, "Root and authentication settings saved.")

    def _on_fetch_magisk(self) -> None:
        def work():
            try:
                src = find_latest_magisk()
                out = store_root_apk(src, Path(self.settings.install_dir))
                self.log_signal.emit(f"Downloaded verified Magisk {src.version}: {out}")
            except Exception as exc:
                self.log_signal.emit(f"Magisk fetch error: {exc}")

        threading.Thread(target=work, daemon=True).start()
        QMessageBox.information(self, APP_TITLE, "Fetching latest official Magisk in background (see Bridges log).")

    def _on_fetch_ksu(self) -> None:
        tag = self.current_manifest.kernelsu.tag if (self.current_manifest and self.current_manifest.kernelsu) else ""
        if not tag:
            QMessageBox.information(self, APP_TITLE, "Fetch a live manifest first to get the matching KernelSU-Next tag.")
            return

        def work():
            try:
                src = find_kernelsu_next(tag)
                out = store_root_apk(src, Path(self.settings.install_dir))
                self.log_signal.emit(f"Downloaded verified KernelSU-Next {src.version}: {out}")
            except Exception as exc:
                self.log_signal.emit(f"KernelSU-Next fetch error: {exc}")

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------
    # Page 5: Keymaps
    # ------------------------------------------------------------------
    def _build_keymap_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header = QLabel("Keymapper Touch Profiles (WSKM)")
        header.setObjectName("PageTitle")
        sub = QLabel("Built-in and custom keyboard/mouse → multi-touch profiles compatible with wsa-touch.")
        sub.setObjectName("PageSubtitle")
        layout.addWidget(header)
        layout.addWidget(sub)

        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Profile", "Key", "Slot / Coords (x, y)", "Action"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        table.setAlternatingRowColors(True)

        rows = []
        for prof in list_profiles():
            for b in prof.bindings:
                rows.append((prof.name, b.key, f"slot {b.slot} ({b.x:.2f}, {b.y:.2f})", b.label))
        table.setRowCount(len(rows))
        for r, (pn, key, coords, lbl) in enumerate(rows):
            table.setItem(r, 0, QTableWidgetItem(pn))
            table.setItem(r, 1, QTableWidgetItem(key))
            table.setItem(r, 2, QTableWidgetItem(coords))
            table.setItem(r, 3, QTableWidgetItem(lbl))
        layout.addWidget(table, 1)
        return page

    # ------------------------------------------------------------------
    # Page 6: Backups & Settings
    # ------------------------------------------------------------------
    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)

        header = QLabel("Backups & Settings")
        header.setObjectName("PageTitle")
        sub = QLabel("Configure QEMU/KVM, backend preference, paths, and userdata backups.")
        sub.setObjectName("PageSubtitle")
        layout.addWidget(header)
        layout.addWidget(sub)

        sbox = QGroupBox("Runtime Settings")
        form = QFormLayout(sbox)
        self.backend_combo = QComboBox()
        self.backend_combo.addItems(["auto", "qemu-kvm", "waydroid", "adb"])
        self.backend_combo.setCurrentText(self.settings.backend)
        self.adb_edit = QLineEdit(self.settings.adb_target)
        self.mem_spin = QSpinBox()
        self.mem_spin.setRange(1024, 65536)
        self.mem_spin.setSingleStep(512)
        self.mem_spin.setValue(self.settings.vm_memory_mb)
        self.cpu_spin = QSpinBox()
        self.cpu_spin.setRange(1, 64)
        self.cpu_spin.setValue(self.settings.vm_cpus)
        self.cid_spin = QSpinBox()
        self.cid_spin.setRange(3, 65535)
        self.cid_spin.setValue(self.settings.vm_cid)
        self.install_edit = QLineEdit(self.settings.install_dir)
        btn_save = QPushButton("Save Settings")
        btn_save.setObjectName("PrimaryButton")
        btn_save.clicked.connect(self._on_save_settings)
        form.addRow("Backend:", self.backend_combo)
        form.addRow("ADB Target:", self.adb_edit)
        form.addRow("VM RAM (MiB):", self.mem_spin)
        form.addRow("VM CPUs:", self.cpu_spin)
        form.addRow("vhost-vsock CID:", self.cid_spin)
        form.addRow("Install Directory:", self.install_edit)
        form.addRow("", btn_save)
        layout.addWidget(sbox)

        bbox = QGroupBox("Userdata Backups (.tar.zst + SHA-256)")
        bl = QVBoxLayout(bbox)
        brow = QHBoxLayout()
        btn_create = QPushButton("Create Backup")
        btn_create.clicked.connect(self._on_create_backup)
        btn_verify = QPushButton("Verify Selected")
        btn_verify.clicked.connect(self._on_verify_backup)
        brow.addWidget(btn_create)
        brow.addWidget(btn_verify)
        brow.addStretch()
        bl.addLayout(brow)
        self.backup_table = QTableWidget(0, 3)
        self.backup_table.setHorizontalHeaderLabels(["Created (UTC)", "Size", "Archive"])
        self.backup_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        bl.addWidget(self.backup_table)
        layout.addWidget(bbox, 1)
        self._refresh_backups()
        return page

    def _on_save_settings(self) -> None:
        self.settings.backend = self.backend_combo.currentText()
        self.settings.adb_target = self.adb_edit.text().strip()
        self.settings.vm_memory_mb = self.mem_spin.value()
        self.settings.vm_cpus = self.cpu_spin.value()
        self.settings.vm_cid = self.cid_spin.value()
        self.settings.install_dir = self.install_edit.text().strip()
        save_settings(self.settings)
        self.refresh_dashboard()
        QMessageBox.information(self, APP_TITLE, "Settings saved.")

    def _refresh_backups(self) -> None:
        items = list_backups(Path(self.settings.backup_dir))
        self.backup_table.setRowCount(len(items))
        for r, b in enumerate(items):
            self.backup_table.setItem(r, 0, QTableWidgetItem(b.created_utc))
            self.backup_table.setItem(r, 1, QTableWidgetItem(human_bytes(b.size_bytes)))
            self.backup_table.setItem(r, 2, QTableWidgetItem(b.archive.name))

    def _on_create_backup(self) -> None:
        try:
            info = create_backup(Path(self.settings.install_dir), Path(self.settings.backup_dir))
            self._refresh_backups()
            QMessageBox.information(self, APP_TITLE, f"Created backup: {info.archive.name}")
        except Exception as exc:
            QMessageBox.warning(self, APP_TITLE, str(exc))

    def _on_verify_backup(self) -> None:
        row = self.backup_table.currentRow()
        if row < 0:
            return
        name = self.backup_table.item(row, 2).text()
        ok, msg = verify_backup(Path(self.settings.backup_dir) / name)
        QMessageBox.information(self, APP_TITLE, msg) if ok else QMessageBox.warning(self, APP_TITLE, msg)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.bridge_host:
            self.bridge_host.stop()
        super().closeEvent(event)


def launch_gui() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setStyleSheet(DARK_STYLESHEET)
    window = MainWindow()
    window.show()
    return app.exec()
