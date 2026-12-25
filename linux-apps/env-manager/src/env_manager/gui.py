"""PyQt6 desktop application for centralized API key & .env management."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Callable

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .env_io import mask_value, scan_env_files
from .store import EnvStore, ImportSummary, ProjectProfile
from .testers import PROVIDER_LABELS, TestResult, detect_provider, test_api_key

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
    border-radius: 10px;
}
QFrame#SideBar {
    background-color: #12141c;
    border-right: 1px solid #272c3f;
}
QLabel#Title {
    font-size: 19px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#SectionTitle {
    font-size: 14px;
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
QLineEdit, QComboBox, QPlainTextEdit, QListWidget, QTableWidget {
    background-color: #141722;
    color: #f1f5f9;
    border: 1px solid #333b54;
    border-radius: 7px;
    padding: 5px 8px;
}
QHeaderView::section {
    background-color: #1a1e2e;
    color: #cbd5e1;
    border: none;
    border-bottom: 1px solid #2d3348;
    padding: 6px;
    font-weight: 600;
}
QPushButton {
    background-color: #272d42;
    color: #e2e8f0;
    border: 1px solid #394260;
    border-radius: 7px;
    padding: 7px 13px;
    font-weight: 600;
}
QPushButton:hover { background-color: #313954; }
QPushButton:disabled { background-color: #1c2030; color: #64748b; border-color: #262b3d; }
QPushButton#Primary { background-color: #3b82f6; color: #ffffff; border-color: #60a5fa; }
QPushButton#Primary:hover { background-color: #2563eb; }
QPushButton#Success { background-color: #16a34a; color: #ffffff; border-color: #22c55e; }
QPushButton#Success:hover { background-color: #15803d; }
QPushButton#Danger { background-color: #991b1b; color: #fee2e2; border-color: #ef4444; }
QPushButton#Danger:hover { background-color: #b91c1c; }
QPushButton#NavBtn {
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 8px;
    background-color: transparent;
    color: #cbd5e1;
}
QPushButton#NavBtn:hover { background-color: #1e2230; }
QPushButton#NavBtn[active="true"] {
    background-color: #262d44;
    color: #7dcfff;
    border-left: 3px solid #7aa2f7;
}
"""


class AsyncJob(QObject):
    finished = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            self.finished.emit(self._fn())
        except Exception as exc:
            self.failed.emit(str(exc))


class KeyEditorDialog(QDialog):
    """Dialog to add or edit a single environment variable / API key."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        name: str = "",
        value: str = "",
        provider: str = "auto",
        description: str = "",
        editing: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Key" if editing else "Add API Key / Variable")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit(name)
        self.name_edit.setPlaceholderText("e.g. FINNHUB_API_KEY or GITHUB_TOKEN")
        self.name_edit.setReadOnly(editing)

        val_row = QHBoxLayout()
        self.value_edit = QLineEdit(value)
        self.value_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.value_edit.setPlaceholderText("Paste API key or value...")
        self.show_chk = QCheckBox("Show")
        self.show_chk.toggled.connect(
            lambda show: self.value_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
            )
        )
        val_row.addWidget(self.value_edit, 1)
        val_row.addWidget(self.show_chk)

        self.provider_combo = QComboBox()
        for key, label in PROVIDER_LABELS.items():
            self.provider_combo.addItem(label, key)
        idx = self.provider_combo.findData(provider or "auto")
        if idx >= 0:
            self.provider_combo.setCurrentIndex(idx)

        self.desc_edit = QLineEdit(description)
        self.desc_edit.setPlaceholderText("Optional note (e.g. main stock quote key)")

        form.addRow("Key Name:", self.name_edit)
        form.addRow("Value:", val_row)
        form.addRow("Test Provider:", self.provider_combo)
        form.addRow("Notes:", self.desc_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, str, str, str]:
        return (
            self.name_edit.text().strip(),
            self.value_edit.text(),
            str(self.provider_combo.currentData() or "auto"),
            self.desc_edit.text().strip(),
        )


def _format_import_summary(summary: ImportSummary) -> str:
    parts: list[str] = []
    if summary.added:
        parts.append(f"{len(summary.added)} added")
    if summary.updated:
        parts.append(f"{len(summary.updated)} updated")
    if summary.linked_globals:
        parts.append(f"{len(summary.linked_globals)} linked from global")
    if summary.skipped:
        parts.append(f"{len(summary.skipped)} kept/skipped")
    if summary.ignored_lines:
        parts.append(f"{summary.ignored_lines} ignored line(s)")
    headline = ", ".join(parts) if parts else "no changes"
    details: list[str] = []
    if summary.added:
        details.append(f"added=[{', '.join(summary.added)}]")
    if summary.updated:
        details.append(f"updated=[{', '.join(summary.updated)}]")
    if summary.linked_globals:
        details.append(f"linked=[{', '.join(summary.linked_globals)}]")
    return f"Paste import ({headline})" + (f": {' '.join(details)}" if details else "")


class PasteEnvDialog(QDialog):
    """Dialog to paste multi-line .env or .env.example text with live preview."""

    _ACTION_META = {
        "add": ("New", "#4ade80"),
        "update": ("Update", "#fbbf24"),
        "link-global": ("Link global", "#7dcfff"),
        "skip-exists": ("Skip (exists)", "#94a3b8"),
        "skip-blank": ("Keep existing", "#94a3b8"),
    }

    def __init__(
        self,
        store: EnvStore,
        parent: QWidget | None = None,
        *,
        profile: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.profile = profile
        scope = f"Profile: {profile}" if profile else "Global Vault"
        self.setWindowTitle(f"Paste .env Text ({scope})")
        self.resize(700, 600)
        self.setMinimumSize(560, 460)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        intro = QLabel(
            f"Paste a multi-line .env or .env.example block into {scope}. "
            "Comments (# ...), blank lines, empty KEY= slots, and export KEY=value lines are supported."
        )
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        top_bar = QHBoxLayout()
        paste_btn = QPushButton("Paste from Clipboard")
        paste_btn.clicked.connect(self._on_paste_clipboard)
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self._on_clear)
        top_bar.addWidget(paste_btn)
        top_bar.addWidget(clear_btn)
        top_bar.addStretch(1)
        layout.addLayout(top_bar)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setFont(QFont("Monospace", 10))
        self.text_edit.setPlaceholderText(
            "# Example:\n"
            "FINNHUB_API_KEY=\n"
            "TWELVE_DATA_API_KEY=\n"
            "DEFAULT_WATCHLIST=AAPL,NVDA,SPY\n"
            "POLL_INTERVAL_SECONDS=30"
        )
        self.text_edit.setMinimumHeight(180)
        self.text_edit.textChanged.connect(self._refresh_preview)
        layout.addWidget(self.text_edit, 2)

        opts_row = QHBoxLayout()
        self.overwrite_chk = QCheckBox("Overwrite existing keys")
        self.overwrite_chk.setChecked(True)
        self.overwrite_chk.toggled.connect(self._on_overwrite_toggled)
        opts_row.addWidget(self.overwrite_chk)

        self.preserve_blank_chk = QCheckBox("Keep existing values for blank entries")
        self.preserve_blank_chk.setChecked(True)
        self.preserve_blank_chk.toggled.connect(self._refresh_preview)
        opts_row.addWidget(self.preserve_blank_chk)

        self.show_vals_chk = QCheckBox("Show values in preview")
        self.show_vals_chk.setChecked(False)
        self.show_vals_chk.toggled.connect(self._refresh_preview)
        opts_row.addWidget(self.show_vals_chk)
        opts_row.addStretch(1)
        layout.addLayout(opts_row)

        self.link_globals_chk = QCheckBox("Link blank keys that already exist in Global Vault (avoid empty override)")
        self.link_globals_chk.setChecked(True)
        self.link_globals_chk.setVisible(bool(profile))
        self.link_globals_chk.toggled.connect(self._refresh_preview)
        layout.addWidget(self.link_globals_chk)

        self.summary_label = QLabel("Paste .env text above to preview detected keys.")
        self.summary_label.setObjectName("SectionTitle")
        layout.addWidget(self.summary_label)

        self.ignored_label = QLabel("")
        self.ignored_label.setStyleSheet("color: #fbbf24; font-size: 12px;")
        self.ignored_label.setWordWrap(True)
        self.ignored_label.setVisible(False)
        layout.addWidget(self.ignored_label)

        self.preview_table = QTableWidget(0, 4)
        self.preview_table.setHorizontalHeaderLabels(["Key Name", "Value", "Provider", "Action"])
        self.preview_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.preview_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.preview_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.preview_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.preview_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.preview_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.preview_table, 2)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.import_btn = QPushButton("Import Keys")
        self.import_btn.setObjectName("Primary")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self.accept)
        buttons.addButton(self.import_btn, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._refresh_preview()

    def _on_paste_clipboard(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            text = cb.text()
            if text:
                self.text_edit.setPlainText(text)

    def _on_clear(self) -> None:
        self.text_edit.clear()

    def _on_overwrite_toggled(self, checked: bool) -> None:
        self.preserve_blank_chk.setEnabled(checked)
        self._refresh_preview()

    def import_options(self) -> dict[str, Any]:
        return {
            "text": self.text_edit.toPlainText(),
            "profile": self.profile,
            "overwrite": self.overwrite_chk.isChecked(),
            "preserve_existing_on_blank": self.preserve_blank_chk.isChecked(),
            "link_matching_globals": self.link_globals_chk.isChecked(),
        }

    def _refresh_preview(self) -> None:
        opts = self.import_options()
        plan = self.store.plan_import_text(**opts)
        show_vals = self.show_vals_chk.isChecked()

        self.preview_table.setRowCount(0)
        actionable = 0
        for row_data in plan.rows:
            row = self.preview_table.rowCount()
            self.preview_table.insertRow(row)
            val_text = row_data.value if show_vals else mask_value(row_data.value)
            if row_data.value == "":
                val_text = "(empty)"
            prov = detect_provider(row_data.key)
            label, color = self._ACTION_META.get(row_data.action, (row_data.action, "#e2e8f0"))
            if row_data.action == "add" and row_data.value == "":
                label = "New (blank)"
            if row_data.action in ("add", "update", "link-global"):
                actionable += 1

            self.preview_table.setItem(row, 0, QTableWidgetItem(row_data.key))
            self.preview_table.setItem(row, 1, QTableWidgetItem(val_text))
            self.preview_table.setItem(row, 2, QTableWidgetItem(PROVIDER_LABELS.get(prov, prov)))
            act_item = QTableWidgetItem(label)
            act_item.setForeground(QColor(color))
            self.preview_table.setItem(row, 3, act_item)

        n_keys = len(plan.rows)
        n_comments = plan.parsed.comment_lines
        n_ignored = len(plan.parsed.ignored_lines)
        if not opts["text"].strip():
            self.summary_label.setText("Paste .env text above to preview detected keys.")
        else:
            self.summary_label.setText(
                f"Detected {n_keys} key(s) • {actionable} to apply • "
                f"{n_comments} comment line(s) • {n_ignored} ignored"
            )

        if n_ignored:
            sample = "; ".join(f"L{ln}: {txt}" for ln, txt in plan.parsed.ignored_lines[:3])
            more = f" (+{n_ignored - 3} more)" if n_ignored > 3 else ""
            self.ignored_label.setText(f"Ignored non-KEY=VALUE line(s): {sample}{more}")
            self.ignored_label.setVisible(True)
        else:
            self.ignored_label.setVisible(False)

        self.import_btn.setEnabled(actionable > 0)
        self.import_btn.setText(f"Import {actionable} Key(s)" if actionable > 0 else "Import Keys")


class MainWindow(QMainWindow):
    """Main desktop window for Env Manager."""

    def __init__(self, store: EnvStore | None = None) -> None:
        super().__init__()
        self.store = store or EnvStore()
        self._jobs: list[tuple[QThread, AsyncJob]] = []
        self._show_secrets = False
        self._current_profile: str | None = None

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.resize(1100, 720)
        self.setMinimumSize(880, 560)

        installed_icon = Path("/usr/share/icons/hicolor/scalable/apps/env-manager.svg")
        dev_icon = (
            Path(__file__).resolve().parents[2]
            / "packaging/usr/share/icons/hicolor/scalable/apps/env-manager.svg"
        )
        icon_path = installed_icon if installed_icon.exists() else dev_icon
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        root = QWidget()
        ws = QHBoxLayout(root)
        ws.setContentsMargins(0, 0, 0, 0)
        ws.setSpacing(0)

        # Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("SideBar")
        sidebar.setFixedWidth(220)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 18, 14, 18)
        sb.setSpacing(6)

        title = QLabel(__app_name__)
        title.setStyleSheet("font-size:17px; font-weight:700; color:#f8fafc;")
        sub = QLabel(f"v{__version__} • Central .env Vault")
        sub.setObjectName("Muted")
        sb.addWidget(title)
        sb.addWidget(sub)
        sb.addSpacing(12)

        self.nav_buttons: dict[str, QPushButton] = {}
        for key, label in (
            ("globals", "Global API Keys"),
            ("profiles", "Project Profiles"),
            ("tester", "API Key Tester"),
            ("integrate", "Scan & Integrate"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.clicked.connect(lambda _=False, k=key: self.switch_page(k))
            sb.addWidget(btn)
            self.nav_buttons[key] = btn

        sb.addStretch(1)
        backend_lbl = QLabel(
            "Keyring: Active" if self.store.keyring.available else "Storage: 0600 Vault"
        )
        backend_lbl.setObjectName("BadgeOk" if self.store.keyring.available else "BadgeWarn")
        backend_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sb.addWidget(backend_lbl)
        ws.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_globals_page())    # 0
        self.stack.addWidget(self._build_profiles_page())   # 1
        self.stack.addWidget(self._build_tester_page())     # 2
        self.stack.addWidget(self._build_integrate_page())  # 3
        ws.addWidget(self.stack, 1)

        self.setCentralWidget(root)
        self.switch_page("globals")

    def _run_async(self, fn: Callable[[], Any], on_done: Callable[[Any], None], on_fail: Callable[[str], None] | None = None) -> None:
        thread = QThread(self)
        job = AsyncJob(fn)
        job.moveToThread(thread)
        thread.started.connect(job.run)

        def done(result: Any) -> None:
            thread.quit()
            on_done(result)

        def fail(err: str) -> None:
            thread.quit()
            if on_fail:
                on_fail(err)
            else:
                QMessageBox.warning(self, "Error", err)

        def cleanup() -> None:
            self._jobs = [(t, j) for t, j in self._jobs if t is not thread]
            job.deleteLater()
            thread.deleteLater()

        job.finished.connect(done)
        job.failed.connect(fail)
        thread.finished.connect(cleanup)
        self._jobs.append((thread, job))
        thread.start()

    def closeEvent(self, event) -> None:
        for thread, _ in list(self._jobs):
            if thread.isRunning():
                thread.quit()
                thread.wait(500)
        super().closeEvent(event)

    def switch_page(self, key: str) -> None:
        for k, btn in self.nav_buttons.items():
            btn.setProperty("active", k == key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        idx = {"globals": 0, "profiles": 1, "tester": 2, "integrate": 3}[key]
        self.stack.setCurrentIndex(idx)
        if key == "globals":
            self.refresh_globals()
        elif key == "profiles":
            self.refresh_profiles()
        elif key == "tester":
            self.refresh_tester_keys()
        elif key == "integrate":
            self.refresh_integrate_info()

    # ---------- Page 0: Global API Keys ----------

    def _build_globals_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        hdr_left = QVBoxLayout()
        t = QLabel("Global API Keys & Shared Variables")
        t.setObjectName("Title")
        s = QLabel("Store API keys once here, test them live, and reuse them across any project profile.")
        s.setObjectName("Muted")
        hdr_left.addWidget(t)
        hdr_left.addWidget(s)
        hdr.addLayout(hdr_left, 1)

        add_btn = QPushButton("+ Add Key")
        add_btn.setObjectName("Primary")
        add_btn.clicked.connect(self._on_add_global_key)
        hdr.addWidget(add_btn)
        layout.addLayout(hdr)

        bar = QHBoxLayout()
        self.global_filter = QLineEdit()
        self.global_filter.setPlaceholderText("Filter keys...")
        self.global_filter.textChanged.connect(self.refresh_globals)
        bar.addWidget(self.global_filter, 1)

        self.show_vals_chk = QCheckBox("Show values")
        self.show_vals_chk.toggled.connect(self._on_toggle_show_values)
        bar.addWidget(self.show_vals_chk)

        paste_btn = QPushButton("Paste .env...")
        paste_btn.clicked.connect(self._on_paste_global_env)
        bar.addWidget(paste_btn)

        imp_btn = QPushButton("Import .env...")
        imp_btn.clicked.connect(self._on_import_global_env)
        bar.addWidget(imp_btn)

        test_all_btn = QPushButton("Test All")
        test_all_btn.setObjectName("Success")
        test_all_btn.clicked.connect(self._on_test_all_globals)
        bar.addWidget(test_all_btn)
        layout.addLayout(bar)

        self.globals_table = QTableWidget(0, 5)
        self.globals_table.setHorizontalHeaderLabels(["Key Name", "Value", "Provider", "Storage", "Notes"])
        self.globals_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.globals_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.globals_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.globals_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.globals_table.cellDoubleClicked.connect(lambda _r, _c: self._on_edit_global_key())
        layout.addWidget(self.globals_table, 1)

        actions = QHBoxLayout()
        edit_btn = QPushButton("Edit Selected")
        edit_btn.clicked.connect(self._on_edit_global_key)
        test_btn = QPushButton("Test Selected")
        test_btn.setObjectName("Success")
        test_btn.clicked.connect(self._on_test_selected_global)
        del_btn = QPushButton("Delete Selected")
        del_btn.setObjectName("Danger")
        del_btn.clicked.connect(self._on_delete_global_key)
        actions.addWidget(edit_btn)
        actions.addWidget(test_btn)
        actions.addWidget(del_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.global_status = QPlainTextEdit()
        self.global_status.setReadOnly(True)
        self.global_status.setMaximumHeight(110)
        self.global_status.setFont(QFont("Monospace", 9))
        self.global_status.setPlaceholderText("Test and import results appear here (values are always redacted).")
        layout.addWidget(self.global_status)
        return page

    def _on_toggle_show_values(self, show: bool) -> None:
        self._show_secrets = show
        self.refresh_globals()

    def refresh_globals(self) -> None:
        needle = self.global_filter.text().strip().lower()
        self.globals_table.setRowCount(0)
        for name, meta in sorted(self.store.global_keys.items()):
            if needle and needle not in name.lower() and needle not in meta.description.lower():
                continue
            val = self.store.get_key(name)
            row = self.globals_table.rowCount()
            self.globals_table.insertRow(row)
            prov = detect_provider(name) if meta.provider == "auto" else meta.provider
            self.globals_table.setItem(row, 0, QTableWidgetItem(name))
            self.globals_table.setItem(row, 1, QTableWidgetItem(val if self._show_secrets else mask_value(val)))
            self.globals_table.setItem(row, 2, QTableWidgetItem(PROVIDER_LABELS.get(prov, prov)))
            self.globals_table.setItem(row, 3, QTableWidgetItem(meta.stored_in))
            self.globals_table.setItem(row, 4, QTableWidgetItem(meta.description))

    def _selected_global_key(self) -> str | None:
        row = self.globals_table.currentRow()
        if row < 0:
            return None
        item = self.globals_table.item(row, 0)
        return item.text() if item else None

    def _on_add_global_key(self) -> None:
        dlg = KeyEditorDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            name, val, prov, desc = dlg.values()
            try:
                self.store.set_key(name, val, provider=prov, description=desc)
                self.refresh_globals()
                self.global_status.appendPlainText(f"Saved global key: {name}")
            except ValueError as exc:
                QMessageBox.warning(self, "Invalid Key", str(exc))

    def _on_edit_global_key(self) -> None:
        name = self._selected_global_key()
        if not name:
            return
        meta = self.store.global_keys[name]
        dlg = KeyEditorDialog(
            self,
            name=name,
            value=self.store.get_key(name),
            provider=meta.provider,
            description=meta.description,
            editing=True,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            _, val, prov, desc = dlg.values()
            self.store.set_key(name, val, provider=prov, description=desc)
            self.refresh_globals()
            self.global_status.appendPlainText(f"Updated global key: {name}")

    def _on_delete_global_key(self) -> None:
        name = self._selected_global_key()
        if not name:
            return
        reply = QMessageBox.question(self, "Delete Key", f"Delete global key '{name}'?")
        if reply == QMessageBox.StandardButton.Yes:
            self.store.delete_key(name)
            self.refresh_globals()
            self.global_status.appendPlainText(f"Deleted global key: {name}")

    def _on_paste_global_env(self) -> None:
        dlg = PasteEnvDialog(self.store, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            summary = self.store.import_env_text(**dlg.import_options())
            self.refresh_globals()
            self.global_status.appendPlainText(_format_import_summary(summary))

    def _on_import_global_env(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import .env or .env.example",
            str(Path.home() / "Projects"),
            "Env Files (*.env .env.* *);;All Files (*)",
        )
        if not path:
            return
        keys = self.store.import_env_file(Path(path))
        self.refresh_globals()
        self.global_status.appendPlainText(f"Imported {len(keys)} key(s) from {path}: {', '.join(keys)}")

    def _on_test_selected_global(self) -> None:
        name = self._selected_global_key()
        if not name:
            return
        meta = self.store.global_keys[name]
        val = self.store.get_key(name)
        self.global_status.appendPlainText(f"Testing {name}...")

        def run() -> TestResult:
            return test_api_key(name, val, provider=meta.provider)

        def done(res: TestResult) -> None:
            tag = "OK" if res.ok else "FAIL"
            ms = f" ({res.latency_ms}ms)" if res.latency_ms else ""
            self.global_status.appendPlainText(f"[{tag}] {res.key_name} [{res.provider}]{ms}: {res.message}")

        self._run_async(run, done)

    def _on_test_all_globals(self) -> None:
        items = [(k, self.store.get_key(k), m.provider) for k, m in sorted(self.store.global_keys.items())]
        if not items:
            return
        self.global_status.appendPlainText(f"Testing {len(items)} global key(s)...")

        def run() -> list[TestResult]:
            return [test_api_key(k, v, provider=p) for k, v, p in items]

        def done(results: list[TestResult]) -> None:
            for res in results:
                tag = "OK" if res.ok else "FAIL"
                ms = f" ({res.latency_ms}ms)" if res.latency_ms else ""
                self.global_status.appendPlainText(f"[{tag}] {res.key_name} [{res.provider}]{ms}: {res.message}")

        self._run_async(run, done)

    # ---------- Page 1: Project Profiles ----------

    def _build_profiles_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        hdr = QHBoxLayout()
        t = QLabel("Project Profiles & .env Linking")
        t.setObjectName("Title")
        hdr.addWidget(t, 1)
        new_btn = QPushButton("+ New Profile")
        new_btn.setObjectName("Primary")
        new_btn.clicked.connect(self._on_new_profile)
        sync_all_btn = QPushButton("Sync All Profiles")
        sync_all_btn.setObjectName("Success")
        sync_all_btn.clicked.connect(self._on_sync_all_profiles)
        hdr.addWidget(new_btn)
        hdr.addWidget(sync_all_btn)
        layout.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(14)

        left = QVBoxLayout()
        self.profile_list = QListWidget()
        self.profile_list.setMaximumWidth(230)
        self.profile_list.currentItemChanged.connect(self._on_profile_selected)
        left.addWidget(self.profile_list, 1)
        del_prof_btn = QPushButton("Delete Profile")
        del_prof_btn.setObjectName("Danger")
        del_prof_btn.clicked.connect(self._on_delete_profile)
        left.addWidget(del_prof_btn)
        body.addLayout(left)

        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        form = QFormLayout()
        folder_row = QHBoxLayout()
        self.prof_dir_edit = QLineEdit()
        self.prof_dir_edit.setPlaceholderText("/home/linux/Projects/my-app")
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._on_browse_profile_dir)
        folder_row.addWidget(self.prof_dir_edit, 1)
        folder_row.addWidget(browse_btn)

        self.prof_mode_combo = QComboBox()
        self.prof_mode_combo.addItem("Symlink to central vault (auto-updates live)", "symlink")
        self.prof_mode_combo.addItem("Write .env copy (0600)", "write")

        self.prof_all_globals_chk = QCheckBox("Include all global keys automatically")
        self.prof_gitignore_chk = QCheckBox("Ensure project .gitignore ignores .env")
        form.addRow("Project Folder:", folder_row)
        form.addRow("Link Mode:", self.prof_mode_combo)
        form.addRow("", self.prof_all_globals_chk)
        form.addRow("", self.prof_gitignore_chk)
        cl.addLayout(form)

        ov_hdr = QHBoxLayout()
        ov_lbl = QLabel("Profile Override / Local Keys")
        ov_lbl.setObjectName("SectionTitle")
        ov_hdr.addWidget(ov_lbl, 1)
        paste_ov_btn = QPushButton("Paste .env...")
        paste_ov_btn.clicked.connect(self._on_paste_profile_env)
        add_ov_btn = QPushButton("+ Add Override")
        add_ov_btn.clicked.connect(self._on_add_override)
        del_ov_btn = QPushButton("Remove Override")
        del_ov_btn.clicked.connect(self._on_delete_override)
        ov_hdr.addWidget(paste_ov_btn)
        ov_hdr.addWidget(add_ov_btn)
        ov_hdr.addWidget(del_ov_btn)
        cl.addLayout(ov_hdr)

        self.ov_table = QTableWidget(0, 3)
        self.ov_table.setHorizontalHeaderLabels(["Key", "Value (masked)", "Provider"])
        self.ov_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.ov_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.ov_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        cl.addWidget(self.ov_table, 1)

        btn_row = QHBoxLayout()
        save_prof_btn = QPushButton("Save Profile")
        save_prof_btn.clicked.connect(self._on_save_profile)
        sync_btn = QPushButton("Sync .env Now")
        sync_btn.setObjectName("Primary")
        sync_btn.clicked.connect(self._on_sync_current_profile)
        ex_btn = QPushButton("Export .env.example")
        ex_btn.clicked.connect(self._on_export_example)
        btn_row.addWidget(save_prof_btn)
        btn_row.addWidget(sync_btn)
        btn_row.addWidget(ex_btn)
        btn_row.addStretch(1)
        cl.addLayout(btn_row)

        self.prof_status = QLabel("")
        self.prof_status.setObjectName("Muted")
        self.prof_status.setWordWrap(True)
        cl.addWidget(self.prof_status)

        body.addWidget(card, 1)
        layout.addLayout(body, 1)
        return page

    def refresh_profiles(self) -> None:
        selected = self._current_profile
        self.profile_list.clear()
        for name in sorted(self.store.profiles):
            item = QListWidgetItem(name)
            self.profile_list.addItem(item)
            if name == selected:
                self.profile_list.setCurrentItem(item)
        if self.profile_list.count() > 0 and self.profile_list.currentRow() < 0:
            self.profile_list.setCurrentRow(0)
        self._load_current_profile_into_ui()

    def _on_profile_selected(self, cur: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        self._current_profile = cur.text() if cur else None
        self._load_current_profile_into_ui()

    def _load_current_profile_into_ui(self) -> None:
        prof = self.store.profiles.get(self._current_profile or "")
        self.ov_table.setRowCount(0)
        if prof is None:
            self.prof_dir_edit.clear()
            self.prof_status.setText("Click '+ New Profile' to link a project folder.")
            return
        self.prof_dir_edit.setText(prof.project_dir)
        idx = self.prof_mode_combo.findData(prof.link_mode)
        if idx >= 0:
            self.prof_mode_combo.setCurrentIndex(idx)
        self.prof_all_globals_chk.setChecked(prof.include_all_globals)
        self.prof_gitignore_chk.setChecked(prof.auto_gitignore)

        for key, meta in sorted(prof.override_keys.items()):
            row = self.ov_table.rowCount()
            self.ov_table.insertRow(row)
            self.ov_table.setItem(row, 0, QTableWidgetItem(key))
            self.ov_table.setItem(row, 1, QTableWidgetItem(mask_value(self.store.get_key(key, profile=prof.name))))
            prov = detect_provider(key) if meta.provider == "auto" else meta.provider
            self.ov_table.setItem(row, 2, QTableWidgetItem(PROVIDER_LABELS.get(prov, prov)))

        self.prof_status.setText(
            f"Run command: env-manager run --profile {prof.name} -- <your-command>"
        )

    def _on_new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "New Profile", "Profile name (e.g. pixel-watch-stocks):")
        if not ok or not name.strip():
            return
        self.store.ensure_profile(name.strip(), include_all_globals=False)
        self._current_profile = name.strip()
        self.refresh_profiles()

    def _on_delete_profile(self) -> None:
        if not self._current_profile:
            return
        reply = QMessageBox.question(self, "Delete Profile", f"Delete profile '{self._current_profile}'?")
        if reply == QMessageBox.StandardButton.Yes:
            self.store.delete_profile(self._current_profile)
            self._current_profile = None
            self.refresh_profiles()

    def _on_browse_profile_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Folder", str(Path.home() / "Projects"))
        if folder:
            self.prof_dir_edit.setText(folder)

    def _on_save_profile(self) -> None:
        prof = self.store.profiles.get(self._current_profile or "")
        if not prof:
            return
        prof.project_dir = self.prof_dir_edit.text().strip()
        prof.link_mode = str(self.prof_mode_combo.currentData() or "symlink")
        prof.include_all_globals = self.prof_all_globals_chk.isChecked()
        prof.auto_gitignore = self.prof_gitignore_chk.isChecked()
        self.store.save()
        self.prof_status.setText(f"Saved profile '{prof.name}'.")

    def _on_paste_profile_env(self) -> None:
        if not self._current_profile:
            QMessageBox.information(self, "No Profile Selected", "Create or select a project profile first.")
            return
        dlg = PasteEnvDialog(self.store, self, profile=self._current_profile)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            summary = self.store.import_env_text(**dlg.import_options())
            self._load_current_profile_into_ui()
            self.prof_status.setText(_format_import_summary(summary))

    def _on_add_override(self) -> None:
        if not self._current_profile:
            return
        dlg = KeyEditorDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            name, val, prov, desc = dlg.values()
            try:
                self.store.set_key(name, val, profile=self._current_profile, provider=prov, description=desc)
                self._load_current_profile_into_ui()
            except ValueError as exc:
                QMessageBox.warning(self, "Invalid Key", str(exc))

    def _on_delete_override(self) -> None:
        if not self._current_profile:
            return
        row = self.ov_table.currentRow()
        item = self.ov_table.item(row, 0) if row >= 0 else None
        if not item:
            return
        self.store.delete_key(item.text(), profile=self._current_profile)
        self._load_current_profile_into_ui()

    def _on_sync_current_profile(self) -> None:
        if not self._current_profile:
            return
        self._on_save_profile()
        res = self.store.sync_profile(self._current_profile)
        self.prof_status.setText(res.message)
        QMessageBox.information(self, "Synced", res.message)

    def _on_sync_all_profiles(self) -> None:
        msgs = [self.store.sync_profile(name).message for name in sorted(self.store.profiles)]
        QMessageBox.information(self, "Sync All", "\n".join(msgs) or "No profiles to sync.")

    def _on_export_example(self) -> None:
        if not self._current_profile:
            return
        try:
            out = self.store.export_example(self._current_profile)
            self.prof_status.setText(f"Exported safe template: {out}")
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))

    # ---------- Page 2: API Key Tester ----------

    def _build_tester_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        t = QLabel("Live API Key Tester")
        t.setObjectName("Title")
        s = QLabel("Test any stored key or paste a new key to verify it before saving.")
        s.setObjectName("Muted")
        layout.addWidget(t)
        layout.addWidget(s)

        card = QFrame()
        card.setObjectName("Card")
        cl = QFormLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(10)

        self.test_saved_combo = QComboBox()
        self.test_saved_combo.currentIndexChanged.connect(self._on_pick_saved_test_key)
        self.test_name_edit = QLineEdit()
        self.test_name_edit.setPlaceholderText("e.g. FINNHUB_API_KEY")
        self.test_val_edit = QLineEdit()
        self.test_val_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.test_val_edit.setPlaceholderText("Paste key to test (auto-filled when selecting saved key)")
        self.test_prov_combo = QComboBox()
        for key, label in PROVIDER_LABELS.items():
            self.test_prov_combo.addItem(label, key)
        self.test_url_edit = QLineEdit()
        self.test_url_edit.setPlaceholderText("Optional custom URL template, e.g. https://api.example.com/me?key={KEY}")

        cl.addRow("Saved Key:", self.test_saved_combo)
        cl.addRow("Key Name:", self.test_name_edit)
        cl.addRow("Key Value:", self.test_val_edit)
        cl.addRow("Provider:", self.test_prov_combo)
        cl.addRow("Custom URL:", self.test_url_edit)
        layout.addWidget(card)

        self.run_test_btn = QPushButton("Run Live Test")
        self.run_test_btn.setObjectName("Success")
        self.run_test_btn.clicked.connect(self._on_run_tester)
        layout.addWidget(self.run_test_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        self.test_output = QPlainTextEdit()
        self.test_output.setReadOnly(True)
        self.test_output.setFont(QFont("Monospace", 10))
        layout.addWidget(self.test_output, 1)
        return page

    def refresh_tester_keys(self) -> None:
        self.test_saved_combo.blockSignals(True)
        self.test_saved_combo.clear()
        self.test_saved_combo.addItem("-- Paste a key manually --", ("", ""))
        for k in sorted(self.store.global_keys):
            self.test_saved_combo.addItem(f"[global] {k}", ("", k))
        for pname, prof in sorted(self.store.profiles.items()):
            for k in sorted(prof.override_keys):
                self.test_saved_combo.addItem(f"[{pname}] {k}", (pname, k))
        self.test_saved_combo.blockSignals(False)

    def _on_pick_saved_test_key(self, idx: int) -> None:
        data = self.test_saved_combo.itemData(idx)
        if not data or not data[1]:
            return
        pname, key = data
        val = self.store.get_key(key, profile=pname or None)
        self.test_name_edit.setText(key)
        self.test_val_edit.setText(val)
        prov = detect_provider(key)
        pidx = self.test_prov_combo.findData(prov)
        if pidx >= 0:
            self.test_prov_combo.setCurrentIndex(pidx)

    def _on_run_tester(self) -> None:
        key = self.test_name_edit.text().strip() or "TEST_KEY"
        val = self.test_val_edit.text()
        prov = str(self.test_prov_combo.currentData() or "auto")
        custom_url = self.test_url_edit.text().strip()
        self.run_test_btn.setEnabled(False)
        self.test_output.appendPlainText(f"Testing {key} ({prov})...")

        def run() -> TestResult:
            return test_api_key(key, val, provider=prov, custom_url=custom_url)

        def done(res: TestResult) -> None:
            self.run_test_btn.setEnabled(True)
            tag = "PASS" if res.ok else "FAIL"
            ms = f" | {res.latency_ms}ms" if res.latency_ms else ""
            code = f" | HTTP {res.status_code}" if res.status_code else ""
            self.test_output.appendPlainText(f"[{tag}] {res.key_name} [{res.provider}{code}{ms}] -> {res.message}")

        def fail(err: str) -> None:
            self.run_test_btn.setEnabled(True)
            self.test_output.appendPlainText(f"[ERROR] {err}")

        self._run_async(run, done, fail)

    # ---------- Page 3: Scan & Integrate ----------

    def _build_integrate_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        t = QLabel("Scan Projects & Integration Guide")
        t.setObjectName("Title")
        layout.addWidget(t)

        scan_row = QHBoxLayout()
        self.scan_dir_edit = QLineEdit(str(Path.home() / "Projects"))
        scan_btn = QPushButton("Scan for .env / .env.example")
        scan_btn.setObjectName("Primary")
        scan_btn.clicked.connect(self._on_scan_projects)
        import_sel_btn = QPushButton("Import Selected to Global")
        import_sel_btn.clicked.connect(self._on_import_scanned_selected)
        scan_row.addWidget(self.scan_dir_edit, 1)
        scan_row.addWidget(scan_btn)
        scan_row.addWidget(import_sel_btn)
        layout.addLayout(scan_row)

        self.scan_list = QListWidget()
        layout.addWidget(self.scan_list, 1)

        info_card = QFrame()
        info_card.setObjectName("Card")
        il = QVBoxLayout(info_card)
        il.setContentsMargins(16, 14, 16, 14)
        lbl = QLabel("How Projects Use Env Manager")
        lbl.setObjectName("SectionTitle")
        il.addWidget(lbl)
        self.integrate_text = QPlainTextEdit()
        self.integrate_text.setReadOnly(True)
        self.integrate_text.setFont(QFont("Monospace", 9))
        self.integrate_text.setMaximumHeight(165)
        il.addWidget(self.integrate_text)
        layout.addWidget(info_card)
        return page

    def refresh_integrate_info(self) -> None:
        self.integrate_text.setPlainText(
            f"Vault dir     : {self.store.config_dir}\n"
            f"Secret backend: {self.store.storage_backend_label}\n\n"
            "# 1. Run any script/app with injected keys (no .env file on disk):\n"
            "env-manager run --profile my-app -- python3 app.py\n\n"
            "# 2. Load into current shell:\n"
            'eval "$(env-manager export my-app)"\n\n'
            "# 3. In Python projects directly:\n"
            'from env_manager import load_env, get_key\n'
            'load_env("my-app")  # or get_key("FINNHUB_API_KEY")'
        )

    def _on_scan_projects(self) -> None:
        root = Path(self.scan_dir_edit.text().strip()).expanduser()
        self.scan_list.clear()
        for entry in scan_env_files(root):
            kind = "template" if entry.is_template else "env"
            item = QListWidgetItem(f"[{kind}] {entry.path} ({len(entry.key_names)} keys)")
            item.setData(Qt.ItemDataRole.UserRole, str(entry.path))
            self.scan_list.addItem(item)
        if self.scan_list.count() == 0:
            self.scan_list.addItem("(No .env or .env.example files found)")

    def _on_import_scanned_selected(self) -> None:
        cur = self.scan_list.currentItem()
        path = cur.data(Qt.ItemDataRole.UserRole) if cur else None
        if not path:
            return
        keys = self.store.import_env_file(Path(path), overwrite=False)
        QMessageBox.information(
            self,
            "Imported",
            f"Imported {len(keys)} new key(s) into Global vault (existing keys preserved).",
        )


def run_gui() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setStyleSheet(DARK_STYLESHEET)
    font = QFont()
    font.setPointSize(10)
    app.setFont(font)
    win = MainWindow()
    win.show()
    return app.exec()
