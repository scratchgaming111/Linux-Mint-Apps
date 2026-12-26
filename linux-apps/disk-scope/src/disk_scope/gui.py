"""PyQt6 desktop GUI with custom interactive QPainter treemap for Disk Scope."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import subprocess
import sys

from PyQt6.QtCore import QRectF, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QMouseEvent, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .scanner import (
    CacheTarget,
    DirEntryInfo,
    DuplicateGroup,
    ScanResult,
    clear_cache_target,
    discover_cache_targets,
    find_duplicates,
    human_size,
    list_mounts,
    move_to_trash,
    scan_directory,
)
from .theme import DARK_STYLESHEET

TREEMAP_PALETTE = [
    "#3b5b92", "#2d6a6a", "#5f4b8b", "#2f5f8f",
    "#3f6a4f", "#7a5230", "#4b5b8c", "#2d5d7b",
    "#6b4e71", "#3a6b6e",
]


class TreemapWidget(QWidget):
    """Interactive slice-and-dice treemap rendered with QPainter."""

    item_clicked = pyqtSignal(object)  # DirEntryInfo
    item_activated = pyqtSignal(object)  # DirEntryInfo (double click)

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self._root: DirEntryInfo | None = None
        self._rects: list[tuple[QRectF, DirEntryInfo, QColor]] = []
        self._hovered: DirEntryInfo | None = None

    def set_node(self, node: DirEntryInfo | None) -> None:
        self._root = node
        self._hovered = None
        self._recompute()
        self.update()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._recompute()

    def _recompute(self) -> None:
        self._rects.clear()
        if not self._root or not self._root.children:
            return
        items = [c for c in self._root.children if c.size_bytes > 0][:36]
        if not items:
            return
        rect = QRectF(4, 4, max(10, self.width() - 8), max(10, self.height() - 8))
        self._layout_slice(items, rect, 0)

    def _layout_slice(self, items: list[DirEntryInfo], rect: QRectF, color_offset: int) -> None:
        if not items or rect.width() < 2 or rect.height() < 2:
            return
        total = sum(i.size_bytes for i in items)
        if total <= 0:
            return
        if len(items) == 1:
            color = QColor(TREEMAP_PALETTE[color_offset % len(TREEMAP_PALETTE)])
            self._rects.append((rect, items[0], color))
            return

        # Binary split balancing weight
        half = total / 2.0
        acc = 0
        split = 1
        for idx, it in enumerate(items):
            acc += it.size_bytes
            if acc >= half and idx < len(items) - 1:
                split = idx + 1
                break
        left_items = items[:split]
        right_items = items[split:]
        ratio = sum(i.size_bytes for i in left_items) / total

        if rect.width() >= rect.height():
            lw = rect.width() * ratio
            r1 = QRectF(rect.x(), rect.y(), lw, rect.height())
            r2 = QRectF(rect.x() + lw, rect.y(), rect.width() - lw, rect.height())
        else:
            lh = rect.height() * ratio
            r1 = QRectF(rect.x(), rect.y(), rect.width(), lh)
            r2 = QRectF(rect.x(), rect.y() + lh, rect.width(), rect.height() - lh)

        self._layout_slice(left_items, r1, color_offset)
        self._layout_slice(right_items, r2, color_offset + len(left_items))

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#141722"))
        if not self._rects:
            p.setPen(QColor("#94a3b8"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Run a scan to visualize storage layout.")
            return

        font = QFont(p.font())
        font.setPointSize(9)
        font.setBold(True)
        p.setFont(font)

        for rect, info, color in self._rects:
            inner = rect.adjusted(1.5, 1.5, -1.5, -1.5)
            is_hov = self._hovered is info
            fill = color.lighter(125) if is_hov else color
            p.setBrush(fill)
            pen = QPen(QColor("#7dcfff") if is_hov else QColor("#161822"), 2 if is_hov else 1)
            p.setPen(pen)
            p.drawRoundedRect(inner, 4, 4)

            if inner.width() >= 68 and inner.height() >= 34:
                p.setPen(QColor("#f8fafc"))
                label = f"{info.name}\n{human_size(info.size_bytes)}"
                p.drawText(
                    inner.adjusted(6, 4, -6, -4),
                    Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                    label,
                )

    def _hit(self, pos) -> DirEntryInfo | None:
        for rect, info, _ in self._rects:
            if rect.contains(pos):
                return info
        return None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        hit = self._hit(event.position())
        if hit is not self._hovered:
            self._hovered = hit
            self.setToolTip(
                f"{hit.path}\n{human_size(hit.size_bytes)} ({hit.file_count} files)" if hit else ""
            )
            self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        hit = self._hit(event.position())
        if hit:
            self.item_clicked.emit(hit)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        hit = self._hit(event.position())
        if hit:
            self.item_activated.emit(hit)


class ScanWorker(QThread):
    progress = pyqtSignal(int, int, str)
    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, target: Path, one_fs: bool):
        super().__init__()
        self.target = target
        self.one_fs = one_fs
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            res = scan_directory(
                self.target,
                one_filesystem=self.one_fs,
                progress_cb=lambda f, b, p: self.progress.emit(f, b, p),
                cancel_check=lambda: self._cancel,
            )
            self.finished_ok.emit(res)
        except Exception as exc:
            self.failed.emit(str(exc))


class DupeWorker(QThread):
    progress = pyqtSignal(str)
    finished_ok = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, target: Path, min_size: int):
        super().__init__()
        self.target = target
        self.min_size = min_size
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            groups = find_duplicates(
                self.target,
                min_size=self.min_size,
                progress_cb=self.progress.emit,
                cancel_check=lambda: self._cancel,
            )
            self.finished_ok.emit(groups)
        except Exception as exc:
            self.failed.emit(str(exc))


class DiskScopeWindow(QMainWindow):
    def __init__(self, initial_path: str | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.setWindowIcon(QIcon.fromTheme("disk-scope"))
        self.resize(1160, 740)
        self.setStyleSheet(DARK_STYLESHEET)

        self.scan_result: ScanResult | None = None
        self.dupe_groups: list[DuplicateGroup] = []
        self.cache_targets: list[CacheTarget] = []
        self.scan_worker: ScanWorker | None = None
        self.dupe_worker: DupeWorker | None = None

        root = QWidget()
        root_lay = QHBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)
        self.setCentralWidget(root)

        sidebar = QFrame()
        sidebar.setObjectName("SideBar")
        sidebar.setFixedWidth(220)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 18, 14, 14)
        sb.setSpacing(8)

        t = QLabel(__app_name__)
        t.setObjectName("Title")
        sub = QLabel("Storage & Duplicate Cleaner")
        sub.setObjectName("Muted")
        sb.addWidget(t)
        sb.addWidget(sub)
        sb.addSpacing(10)

        self.nav_buttons: list[QPushButton] = []
        for idx, name in enumerate(["Overview & Map", "Folder Tree", "Largest Files", "Duplicates", "Cache Cleaner"]):
            btn = QPushButton(name)
            btn.setObjectName("NavBtn")
            btn.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
            sb.addWidget(btn)
            self.nav_buttons.append(btn)

        sb.addStretch(1)
        badge = QLabel(f"v{__version__} · offline")
        badge.setObjectName("BadgeInfo")
        sb.addWidget(badge)
        root_lay.addWidget(sidebar)

        # Right side: top bar + stack
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(16, 14, 16, 14)
        right_lay.setSpacing(10)

        bar = QFrame()
        bar.setObjectName("Card")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(12, 10, 12, 10)
        self.edit_path = QLineEdit(initial_path or str(Path.home()))
        btn_browse = QPushButton("Browse…")
        btn_browse.clicked.connect(self._browse_path)
        self.chk_one_fs = QCheckBox("Same filesystem")
        self.chk_one_fs.setChecked(True)
        self.btn_scan = QPushButton("Scan Now")
        self.btn_scan.setObjectName("Primary")
        self.btn_scan.clicked.connect(self._start_scan)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setObjectName("Danger")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop_workers)
        bl.addWidget(QLabel("Target:"))
        bl.addWidget(self.edit_path, 1)
        bl.addWidget(btn_browse)
        bl.addWidget(self.chk_one_fs)
        bl.addWidget(self.btn_scan)
        bl.addWidget(self.btn_stop)
        right_lay.addWidget(bar)

        self.stack = QStackedWidget()
        right_lay.addWidget(self.stack, 1)

        self.lbl_status = QLabel("Ready — choose a folder and click Scan Now.")
        self.lbl_status.setObjectName("Muted")
        right_lay.addWidget(self.lbl_status)

        root_lay.addWidget(right, 1)

        self.stack.addWidget(self._build_overview_page())
        self.stack.addWidget(self._build_tree_page())
        self.stack.addWidget(self._build_largest_page())
        self.stack.addWidget(self._build_dupes_page())
        self.stack.addWidget(self._build_cache_page())
        self._switch_page(0)
        self._refresh_mounts()
        self._refresh_caches()

    def _switch_page(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", "true" if i == idx else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _build_overview_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # Stats row
        stats = QHBoxLayout()
        self.lbl_stat_size = self._stat_card(stats, "Scanned Size", "—")
        self.lbl_stat_files = self._stat_card(stats, "Total Files", "—")
        self.lbl_stat_dirs = self._stat_card(stats, "Directories", "—")
        self.lbl_stat_skipped = self._stat_card(stats, "Skipped", "—")
        lay.addLayout(stats)

        # Treemap card
        map_card = QFrame()
        map_card.setObjectName("Card")
        ml = QVBoxLayout(map_card)
        ml.setContentsMargins(12, 10, 12, 12)
        hdr = QHBoxLayout()
        lbl = QLabel("Storage Treemap (double-click a folder to drill down)")
        lbl.setObjectName("SectionTitle")
        btn_up = QPushButton("Up One Level")
        btn_up.clicked.connect(self._treemap_up)
        hdr.addWidget(lbl)
        hdr.addStretch(1)
        hdr.addWidget(btn_up)
        ml.addLayout(hdr)
        self.treemap = TreemapWidget()
        self.treemap.item_clicked.connect(self._on_treemap_click)
        self.treemap.item_activated.connect(self._on_treemap_activate)
        ml.addWidget(self.treemap, 1)
        lay.addWidget(map_card, 2)

        # Bottom split: categories + drives
        bottom = QHBoxLayout()
        cat_card = QFrame()
        cat_card.setObjectName("Card")
        cl = QVBoxLayout(cat_card)
        cl_t = QLabel("Breakdown by Category")
        cl_t.setObjectName("SectionTitle")
        cl.addWidget(cl_t)
        self.tbl_cats = QTableWidget(0, 3)
        self.tbl_cats.setHorizontalHeaderLabels(["Category", "Size", "Share"])
        self.tbl_cats.verticalHeader().setVisible(False)
        self.tbl_cats.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        cl.addWidget(self.tbl_cats)
        bottom.addWidget(cat_card, 1)

        drv_card = QFrame()
        drv_card.setObjectName("Card")
        dl = QVBoxLayout(drv_card)
        dl_t = QLabel("Local Drives")
        dl_t.setObjectName("SectionTitle")
        dl.addWidget(dl_t)
        self.drv_container = QVBoxLayout()
        dl.addLayout(self.drv_container)
        dl.addStretch(1)
        bottom.addWidget(drv_card, 1)

        lay.addLayout(bottom, 1)
        return page

    def _stat_card(self, parent_layout: QHBoxLayout, label: str, val: str) -> QLabel:
        card = QFrame()
        card.setObjectName("Card")
        vl = QVBoxLayout(card)
        vl.setContentsMargins(14, 10, 14, 10)
        l_top = QLabel(label)
        l_top.setObjectName("Muted")
        l_val = QLabel(val)
        l_val.setObjectName("StatValue")
        vl.addWidget(l_top)
        vl.addWidget(l_val)
        parent_layout.addWidget(card, 1)
        return l_val

    def _build_tree_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Size", "Share", "Files"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.setAlternatingRowColors(True)
        lay.addWidget(self.tree, 1)

        row = QHBoxLayout()
        btn_open = QPushButton("Open in File Manager")
        btn_open.clicked.connect(self._open_selected_tree)
        btn_trash = QPushButton("Move to Trash")
        btn_trash.setObjectName("Danger")
        btn_trash.clicked.connect(self._trash_selected_tree)
        row.addStretch(1)
        row.addWidget(btn_open)
        row.addWidget(btn_trash)
        lay.addLayout(row)
        return page

    def _build_largest_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.tbl_largest = QTableWidget(0, 3)
        self.tbl_largest.setHorizontalHeaderLabels(["Size", "Modified", "Path"])
        self.tbl_largest.setAlternatingRowColors(True)
        self.tbl_largest.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_largest.verticalHeader().setVisible(False)
        self.tbl_largest.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl_largest, 1)

        row = QHBoxLayout()
        btn_open = QPushButton("Open Containing Folder")
        btn_open.clicked.connect(self._open_selected_largest)
        btn_trash = QPushButton("Move Selected to Trash")
        btn_trash.setObjectName("Danger")
        btn_trash.clicked.connect(self._trash_selected_largest)
        row.addStretch(1)
        row.addWidget(btn_open)
        row.addWidget(btn_trash)
        lay.addLayout(row)
        return page

    def _build_dupes_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        tools = QHBoxLayout()
        tools.addWidget(QLabel("Min file size (KB):"))
        self.spin_min_kb = QSpinBox()
        self.spin_min_kb.setRange(1, 1024 * 1024)
        self.spin_min_kb.setValue(16)
        tools.addWidget(self.spin_min_kb)
        btn_find = QPushButton("Find Duplicates")
        btn_find.setObjectName("Primary")
        btn_find.clicked.connect(self._start_dupe_scan)
        tools.addWidget(btn_find)
        tools.addStretch(1)
        btn_keep_first = QPushButton("Auto-select Extra Copies")
        btn_keep_first.clicked.connect(self._auto_select_dupes)
        btn_trash = QPushButton("Trash Checked")
        btn_trash.setObjectName("Danger")
        btn_trash.clicked.connect(self._trash_checked_dupes)
        tools.addWidget(btn_keep_first)
        tools.addWidget(btn_trash)
        lay.addLayout(tools)

        self.lbl_dupe_summary = QLabel("Run Find Duplicates to detect byte-identical files (SHA-256).")
        self.lbl_dupe_summary.setObjectName("Muted")
        lay.addWidget(self.lbl_dupe_summary)

        self.tbl_dupes = QTableWidget(0, 4)
        self.tbl_dupes.setHorizontalHeaderLabels(["Select", "Group / Hash", "Size Each", "Path"])
        self.tbl_dupes.verticalHeader().setVisible(False)
        self.tbl_dupes.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl_dupes, 1)
        return page

    def _build_cache_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.lbl_cache_total = QLabel("Reclaimable: —")
        self.lbl_cache_total.setObjectName("SectionTitle")
        btn_rescan = QPushButton("Refresh Caches")
        btn_rescan.clicked.connect(self._refresh_caches)
        btn_clean = QPushButton("Clean Checked Caches")
        btn_clean.setObjectName("Danger")
        btn_clean.clicked.connect(self._clean_checked_caches)
        top.addWidget(self.lbl_cache_total)
        top.addStretch(1)
        top.addWidget(btn_rescan)
        top.addWidget(btn_clean)
        lay.addLayout(top)

        self.tbl_caches = QTableWidget(0, 5)
        self.tbl_caches.setHorizontalHeaderLabels(["Clean", "Cache", "Size", "Files", "Description"])
        self.tbl_caches.verticalHeader().setVisible(False)
        self.tbl_caches.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl_caches, 1)
        return page

    def _refresh_mounts(self) -> None:
        while self.drv_container.count():
            item = self.drv_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for mp, fstype, total, used, free in list_mounts()[:6]:
            pct = int(used / total * 100) if total else 0
            lbl = QLabel(f"{mp} ({fstype}) — {human_size(used)} / {human_size(total)} ({human_size(free)} free)")
            lbl.setObjectName("Muted")
            bar = QProgressBar()
            bar.setValue(pct)
            self.drv_container.addWidget(lbl)
            self.drv_container.addWidget(bar)

    def _refresh_caches(self) -> None:
        self.cache_targets = discover_cache_targets()
        self.tbl_caches.setRowCount(0)
        total = 0
        for row, t in enumerate(self.cache_targets):
            total += t.size_bytes
            self.tbl_caches.insertRow(row)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            # Don't pre-check browser caches or Trash unexpectedly
            precheck = t.name in {"Thumbnail Cache", "pip Cache", "Mesa Shader Cache"}
            chk.setCheckState(Qt.CheckState.Checked if precheck else Qt.CheckState.Unchecked)
            self.tbl_caches.setItem(row, 0, chk)
            self.tbl_caches.setItem(row, 1, QTableWidgetItem(t.name))
            self.tbl_caches.setItem(row, 2, QTableWidgetItem(human_size(t.size_bytes)))
            self.tbl_caches.setItem(row, 3, QTableWidgetItem(f"{t.file_count:,}"))
            self.tbl_caches.setItem(row, 4, QTableWidgetItem(f"{t.description} ({t.path})"))
        self.lbl_cache_total.setText(f"Reclaimable user caches: {human_size(total)}")

    def _clean_checked_caches(self) -> None:
        chosen = []
        for row, t in enumerate(self.cache_targets):
            item = self.tbl_caches.item(row, 0)
            if item and item.checkState() == Qt.CheckState.Checked:
                chosen.append(t)
        if not chosen:
            return
        names = "\n".join(f"• {c.name} ({human_size(c.size_bytes)})" for c in chosen)
        reply = QMessageBox.question(
            self, __app_name__, f"Delete contents of these cache folders?\n\n{names}",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        freed = sum(clear_cache_target(c) for c in chosen)
        self.lbl_status.setText(f"Cleaned {len(chosen)} cache(s) — freed {human_size(freed)}.")
        self._refresh_caches()

    def _browse_path(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose Folder to Scan", self.edit_path.text())
        if folder:
            self.edit_path.setText(folder)

    def _start_scan(self) -> None:
        target = Path(self.edit_path.text().strip()).expanduser()
        if not target.is_dir():
            QMessageBox.warning(self, __app_name__, f"Not a valid directory: {target}")
            return
        self._stop_workers()
        self.btn_scan.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.lbl_status.setText(f"Scanning {target}…")
        self.scan_worker = ScanWorker(target, self.chk_one_fs.isChecked())
        self.scan_worker.progress.connect(
            lambda f, b, p: self.lbl_status.setText(f"Scanned {f:,} files ({human_size(b)}) — {p}")
        )
        self.scan_worker.finished_ok.connect(self._on_scan_done)
        self.scan_worker.failed.connect(self._on_worker_error)
        self.scan_worker.start()

    def _start_dupe_scan(self) -> None:
        target = Path(self.edit_path.text().strip()).expanduser()
        if not target.is_dir():
            QMessageBox.warning(self, __app_name__, f"Not a valid directory: {target}")
            return
        self._stop_workers()
        self.btn_scan.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.lbl_dupe_summary.setText(f"Scanning {target} for exact duplicates…")
        self.dupe_worker = DupeWorker(target, self.spin_min_kb.value() * 1024)
        self.dupe_worker.progress.connect(self.lbl_dupe_summary.setText)
        self.dupe_worker.finished_ok.connect(self._on_dupes_done)
        self.dupe_worker.failed.connect(self._on_worker_error)
        self.dupe_worker.start()

    def _stop_workers(self) -> None:
        for w in (self.scan_worker, self.dupe_worker):
            if w and w.isRunning():
                w.cancel()
                w.wait(1000)
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)

    def _on_worker_error(self, msg: str) -> None:
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.lbl_status.setText(f"Stopped: {msg}")

    def _on_scan_done(self, res: ScanResult) -> None:
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.scan_result = res
        self.lbl_stat_size.setText(human_size(res.total_bytes))
        self.lbl_stat_files.setText(f"{res.total_files:,}")
        self.lbl_stat_dirs.setText(f"{res.total_dirs:,}")
        self.lbl_stat_skipped.setText(f"{res.skipped_paths:,}")
        self.treemap.set_node(res.root)

        # Categories
        self.tbl_cats.setRowCount(0)
        for row, (cat, sz) in enumerate(res.categories.items()):
            pct = (sz / res.total_bytes * 100) if res.total_bytes else 0.0
            self.tbl_cats.insertRow(row)
            self.tbl_cats.setItem(row, 0, QTableWidgetItem(cat))
            self.tbl_cats.setItem(row, 1, QTableWidgetItem(human_size(sz)))
            self.tbl_cats.setItem(row, 2, QTableWidgetItem(f"{pct:.1f}%"))

        # Tree
        self.tree.clear()
        self._populate_tree(None, res.root, res.total_bytes)
        if self.tree.topLevelItemCount() > 0:
            self.tree.topLevelItem(0).setExpanded(True)

        # Largest files
        self.tbl_largest.setRowCount(0)
        for row, (sz, mt, p) in enumerate(res.largest_files):
            self.tbl_largest.insertRow(row)
            self.tbl_largest.setItem(row, 0, QTableWidgetItem(human_size(sz)))
            dt = datetime.fromtimestamp(mt).strftime("%Y-%m-%d %H:%M")
            self.tbl_largest.setItem(row, 1, QTableWidgetItem(dt))
            self.tbl_largest.setItem(row, 2, QTableWidgetItem(str(p)))

        self.lbl_status.setText(f"Scan complete: {human_size(res.total_bytes)} in {res.total_files:,} files.")

    def _populate_tree(self, parent_item: QTreeWidgetItem | None, node: DirEntryInfo, total_bytes: int) -> None:
        pct = (node.size_bytes / total_bytes * 100) if total_bytes else 0.0
        item = QTreeWidgetItem([node.name, human_size(node.size_bytes), f"{pct:.1f}%", f"{node.file_count:,}"])
        item.setData(0, Qt.ItemDataRole.UserRole, str(node.path))
        if parent_item is None:
            self.tree.addTopLevelItem(item)
        else:
            parent_item.addChild(item)
        for child in node.children[:80]:
            self._populate_tree(item, child, total_bytes)

    def _on_treemap_click(self, info: DirEntryInfo) -> None:
        self.lbl_status.setText(f"{info.path} — {human_size(info.size_bytes)} ({info.file_count:,} files)")

    def _on_treemap_activate(self, info: DirEntryInfo) -> None:
        if info.is_dir:
            self.edit_path.setText(str(info.path))
            self._start_scan()

    def _treemap_up(self) -> None:
        cur = Path(self.edit_path.text().strip()).resolve()
        if cur.parent != cur:
            self.edit_path.setText(str(cur.parent))
            self._start_scan()

    def _open_selected_tree(self) -> None:
        item = self.tree.currentItem()
        if not item:
            return
        p = Path(item.data(0, Qt.ItemDataRole.UserRole))
        target = p if p.is_dir() else p.parent
        if target.exists():
            subprocess.Popen(["xdg-open", str(target)])

    def _trash_selected_tree(self) -> None:
        item = self.tree.currentItem()
        if not item:
            return
        p = Path(item.data(0, Qt.ItemDataRole.UserRole))
        if QMessageBox.question(self, __app_name__, f"Move to Trash?\n\n{p}") != QMessageBox.StandardButton.Yes:
            return
        try:
            move_to_trash(p)
            self.lbl_status.setText(f"Moved to Trash: {p}")
            if item.parent():
                item.parent().removeChild(item)
        except Exception as exc:
            QMessageBox.warning(self, __app_name__, str(exc))

    def _open_selected_largest(self) -> None:
        row = self.tbl_largest.currentRow()
        if row < 0:
            return
        p = Path(self.tbl_largest.item(row, 2).text())
        if p.parent.exists():
            subprocess.Popen(["xdg-open", str(p.parent)])

    def _trash_selected_largest(self) -> None:
        rows = sorted({i.row() for i in self.tbl_largest.selectedIndexes()}, reverse=True)
        if not rows:
            return
        if QMessageBox.question(self, __app_name__, f"Move {len(rows)} selected file(s) to Trash?") != QMessageBox.StandardButton.Yes:
            return
        for r in rows:
            p = Path(self.tbl_largest.item(r, 2).text())
            try:
                move_to_trash(p)
                self.tbl_largest.removeRow(r)
            except Exception as exc:
                QMessageBox.warning(self, __app_name__, f"{p}: {exc}")

    def _on_dupes_done(self, groups: list[DuplicateGroup]) -> None:
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.dupe_groups = groups
        waste = sum(g.wasted_bytes for g in groups)
        self.lbl_dupe_summary.setText(f"Found {len(groups)} duplicate group(s) — {human_size(waste)} reclaimable.")
        self.tbl_dupes.setRowCount(0)
        row = 0
        for g in groups:
            for idx, p in enumerate(g.paths):
                self.tbl_dupes.insertRow(row)
                chk = QTableWidgetItem()
                chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                chk.setCheckState(Qt.CheckState.Unchecked)
                chk.setData(Qt.ItemDataRole.UserRole, (g.sha256, idx == 0))
                self.tbl_dupes.setItem(row, 0, chk)
                self.tbl_dupes.setItem(row, 1, QTableWidgetItem(g.sha256[:12]))
                self.tbl_dupes.setItem(row, 2, QTableWidgetItem(human_size(g.size_bytes)))
                self.tbl_dupes.setItem(row, 3, QTableWidgetItem(str(p)))
                row += 1

    def _auto_select_dupes(self) -> None:
        for row in range(self.tbl_dupes.rowCount()):
            chk = self.tbl_dupes.item(row, 0)
            if chk:
                _, is_first = chk.data(Qt.ItemDataRole.UserRole)
                chk.setCheckState(Qt.CheckState.Unchecked if is_first else Qt.CheckState.Checked)

    def _trash_checked_dupes(self) -> None:
        rows = []
        for row in range(self.tbl_dupes.rowCount()):
            chk = self.tbl_dupes.item(row, 0)
            if chk and chk.checkState() == Qt.CheckState.Checked:
                rows.append(row)
        if not rows:
            return
        if QMessageBox.question(self, __app_name__, f"Move {len(rows)} duplicate file(s) to Trash?") != QMessageBox.StandardButton.Yes:
            return
        for r in sorted(rows, reverse=True):
            p = Path(self.tbl_dupes.item(r, 3).text())
            try:
                move_to_trash(p)
                self.tbl_dupes.removeRow(r)
            except Exception as exc:
                QMessageBox.warning(self, __app_name__, f"{p}: {exc}")
        self.lbl_status.setText(f"Moved {len(rows)} duplicate file(s) to Trash.")


def run_gui(initial_path: str | None = None) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    win = DiskScopeWindow(initial_path)
    win.show()
    return app.exec()
