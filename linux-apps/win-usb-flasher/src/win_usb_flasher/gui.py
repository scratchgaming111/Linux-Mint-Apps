"""PyQt6 desktop GUI for WinUSB Flasher."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QDragEnterEvent, QDropEvent, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .flasher import (
    BOOT_MODES,
    FlashEvent,
    check_system_tools,
    run_flash_operation,
    sanitize_fat32_label,
    suggest_label_from_iso,
)
from .iso import IsoInfo, inspect_iso
from .theme import DARK_STYLESHEET
from .usb import UsbDrive, detect_usb_drives, format_size, format_size_gib, safely_eject_drive

ICON_PATH = Path("/usr/share/icons/hicolor/scalable/apps/win-usb-flasher.svg")


def _find_app_icon() -> Optional[QIcon]:
    if ICON_PATH.is_file():
        return QIcon(str(ICON_PATH))
    dev_icon = (
        Path(__file__).resolve().parents[2]
        / "packaging"
        / "usr"
        / "share"
        / "icons"
        / "hicolor"
        / "scalable"
        / "apps"
        / "win-usb-flasher.svg"
    )
    if dev_icon.is_file():
        return QIcon(str(dev_icon))
    return None


def _set_badge(label: QLabel, text: str, kind: str = "Info") -> None:
    """Update a QLabel pill badge style cleanly."""
    name_map = {
        "ok": "BadgeOk",
        "warn": "BadgeWarn",
        "error": "BadgeError",
        "info": "BadgeInfo",
    }
    label.setObjectName(name_map.get(kind.lower(), "BadgeInfo"))
    label.setText(text)
    style = label.style()
    if style is not None:
        style.unpolish(label)
        style.polish(label)
    label.show()


class IsoInspectWorker(QThread):
    """Background worker to inspect a selected Windows ISO via 7z."""

    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, iso_path: Path, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._iso_path = iso_path

    def run(self) -> None:
        try:
            info = inspect_iso(self._iso_path)
            self.finished_ok.emit(info)
        except Exception as exc:
            self.failed.emit(str(exc))


class FlashWorker(QThread):
    """Background worker that executes privileged Windows USB flashing."""

    event_emitted = pyqtSignal(object)
    finished_flash = pyqtSignal(int, str)

    def __init__(
        self,
        iso_path: Path,
        drive: UsbDrive,
        boot_mode: str,
        volume_label: str,
        bypass_win11: bool,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._iso_path = iso_path
        self._drive = drive
        self._boot_mode = boot_mode
        self._volume_label = volume_label
        self._bypass_win11 = bypass_win11

    def run(self) -> None:
        try:
            rc, output = run_flash_operation(
                iso_path=self._iso_path,
                drive=self._drive,
                partition_style=self._boot_mode,
                label=self._volume_label,
                bypass_win11_reqs=self._bypass_win11,
                event_cb=lambda ev: self.event_emitted.emit(ev),
            )
            self.finished_flash.emit(rc, output)
        except Exception as exc:
            self.finished_flash.emit(1, str(exc))


class IsoDropZone(QFrame):
    """Drag-and-drop target card for selecting a Windows .iso image."""

    iso_dropped = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setProperty("dragActive", False)

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent | None) -> None:
        if event and event.mimeData() and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(".iso"):
                    self._set_drag_active(True)
                    event.acceptProposedAction()
                    return
        if event:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # type: ignore[override]
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent | None) -> None:
        self._set_drag_active(False)
        if event and event.mimeData() and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if url.isLocalFile() and local.lower().endswith(".iso"):
                    self.iso_dropped.emit(local)
                    event.acceptProposedAction()
                    return
        if event:
            event.ignore()


class MainWindow(QMainWindow):
    """Main single-window UI for WinUSB Flasher."""

    def __init__(self, initial_iso: Optional[Path] = None) -> None:
        super().__init__()
        self.setWindowTitle(f"{__app_name__}")
        self.setMinimumSize(680, 620)
        self.resize(740, 670)
        self.setAcceptDrops(True)

        icon = _find_app_icon()
        if icon is not None:
            self.setWindowIcon(icon)

        self._iso_info: Optional[IsoInfo] = None
        self._inspect_worker: Optional[IsoInspectWorker] = None
        self._flash_worker: Optional[FlashWorker] = None
        self._drives: List[UsbDrive] = []
        self._is_flashing = False
        self._tools_status = check_system_tools()

        self._build_ui()
        self._refresh_drives()
        self._update_readiness_badge()
        self._update_action_state()

        # Auto-refresh connected USB drives every 3 seconds when idle
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(3000)
        self._poll_timer.timeout.connect(self._auto_refresh_drives)
        self._poll_timer.start()

        if initial_iso is not None:
            self.load_iso(initial_iso)

    def _build_ui(self) -> None:
        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # Header bar
        header = QFrame()
        header.setObjectName("HeaderBar")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 14, 20, 14)
        header_layout.setSpacing(12)

        icon = _find_app_icon()
        if icon is not None:
            icon_lbl = QLabel()
            icon_lbl.setPixmap(icon.pixmap(38, 38))
            header_layout.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        title_lbl = QLabel(__app_name__)
        title_lbl.setObjectName("AppTitle")
        sub_lbl = QLabel(f"Flash Windows 10 / 11 ISOs to bootable USB drives  ·  v{__version__}")
        sub_lbl.setObjectName("Subtitle")
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        header_layout.addLayout(title_col, 1)

        self._ready_badge = QLabel("Checking...")
        self._ready_badge.setObjectName("BadgeInfo")
        header_layout.addWidget(self._ready_badge)

        root_layout.addWidget(header)

        # Main content area
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(20, 16, 20, 16)
        body.setSpacing(12)

        # Step 1: Windows ISO card
        iso_card = QFrame()
        iso_card.setObjectName("Card")
        iso_layout = QVBoxLayout(iso_card)
        iso_layout.setContentsMargins(16, 13, 16, 14)
        iso_layout.setSpacing(9)

        iso_top = QHBoxLayout()
        step1 = QLabel("1.  WINDOWS ISO IMAGE")
        step1.setObjectName("StepTitle")
        iso_top.addWidget(step1)
        iso_top.addStretch(1)
        self._iso_badge = QLabel("")
        self._iso_badge.hide()
        iso_top.addWidget(self._iso_badge)
        self._wim_badge = QLabel("")
        self._wim_badge.hide()
        iso_top.addWidget(self._wim_badge)
        iso_layout.addLayout(iso_top)

        self._drop_zone = IsoDropZone()
        self._drop_zone.iso_dropped.connect(lambda p: self.load_iso(Path(p)))
        dz_layout = QHBoxLayout(self._drop_zone)
        dz_layout.setContentsMargins(14, 14, 14, 14)
        dz_layout.setSpacing(12)

        dz_text_col = QVBoxLayout()
        dz_text_col.setSpacing(3)
        self._iso_name_lbl = QLabel("Drop a Windows .iso file here, or click Browse")
        self._iso_name_lbl.setObjectName("FileName")
        self._iso_name_lbl.setWordWrap(True)
        self._iso_meta_lbl = QLabel("Supports Windows 10, Windows 11, and Windows Server ISOs (including >4 GiB install.wim)")
        self._iso_meta_lbl.setObjectName("Muted")
        self._iso_meta_lbl.setWordWrap(True)
        dz_text_col.addWidget(self._iso_name_lbl)
        dz_text_col.addWidget(self._iso_meta_lbl)
        dz_layout.addLayout(dz_text_col, 1)

        self._browse_btn = QPushButton("Browse ISO…")
        self._browse_btn.clicked.connect(self._browse_iso)
        dz_layout.addWidget(self._browse_btn)
        iso_layout.addWidget(self._drop_zone)

        body.addWidget(iso_card)

        # Step 2: Target USB card
        usb_card = QFrame()
        usb_card.setObjectName("Card")
        usb_layout = QVBoxLayout(usb_card)
        usb_layout.setContentsMargins(16, 13, 16, 14)
        usb_layout.setSpacing(9)

        usb_top = QHBoxLayout()
        step2 = QLabel("2.  TARGET USB DRIVE")
        step2.setObjectName("StepTitle")
        usb_top.addWidget(step2)
        usb_top.addStretch(1)
        self._usb_badge = QLabel("No USB")
        _set_badge(self._usb_badge, "No USB", "warn")
        usb_top.addWidget(self._usb_badge)
        usb_layout.addLayout(usb_top)

        usb_row = QHBoxLayout()
        usb_row.setSpacing(8)
        self._usb_combo = QComboBox()
        self._usb_combo.currentIndexChanged.connect(self._on_drive_changed)
        usb_row.addWidget(self._usb_combo, 1)

        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.clicked.connect(self._refresh_drives)
        usb_row.addWidget(self._refresh_btn)
        usb_layout.addLayout(usb_row)

        self._usb_meta_lbl = QLabel("Insert a USB flash drive — it will appear automatically.")
        self._usb_meta_lbl.setObjectName("Muted")
        self._usb_meta_lbl.setWordWrap(True)
        usb_layout.addWidget(self._usb_meta_lbl)

        body.addWidget(usb_card)

        # Step 3: Flash options card
        opt_card = QFrame()
        opt_card.setObjectName("Card")
        opt_layout = QVBoxLayout(opt_card)
        opt_layout.setContentsMargins(16, 13, 16, 14)
        opt_layout.setSpacing(10)

        step3 = QLabel("3.  FLASH OPTIONS")
        step3.setObjectName("StepTitle")
        opt_layout.addWidget(step3)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)

        mode_lbl = QLabel("Boot Mode:")
        mode_lbl.setObjectName("Muted")
        self._mode_combo = QComboBox()
        for code, desc in BOOT_MODES:
            self._mode_combo.addItem(desc, code)
        self._mode_combo.currentIndexChanged.connect(self._update_boot_mode_hint)

        vol_lbl = QLabel("Volume Label:")
        vol_lbl.setObjectName("Muted")
        self._label_edit = QLineEdit("WININSTALL")
        self._label_edit.setMaxLength(11)
        self._label_edit.setMaximumWidth(160)
        self._label_edit.setToolTip("FAT32 volume label (max 11 uppercase letters, numbers, _ or -)")

        grid.addWidget(mode_lbl, 0, 0)
        grid.addWidget(self._mode_combo, 0, 1)
        grid.addWidget(vol_lbl, 0, 2)
        grid.addWidget(self._label_edit, 0, 3)
        grid.setColumnStretch(1, 1)
        opt_layout.addLayout(grid)

        self._bypass_chk = QCheckBox(
            "Bypass Windows 11 TPM 2.0, Secure Boot, RAM & CPU checks (adds autounattend.xml)"
        )
        self._bypass_chk.setToolTip(
            "Writes a minimal autounattend.xml to the USB root that sets LabConfig bypass keys in Windows PE. "
            "Leave unchecked for completely unmodified Microsoft media."
        )
        opt_layout.addWidget(self._bypass_chk)

        self._mode_hint_lbl = QLabel("")
        self._mode_hint_lbl.setObjectName("Muted")
        self._mode_hint_lbl.setWordWrap(True)
        opt_layout.addWidget(self._mode_hint_lbl)
        self._update_boot_mode_hint()

        body.addWidget(opt_card)

        # Action & progress card
        act_card = QFrame()
        act_card.setObjectName("Card")
        act_layout = QVBoxLayout(act_card)
        act_layout.setContentsMargins(16, 13, 16, 14)
        act_layout.setSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self._flash_btn = QPushButton("Flash Windows USB")
        self._flash_btn.setObjectName("PrimaryButton")
        self._flash_btn.clicked.connect(self._start_flash)
        btn_row.addWidget(self._flash_btn, 1)

        self._eject_btn = QPushButton("Safely Eject")
        self._eject_btn.setObjectName("EjectButton")
        self._eject_btn.clicked.connect(self._eject_selected_drive)
        btn_row.addWidget(self._eject_btn)
        act_layout.addLayout(btn_row)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setFormat("Idle")
        act_layout.addWidget(self._progress)

        status_row = QHBoxLayout()
        self._status_lbl = QLabel("Ready — select a Windows ISO and target USB drive.")
        self._status_lbl.setObjectName("Muted")
        self._status_lbl.setWordWrap(True)
        status_row.addWidget(self._status_lbl, 1)

        self._log_toggle_btn = QPushButton("Show Log ▾")
        self._log_toggle_btn.setObjectName("LinkButton")
        self._log_toggle_btn.clicked.connect(self._toggle_log)
        status_row.addWidget(self._log_toggle_btn)
        act_layout.addLayout(status_row)

        self._log_view = QPlainTextEdit()
        self._log_view.setObjectName("LogView")
        self._log_view.setReadOnly(True)
        self._log_view.setMaximumBlockCount(1000)
        self._log_view.setMinimumHeight(130)
        self._log_view.hide()
        act_layout.addWidget(self._log_view)

        body.addWidget(act_card)
        body.addStretch(1)

        root_layout.addWidget(content, 1)
        self.setCentralWidget(root)

    def dragEnterEvent(self, event: QDragEnterEvent | None) -> None:
        if event and event.mimeData() and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(".iso"):
                    event.acceptProposedAction()
                    return
        if event:
            event.ignore()

    def dropEvent(self, event: QDropEvent | None) -> None:
        if event and event.mimeData() and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if url.isLocalFile() and local.lower().endswith(".iso"):
                    self.load_iso(Path(local))
                    event.acceptProposedAction()
                    return
        if event:
            event.ignore()

    def _update_readiness_badge(self) -> None:
        required_missing = [
            name
            for name, ok in self._tools_status.items()
            if name not in ("7z", "grub-bios") and not ok
        ]
        if required_missing:
            _set_badge(self._ready_badge, f"Missing: {', '.join(required_missing)}", "error")
        else:
            _set_badge(self._ready_badge, "System Ready", "ok")

    def _update_boot_mode_hint(self) -> None:
        mode = self._mode_combo.currentData()
        if mode == "GPT":
            self._mode_hint_lbl.setText(
                "GPT + FAT32 works natively with UEFI and Secure Boot enabled. Oversized install.wim (>4 GiB) is split automatically."
            )
        else:
            grub_note = (
                "GRUB BIOS chainloader will be installed."
                if self._tools_status.get("grub-bios")
                else "Install grub-pc-bin for Legacy BIOS boot sector support."
            )
            self._mode_hint_lbl.setText(f"MBR + FAT32 for older Legacy BIOS PCs. {grub_note}")

    def _browse_iso(self) -> None:
        start_dir = str(Path.home() / "Downloads")
        if not Path(start_dir).is_dir():
            start_dir = str(Path.home())
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Windows Installation ISO",
            start_dir,
            "ISO Images (*.iso *.ISO);;All Files (*)",
        )
        if file_path:
            self.load_iso(Path(file_path))

    def load_iso(self, iso_path: Path) -> None:
        if self._is_flashing:
            return
        resolved = iso_path.expanduser().resolve()
        if not resolved.is_file():
            QMessageBox.warning(self, __app_name__, f"ISO file not found:\n{resolved}")
            return
        if resolved.suffix.lower() != ".iso":
            QMessageBox.warning(self, __app_name__, "Please select a valid .iso file.")
            return

        self._iso_info = None
        self._iso_name_lbl.setText(resolved.name)
        self._iso_meta_lbl.setText(f"Inspecting ISO contents… ({resolved})")
        _set_badge(self._iso_badge, "Inspecting…", "info")
        self._wim_badge.hide()
        self._label_edit.setText(sanitize_fat32_label(suggest_label_from_iso(resolved)))
        self._update_action_state()

        if self._inspect_worker is not None and self._inspect_worker.isRunning():
            self._inspect_worker.wait(500)

        self._inspect_worker = IsoInspectWorker(resolved, self)
        self._inspect_worker.finished_ok.connect(self._on_iso_inspected)
        self._inspect_worker.failed.connect(self._on_iso_inspect_failed)
        self._inspect_worker.start()

    def _on_iso_inspected(self, info: IsoInfo) -> None:
        self._iso_info = info
        self._iso_name_lbl.setText(f"{info.path.name}  ({format_size_gib(info.file_size_bytes)})")
        detail_parts = [f"Extracted size: {format_size_gib(info.total_extracted_bytes)}"]
        if info.image_rel_path:
            detail_parts.append(
                f"{Path(info.image_rel_path).name}: {format_size_gib(info.image_size_bytes)}"
            )
        if info.note:
            detail_parts.append(info.note)
        self._iso_meta_lbl.setText("  ·  ".join(detail_parts))

        if not info.inspected:
            _set_badge(self._iso_badge, "Unverified", "warn")
            self._wim_badge.hide()
        elif not info.is_windows_iso:
            _set_badge(self._iso_badge, "Not Windows ISO", "error")
            self._wim_badge.hide()
        elif info.unsupported_large_non_wim:
            _set_badge(self._iso_badge, "File > 4 GiB", "error")
            self._wim_badge.hide()
        else:
            _set_badge(self._iso_badge, "Windows ISO", "ok")
            if info.needs_wim_split:
                _set_badge(self._wim_badge, "Auto-Split WIM", "info")
            else:
                _set_badge(self._wim_badge, "FAT32 Ready", "ok")

        self._update_drive_fit_badge()
        self._update_action_state()

    def _on_iso_inspect_failed(self, err: str) -> None:
        self._iso_info = None
        self._iso_meta_lbl.setText(f"Could not read ISO: {err}")
        _set_badge(self._iso_badge, "Invalid ISO", "error")
        self._wim_badge.hide()
        self._update_action_state()

    def _auto_refresh_drives(self) -> None:
        if self._is_flashing:
            return
        self._refresh_drives(silent=True)

    def _refresh_drives(self, silent: bool = False) -> None:
        prev_path = self._selected_drive().path if self._selected_drive() else None
        try:
            drives = detect_usb_drives()
        except Exception as exc:
            if not silent:
                self._status_lbl.setText(f"USB detection failed: {exc}")
            return

        # Skip repainting combo box if nothing changed during background poll
        prev_sig = [(d.path, d.size_bytes, tuple(d.mounted_labels)) for d in self._drives]
        new_sig = [(d.path, d.size_bytes, tuple(d.mounted_labels)) for d in drives]
        if silent and prev_sig == new_sig:
            return

        self._drives = drives
        self._usb_combo.blockSignals(True)
        self._usb_combo.clear()
        restore_idx = 0
        for idx, drv in enumerate(drives):
            self._usb_combo.addItem(drv.display_name, drv.path)
            if drv.path == prev_path:
                restore_idx = idx
        if drives:
            self._usb_combo.setCurrentIndex(restore_idx)
        else:
            self._usb_combo.addItem("No USB flash drives detected", "")
        self._usb_combo.blockSignals(False)

        self._on_drive_changed()

    def _selected_drive(self) -> Optional[UsbDrive]:
        path = self._usb_combo.currentData()
        if not path:
            return None
        for drv in self._drives:
            if drv.path == path:
                return drv
        return None

    def _on_drive_changed(self) -> None:
        drv = self._selected_drive()
        if drv is None:
            self._usb_meta_lbl.setText(
                "Insert a USB flash drive — it will appear automatically. Internal system disks are hidden for safety."
            )
            _set_badge(self._usb_badge, "No USB", "warn")
            self._update_action_state()
            return

        parts = [f"Device: {drv.path}", f"Capacity: {format_size_gib(drv.size_bytes)}"]
        if drv.mounted_labels:
            parts.append(f"Mounted: {', '.join(drv.mounted_labels)} (will auto-unmount)")
        elif drv.partitions:
            parts.append(f"{len(drv.partitions)} existing partition(s)")
        else:
            parts.append("Unpartitioned")
        if drv.read_only:
            parts.append("READ-ONLY")
        self._usb_meta_lbl.setText("  ·  ".join(parts))
        self._update_drive_fit_badge()
        self._update_action_state()

    def _update_drive_fit_badge(self) -> None:
        drv = self._selected_drive()
        if drv is None:
            _set_badge(self._usb_badge, "No USB", "warn")
            return
        if drv.read_only:
            _set_badge(self._usb_badge, "Read-Only", "error")
            return
        if self._iso_info is not None:
            if drv.size_bytes < self._iso_info.required_usb_bytes:
                _set_badge(self._usb_badge, "Too Small", "error")
            else:
                _set_badge(self._usb_badge, f"Ready ({format_size(drv.size_bytes)})", "ok")
        else:
            _set_badge(self._usb_badge, f"Detected ({format_size(drv.size_bytes)})", "info")

    def _update_action_state(self) -> None:
        required_ok = all(
            ok for name, ok in self._tools_status.items() if name not in ("7z", "grub-bios")
        )
        drv = self._selected_drive()
        iso = self._iso_info
        fits = bool(drv and iso and not drv.read_only and drv.size_bytes >= iso.required_usb_bytes)
        iso_ok = bool(iso and iso.is_windows_iso and not iso.unsupported_large_non_wim)

        self._flash_btn.setEnabled(not self._is_flashing and required_ok and iso_ok and fits)
        self._eject_btn.setEnabled(not self._is_flashing and drv is not None)
        self._browse_btn.setEnabled(not self._is_flashing)
        self._refresh_btn.setEnabled(not self._is_flashing)
        self._usb_combo.setEnabled(not self._is_flashing and bool(self._drives))
        self._mode_combo.setEnabled(not self._is_flashing)
        self._label_edit.setEnabled(not self._is_flashing)
        self._bypass_chk.setEnabled(not self._is_flashing)

    def _toggle_log(self) -> None:
        visible = self._log_view.isVisible()
        self._log_view.setVisible(not visible)
        self._log_toggle_btn.setText("Show Log ▾" if visible else "Hide Log ▴")

    def _show_log(self) -> None:
        if not self._log_view.isVisible():
            self._log_view.show()
            self._log_toggle_btn.setText("Hide Log ▴")

    def _append_log(self, text: str) -> None:
        if text:
            self._log_view.appendPlainText(text)

    def _start_flash(self) -> None:
        drv = self._selected_drive()
        iso = self._iso_info
        if drv is None or iso is None:
            return

        boot_mode = str(self._mode_combo.currentData() or "GPT")
        clean_label = sanitize_fat32_label(self._label_edit.text())
        self._label_edit.setText(clean_label)
        bypass_win11 = self._bypass_chk.isChecked()

        split_line = (
            "Yes (install.wim > 4 GiB → install.swm)"
            if iso.needs_wim_split
            else "No (fits directly on FAT32)"
        )
        bypass_line = "Enabled (autounattend.xml)" if bypass_win11 else "Disabled (stock media)"
        mode_desc = "UEFI (GPT + FAT32)" if boot_mode == "GPT" else "Legacy BIOS (MBR + FAT32)"

        confirm = QMessageBox(self)
        confirm.setIcon(QMessageBox.Icon.Warning)
        confirm.setWindowTitle("Confirm Erase & Flash")
        confirm.setText(f"Erase ALL data on {drv.display_name} and flash Windows?")
        confirm.setInformativeText(
            f"ISO:          {iso.path.name} ({format_size_gib(iso.file_size_bytes)})\n"
            f"Target USB:   {drv.label_text} ({drv.path})\n"
            f"Boot Mode:    {mode_desc}\n"
            f"Volume Label: {clean_label}\n"
            f"WIM Split:    {split_line}\n"
            f"Win11 Bypass: {bypass_line}\n\n"
            "This permanently deletes everything currently on the selected USB drive."
        )
        flash_confirm_btn = confirm.addButton("Erase && Flash USB", QMessageBox.ButtonRole.AcceptRole)
        confirm.addButton(QMessageBox.StandardButton.Cancel)
        confirm.exec()
        if confirm.clickedButton() is not flash_confirm_btn:
            return

        self._is_flashing = True
        self._log_view.clear()
        self._progress.setValue(0)
        self._progress.setFormat("Starting… %p%")
        self._status_lbl.setText("Requesting administrator permission…")
        self._update_action_state()

        self._flash_worker = FlashWorker(
            iso_path=iso.path,
            drive=drv,
            boot_mode=boot_mode,
            volume_label=clean_label,
            bypass_win11=bypass_win11,
            parent=self,
        )
        self._flash_worker.event_emitted.connect(self._on_flash_event)
        self._flash_worker.finished_flash.connect(self._on_flash_finished)
        self._flash_worker.start()

    def _on_flash_event(self, event: FlashEvent) -> None:
        if event.kind == "step":
            self._status_lbl.setText(event.text)
            self._append_log(f"==> {event.text}")
        elif event.kind == "progress" and event.percent is not None:
            self._progress.setValue(event.percent)
            self._progress.setFormat(f"{event.percent}%")
        elif event.kind == "done":
            self._progress.setValue(100)
            self._progress.setFormat("Complete (100%)")
            self._status_lbl.setText(event.text)
            self._append_log(f"[OK] {event.text}")
        elif event.kind == "error":
            self._status_lbl.setText(f"Error: {event.text}")
            self._append_log(f"[ERROR] {event.text}")
        elif event.text:
            self._append_log(event.text)

    def _on_flash_finished(self, rc: int, output: str) -> None:
        self._is_flashing = False
        self._refresh_drives(silent=False)
        self._update_action_state()

        if rc == 0:
            self._progress.setValue(100)
            self._progress.setFormat("Complete (100%)")
            self._status_lbl.setText("Done! Your Windows installation USB is ready — you can safely eject it.")
            QMessageBox.information(
                self,
                __app_name__,
                "Windows bootable USB created and verified successfully!\n\n"
                "Click 'Safely Eject' before unplugging the drive.",
            )
            return

        # Polkit dismissal returns 126 or 127
        if rc in (126, 127) and "dismissed" in output.lower():
            self._progress.setFormat("Cancelled")
            self._status_lbl.setText("Authentication cancelled — USB drive was not modified.")
            return

        self._show_log()
        self._progress.setFormat("Failed")
        last_line = ""
        for line in reversed(output.splitlines()):
            clean = line.strip()
            if clean:
                last_line = clean.replace("[ERROR] ", "")
                break
        if not last_line:
            last_line = f"Helper exited with code {rc}."
        self._status_lbl.setText(f"Flash failed: {last_line}")
        QMessageBox.critical(
            self,
            __app_name__,
            f"Flashing failed (exit code {rc}):\n\n{last_line}\n\nCheck the log panel for details.",
        )

    def _eject_selected_drive(self) -> None:
        drv = self._selected_drive()
        if drv is None or self._is_flashing:
            return
        try:
            safely_eject_drive(drv)
            self._status_lbl.setText(f"Safely ejected {drv.label_text} ({drv.path}). You can unplug it now.")
            self._refresh_drives(silent=False)
        except Exception as exc:
            QMessageBox.warning(self, __app_name__, f"Could not eject {drv.path}:\n{exc}")

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._is_flashing:
            QMessageBox.warning(
                self,
                __app_name__,
                "Flashing is currently in progress. Please wait for it to finish before closing.",
            )
            event.ignore()
            return
        super().closeEvent(event)


def launch_gui(initial_iso: Optional[Path] = None) -> int:
    """Start the PyQt6 application."""
    app = QApplication.instance() or QApplication([])
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("win-usb-flasher")
    app.setStyleSheet(DARK_STYLESHEET)

    window = MainWindow(initial_iso=initial_iso)
    window.show()
    return app.exec()
