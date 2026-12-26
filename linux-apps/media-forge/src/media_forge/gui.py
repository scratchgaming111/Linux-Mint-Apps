"""PyQt6 desktop GUI for Media Forge."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import shutil
import subprocess
import sys

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QDragEnterEvent, QDropEvent, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .engine import (
    ALL_MEDIA_EXTS,
    PRESETS,
    ConvertOptions,
    MediaInfo,
    convert_file,
    human_size,
    probe_media,
)
from .theme import DARK_STYLESHEET


class ConvertWorker(QThread):
    row_progress = pyqtSignal(int, float)
    row_status = pyqtSignal(int, str, str)  # row, status text, kind (ok|warn|err|info)
    log_line = pyqtSignal(str)
    all_done = pyqtSignal(int, int)  # ok_count, fail_count

    def __init__(self, jobs: list[tuple[int, Path]], opts: ConvertOptions):
        super().__init__()
        self.jobs = jobs
        self.opts = opts
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        ok = 0
        fail = 0
        for row, path in self.jobs:
            if self._cancelled:
                self.row_status.emit(row, "Cancelled", "warn")
                continue
            self.row_status.emit(row, "Converting…", "info")
            try:
                out = convert_file(
                    path,
                    self.opts,
                    progress_cb=lambda pct, r=row: self.row_progress.emit(r, pct),
                    log_cb=self.log_line.emit,
                    cancel_check=lambda: self._cancelled,
                )
                out_size = human_size(out.stat().st_size) if out.exists() else "?"
                self.row_status.emit(row, f"Done ({out_size})", "ok")
                self.log_line.emit(f"✓ Saved: {out} ({out_size})")
                ok += 1
            except Exception as exc:
                self.row_status.emit(row, f"Failed: {exc}", "err")
                self.log_line.emit(f"✗ Error ({path.name}): {exc}")
                fail += 1
        self.all_done.emit(ok, fail)


class DropTable(QTableWidget):
    files_dropped = pyqtSignal(list)

    def __init__(self) -> None:
        super().__init__(0, 6)
        self.setAcceptDrops(True)
        self.setHorizontalHeaderLabels(["File", "Type", "Size", "Details", "Progress", "Status"])
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.verticalHeader().setVisible(False)
        hdr = self.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4, 5):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        paths: list[Path] = []
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_file():
                paths.append(p)
            elif p.is_dir():
                for child in sorted(p.rglob("*")):
                    if child.is_file() and child.suffix.lower() in ALL_MEDIA_EXTS:
                        paths.append(child)
        if paths:
            self.files_dropped.emit(paths)
        event.acceptProposedAction()


class MediaForgeWindow(QMainWindow):
    def __init__(self, initial_files: list[str] | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.setWindowIcon(QIcon.fromTheme("media-forge"))
        self.resize(1120, 720)
        self.setStyleSheet(DARK_STYLESHEET)

        self.items: list[MediaInfo] = []
        self.worker: ConvertWorker | None = None
        self.last_output_dir: Path | None = None

        root = QWidget()
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.setCentralWidget(root)

        # Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("SideBar")
        sidebar.setFixedWidth(220)
        sb_layout = QVBoxLayout(sidebar)
        sb_layout.setContentsMargins(14, 18, 14, 14)
        sb_layout.setSpacing(8)

        title = QLabel(__app_name__)
        title.setObjectName("Title")
        subtitle = QLabel("Offline Media Converter")
        subtitle.setObjectName("Muted")
        sb_layout.addWidget(title)
        sb_layout.addWidget(subtitle)
        sb_layout.addSpacing(10)

        self.nav_buttons: list[QPushButton] = []
        for idx, label in enumerate(["Queue & Convert", "Presets & Options", "Conversion Log"]):
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb_layout.addWidget(btn)
            self.nav_buttons.append(btn)

        sb_layout.addStretch(1)

        ff_ok = bool(shutil.which("ffmpeg"))
        self.badge_ffmpeg = QLabel("ffmpeg: ready" if ff_ok else "ffmpeg: missing")
        self.badge_ffmpeg.setObjectName("BadgeOk" if ff_ok else "BadgeError")
        sb_layout.addWidget(self.badge_ffmpeg)

        badge_ver = QLabel(f"v{__version__} · offline")
        badge_ver.setObjectName("Muted")
        sb_layout.addWidget(badge_ver)

        root_layout.addWidget(sidebar)

        # Main stack
        self.stack = QStackedWidget()
        root_layout.addWidget(self.stack, 1)

        self.stack.addWidget(self._build_queue_page())
        self.stack.addWidget(self._build_options_page())
        self.stack.addWidget(self._build_log_page())
        self._switch_page(0)

        if initial_files:
            self.add_paths([Path(p) for p in initial_files])

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", "true" if i == idx else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _build_queue_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        # Header + quick preset bar
        hdr_card = QFrame()
        hdr_card.setObjectName("Card")
        hdr = QHBoxLayout(hdr_card)
        hdr.setContentsMargins(14, 12, 14, 12)

        hdr.addWidget(QLabel("Preset:"))
        self.combo_preset = QComboBox()
        for pid, preset in PRESETS.items():
            self.combo_preset.addItem(f"{preset.label} [{preset.ext}]", pid)
        self.combo_preset.currentIndexChanged.connect(self._on_preset_changed)
        hdr.addWidget(self.combo_preset, 1)

        self.lbl_preset_desc = QLabel("")
        self.lbl_preset_desc.setObjectName("Muted")
        hdr.addWidget(self.lbl_preset_desc, 1)
        lay.addWidget(hdr_card)

        # Toolbar
        tools = QHBoxLayout()
        btn_add = QPushButton("Add Files…")
        btn_add.clicked.connect(self._pick_files)
        btn_add_dir = QPushButton("Add Folder…")
        btn_add_dir.clicked.connect(self._pick_folder)
        btn_remove = QPushButton("Remove Selected")
        btn_remove.clicked.connect(self._remove_selected)
        btn_clear = QPushButton("Clear Queue")
        btn_clear.clicked.connect(self._clear_queue)
        tools.addWidget(btn_add)
        tools.addWidget(btn_add_dir)
        tools.addWidget(btn_remove)
        tools.addWidget(btn_clear)
        tools.addStretch(1)

        self.lbl_queue_count = QLabel("0 files queued")
        self.lbl_queue_count.setObjectName("Muted")
        tools.addWidget(self.lbl_queue_count)
        lay.addLayout(tools)

        # Drop table
        self.table = DropTable()
        self.table.files_dropped.connect(self.add_paths)
        lay.addWidget(self.table, 1)

        hint = QLabel("Drag & drop video, audio, or image files (or whole folders) into the table above.")
        hint.setObjectName("Muted")
        lay.addWidget(hint)

        # Bottom action bar
        action_card = QFrame()
        action_card.setObjectName("Card")
        act = QHBoxLayout(action_card)
        act.setContentsMargins(14, 10, 14, 10)

        self.overall_bar = QProgressBar()
        self.overall_bar.setValue(0)
        act.addWidget(self.overall_bar, 1)

        self.btn_open_out = QPushButton("Open Output Folder")
        self.btn_open_out.clicked.connect(self._open_output_dir)
        act.addWidget(self.btn_open_out)

        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("Danger")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_jobs)
        act.addWidget(self.btn_cancel)

        self.btn_start = QPushButton("Convert Queue")
        self.btn_start.setObjectName("Primary")
        self.btn_start.clicked.connect(self._start_jobs)
        act.addWidget(self.btn_start)

        lay.addWidget(action_card)
        self._on_preset_changed()
        return page

    def _build_options_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(14)

        title = QLabel("Presets & Conversion Options")
        title.setObjectName("Title")
        lay.addWidget(title)

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(18, 16, 18, 16)
        form.setSpacing(12)

        out_row = QHBoxLayout()
        self.edit_out_dir = QLineEdit()
        self.edit_out_dir.setPlaceholderText("Same folder as each source file")
        btn_browse = QPushButton("Browse…")
        btn_browse.clicked.connect(self._pick_output_dir)
        out_row.addWidget(self.edit_out_dir, 1)
        out_row.addWidget(btn_browse)
        form.addRow("Output folder:", out_row)

        self.edit_suffix = QLineEdit("_converted")
        form.addRow("Filename suffix:", self.edit_suffix)

        self.spin_target_mb = QDoubleSpinBox()
        self.spin_target_mb.setRange(0.5, 4096.0)
        self.spin_target_mb.setValue(10.0)
        self.spin_target_mb.setSuffix(" MB")
        form.addRow("Target size (Target Size preset):", self.spin_target_mb)

        self.spin_max_dim = QSpinBox()
        self.spin_max_dim.setRange(0, 7680)
        self.spin_max_dim.setSingleStep(100)
        self.spin_max_dim.setSpecialValueText("Keep original")
        self.spin_max_dim.setSuffix(" px")
        form.addRow("Max width / height:", self.spin_max_dim)

        q_row = QHBoxLayout()
        self.slider_quality = QSlider(Qt.Orientation.Horizontal)
        self.slider_quality.setRange(10, 100)
        self.slider_quality.setValue(85)
        self.lbl_quality = QLabel("85%")
        self.slider_quality.valueChanged.connect(lambda v: self.lbl_quality.setText(f"{v}%"))
        q_row.addWidget(self.slider_quality, 1)
        q_row.addWidget(self.lbl_quality)
        form.addRow("Image quality (JPEG / WebP):", q_row)

        trim_row = QHBoxLayout()
        self.edit_start = QLineEdit()
        self.edit_start.setPlaceholderText("Start (e.g. 00:00:05)")
        self.edit_end = QLineEdit()
        self.edit_end.setPlaceholderText("End (e.g. 00:00:25)")
        trim_row.addWidget(self.edit_start)
        trim_row.addWidget(self.edit_end)
        form.addRow("Trim video/audio:", trim_row)

        gif_row = QHBoxLayout()
        self.spin_gif_width = QSpinBox()
        self.spin_gif_width.setRange(120, 1920)
        self.spin_gif_width.setValue(480)
        self.spin_gif_width.setSuffix(" px")
        self.spin_gif_fps = QSpinBox()
        self.spin_gif_fps.setRange(1, 30)
        self.spin_gif_fps.setValue(12)
        self.spin_gif_fps.setSuffix(" fps")
        gif_row.addWidget(QLabel("Width:"))
        gif_row.addWidget(self.spin_gif_width)
        gif_row.addSpacing(12)
        gif_row.addWidget(QLabel("FPS:"))
        gif_row.addWidget(self.spin_gif_fps)
        gif_row.addStretch(1)
        form.addRow("GIF settings:", gif_row)

        self.chk_strip = QCheckBox("Strip metadata (EXIF, tags, GPS)")
        self.chk_normalize = QCheckBox("Normalize audio loudness (EBU R128)")
        self.chk_overwrite = QCheckBox("Overwrite existing output files")
        form.addRow("", self.chk_strip)
        form.addRow("", self.chk_normalize)
        form.addRow("", self.chk_overwrite)

        lay.addWidget(card)
        lay.addStretch(1)
        return page

    def _build_log_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        top = QHBoxLayout()
        t = QLabel("Conversion Log")
        t.setObjectName("Title")
        btn_clear_log = QPushButton("Clear Log")
        btn_clear_log.clicked.connect(lambda: self.log_view.clear())
        top.addWidget(t)
        top.addStretch(1)
        top.addWidget(btn_clear_log)
        lay.addLayout(top)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        lay.addWidget(self.log_view, 1)
        return page

    def _on_preset_changed(self) -> None:
        pid = self.combo_preset.currentData()
        if pid in PRESETS:
            self.lbl_preset_desc.setText(PRESETS[pid].description)

    def _gather_options(self) -> ConvertOptions:
        out_text = self.edit_out_dir.text().strip()
        return ConvertOptions(
            preset_id=self.combo_preset.currentData(),
            output_dir=Path(out_text) if out_text else None,
            target_mb=float(self.spin_target_mb.value()),
            quality=int(self.slider_quality.value()),
            max_dim=int(self.spin_max_dim.value()),
            strip_metadata=self.chk_strip.isChecked(),
            normalize_audio=self.chk_normalize.isChecked(),
            start_time=self.edit_start.text().strip(),
            end_time=self.edit_end.text().strip(),
            gif_fps=int(self.spin_gif_fps.value()),
            gif_width=int(self.spin_gif_width.value()),
            suffix=self.edit_suffix.text().strip() or "_converted",
            overwrite=self.chk_overwrite.isChecked(),
        )

    def _pick_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select Media Files")
        if files:
            self.add_paths([Path(f) for f in files])

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder")
        if folder:
            found = [
                p for p in sorted(Path(folder).rglob("*"))
                if p.is_file() and p.suffix.lower() in ALL_MEDIA_EXTS
            ]
            self.add_paths(found)

    def _pick_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder")
        if folder:
            self.edit_out_dir.setText(folder)

    def add_paths(self, paths: list[Path]) -> None:
        existing = {i.path.resolve() for i in self.items}
        added = 0
        for p in paths:
            if not p.is_file() or p.resolve() in existing:
                continue
            info = probe_media(p)
            self.items.append(info)
            existing.add(p.resolve())
            row = self.table.rowCount()
            self.table.insertRow(row)
            name_item = QTableWidgetItem(p.name)
            name_item.setToolTip(str(p))
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, QTableWidgetItem(info.kind.upper()))
            self.table.setItem(row, 2, QTableWidgetItem(human_size(info.size_bytes)))
            details = f"{info.resolution} · {info.duration_text} · {info.codec}" if info.codec else info.resolution
            self.table.setItem(row, 3, QTableWidgetItem(details))

            bar = QProgressBar()
            bar.setValue(0)
            bar.setMinimumWidth(110)
            self.table.setCellWidget(row, 4, bar)

            status = QTableWidgetItem("Ready")
            status.setForeground(QColor("#94a3b8"))
            self.table.setItem(row, 5, status)
            added += 1
        self.lbl_queue_count.setText(f"{len(self.items)} file{'s' if len(self.items) != 1 else ''} queued")
        if added:
            self.log_view.appendPlainText(f"Added {added} file(s) to queue.")

    def _remove_selected(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)
            del self.items[r]
        self.lbl_queue_count.setText(f"{len(self.items)} file{'s' if len(self.items) != 1 else ''} queued")

    def _clear_queue(self) -> None:
        if self.worker and self.worker.isRunning():
            return
        self.table.setRowCount(0)
        self.items.clear()
        self.overall_bar.setValue(0)
        self.lbl_queue_count.setText("0 files queued")

    def _start_jobs(self) -> None:
        if not self.items:
            QMessageBox.information(self, __app_name__, "Add at least one file to convert.")
            return
        opts = self._gather_options()
        preset = PRESETS[opts.preset_id]
        if preset.kind != "image" and not shutil.which("ffmpeg"):
            QMessageBox.warning(self, __app_name__, "ffmpeg is required for video/audio conversion.")
            return

        self.last_output_dir = opts.output_dir or self.items[0].path.parent
        jobs = [(row, info.path) for row, info in enumerate(self.items)]
        self.overall_bar.setValue(0)
        self.btn_start.setEnabled(False)
        self.btn_cancel.setEnabled(True)

        self.worker = ConvertWorker(jobs, opts)
        self.worker.row_progress.connect(self._on_row_progress)
        self.worker.row_status.connect(self._on_row_status)
        self.worker.log_line.connect(self.log_view.appendPlainText)
        self.worker.all_done.connect(self._on_all_done)
        self.worker.start()

    def _cancel_jobs(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.log_view.appendPlainText("Cancellation requested…")

    def _on_row_progress(self, row: int, pct: float) -> None:
        bar = self.table.cellWidget(row, 4)
        if isinstance(bar, QProgressBar):
            bar.setValue(int(pct))
        total = max(1, self.table.rowCount())
        sum_pct = 0
        for r in range(total):
            w = self.table.cellWidget(r, 4)
            if isinstance(w, QProgressBar):
                sum_pct += w.value()
        self.overall_bar.setValue(int(sum_pct / total))

    def _on_row_status(self, row: int, text: str, kind: str) -> None:
        colors = {"ok": "#4ade80", "warn": "#fbbf24", "err": "#fb7185", "info": "#7dcfff"}
        item = self.table.item(row, 5)
        if item:
            item.setText(text)
            item.setForeground(QColor(colors.get(kind, "#e2e8f0")))
        if kind == "ok":
            self._on_row_progress(row, 100.0)

    def _on_all_done(self, ok: int, fail: int) -> None:
        self.btn_start.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.log_view.appendPlainText(f"Batch complete: {ok} succeeded, {fail} failed.")

    def _open_output_dir(self) -> None:
        target = self.last_output_dir
        if not target and self.edit_out_dir.text().strip():
            target = Path(self.edit_out_dir.text().strip())
        if not target and self.items:
            target = self.items[0].path.parent
        if target and target.exists():
            subprocess.Popen(["xdg-open", str(target)])


def run_gui(initial_files: list[str] | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    win = MediaForgeWindow(initial_files)
    win.show()
    return app.exec()
