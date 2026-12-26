"""PyQt6 desktop GUI + system tray for Clip Vault (no localhost, no sockets)."""

from __future__ import annotations

from datetime import datetime
import sys

from PyQt6.QtCore import QBuffer, QIODevice, Qt, QTimer
from PyQt6.QtGui import QAction, QColor, QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .store import ClipEntry, ClipVaultStore, Snippet, VaultLockedError
from .theme import DARK_STYLESHEET


class SnippetDialog(QDialog):
    def __init__(self, parent: QWidget, snippet: Snippet | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit Snippet" if snippet else "New Snippet")
        self.resize(480, 360)
        self.setStyleSheet(DARK_STYLESHEET)

        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.edit_title = QLineEdit(snippet.title if snippet else "")
        self.edit_category = QLineEdit(snippet.category if snippet else "General")
        self.edit_trigger = QLineEdit(snippet.trigger if snippet else "")
        self.edit_body = QPlainTextEdit(snippet.body if snippet else "")
        form.addRow("Title:", self.edit_title)
        form.addRow("Category:", self.edit_category)
        form.addRow("Trigger label:", self.edit_trigger)
        lay.addLayout(form)
        lay.addWidget(QLabel("Snippet body:"))
        lay.addWidget(self.edit_body, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


class ClipVaultWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.setWindowIcon(QIcon.fromTheme("clip-vault"))
        self.resize(1060, 680)
        self.setStyleSheet(DARK_STYLESHEET)

        self.store = ClipVaultStore()
        self.paused = False
        self._ignore_next_clipboard = False
        self._current_filter = "all"
        self._clips: list[ClipEntry] = []
        self._snippets: list[Snippet] = []

        self.clipboard = QApplication.clipboard()
        self.clipboard.dataChanged.connect(self._on_clipboard_changed)

        self._build_ui()
        self._build_tray()

        self.prune_timer = QTimer(self)
        self.prune_timer.timeout.connect(self._periodic_prune)
        self.prune_timer.start(60_000)

        if self.store.is_password_protected and not self.store.is_unlocked:
            self._prompt_unlock()
        else:
            self._refresh_all()

    def _build_ui(self) -> None:
        root = QWidget()
        rl = QHBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.setCentralWidget(root)

        sidebar = QFrame()
        sidebar.setObjectName("SideBar")
        sidebar.setFixedWidth(215)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 18, 14, 14)
        sb.setSpacing(8)

        title = QLabel(__app_name__)
        title.setObjectName("Title")
        sub = QLabel("Encrypted Clipboard Vault")
        sub.setObjectName("Muted")
        sb.addWidget(title)
        sb.addWidget(sub)
        sb.addSpacing(8)

        self.nav_buttons: list[QPushButton] = []
        nav_items = [
            ("All History", lambda: self._open_history("all")),
            ("Pinned", lambda: self._open_history("pinned")),
            ("Sensitive Secrets", lambda: self._open_history("sensitive")),
            ("Images", lambda: self._open_history("images")),
            ("Snippets", self._open_snippets),
            ("Security & Settings", self._open_settings),
        ]
        for label, cb in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.clicked.connect(cb)
            sb.addWidget(btn)
            self.nav_buttons.append(btn)

        sb.addStretch(1)

        self.btn_pause = QPushButton("Pause Capture")
        self.btn_pause.clicked.connect(self._toggle_pause)
        sb.addWidget(self.btn_pause)

        self.badge_enc = QLabel("AES/Fernet: Active")
        self.badge_enc.setObjectName("BadgeOk")
        sb.addWidget(self.badge_enc)
        rl.addWidget(sidebar)

        self.stack = QStackedWidget()
        rl.addWidget(self.stack, 1)

        self.stack.addWidget(self._build_history_page())
        self.stack.addWidget(self._build_snippets_page())
        self.stack.addWidget(self._build_settings_page())
        self.stack.addWidget(self._build_locked_page())
        self._highlight_nav(0)

    def _highlight_nav(self, active_idx: int) -> None:
        for i, btn in enumerate(self.nav_buttons):
            btn.setProperty("active", "true" if i == active_idx else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _build_history_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText("Search clipboard history, content, or tags…")
        self.edit_search.textChanged.connect(self._refresh_clips)
        btn_add = QPushButton("Add Note…")
        btn_add.clicked.connect(self._add_manual_note)
        btn_clear = QPushButton("Clear Unpinned")
        btn_clear.setObjectName("Danger")
        btn_clear.clicked.connect(self._clear_unpinned)
        top.addWidget(self.edit_search, 1)
        top.addWidget(btn_add)
        top.addWidget(btn_clear)
        lay.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.list_clips = QListWidget()
        self.list_clips.currentRowChanged.connect(self._on_clip_selected)
        self.list_clips.itemDoubleClicked.connect(lambda _it: self._copy_selected_clip())
        splitter.addWidget(self.list_clips)

        # Preview card
        prev_card = QFrame()
        prev_card.setObjectName("Card")
        pl = QVBoxLayout(prev_card)
        pl.setContentsMargins(12, 12, 12, 12)
        pl.setSpacing(8)

        self.lbl_clip_meta = QLabel("Select an item to preview.")
        self.lbl_clip_meta.setObjectName("Muted")
        pl.addWidget(self.lbl_clip_meta)

        self.txt_preview = QPlainTextEdit()
        self.txt_preview.setReadOnly(True)
        pl.addWidget(self.txt_preview, 1)

        self.lbl_img_preview = QLabel()
        self.lbl_img_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_img_preview.setVisible(False)
        pl.addWidget(self.lbl_img_preview, 1)

        tag_row = QHBoxLayout()
        self.edit_tags = QLineEdit()
        self.edit_tags.setPlaceholderText("Tags (comma separated)")
        btn_save_tag = QPushButton("Save Tag")
        btn_save_tag.clicked.connect(self._save_selected_tags)
        tag_row.addWidget(self.edit_tags, 1)
        tag_row.addWidget(btn_save_tag)
        pl.addLayout(tag_row)

        act_row = QHBoxLayout()
        self.btn_copy = QPushButton("Copy to Clipboard")
        self.btn_copy.setObjectName("Primary")
        self.btn_copy.clicked.connect(self._copy_selected_clip)
        self.btn_pin = QPushButton("Pin / Unpin")
        self.btn_pin.clicked.connect(self._toggle_pin_selected)
        self.btn_del = QPushButton("Delete")
        self.btn_del.setObjectName("Danger")
        self.btn_del.clicked.connect(self._delete_selected_clip)
        act_row.addWidget(self.btn_copy)
        act_row.addWidget(self.btn_pin)
        act_row.addWidget(self.btn_del)
        pl.addLayout(act_row)

        splitter.addWidget(prev_card)
        splitter.setSizes([420, 420])
        lay.addWidget(splitter, 1)
        return page

    def _build_snippets_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.edit_snip_search = QLineEdit()
        self.edit_snip_search.setPlaceholderText("Filter snippets…")
        self.edit_snip_search.textChanged.connect(self._refresh_snippets)
        btn_new = QPushButton("New Snippet")
        btn_new.setObjectName("Primary")
        btn_new.clicked.connect(self._new_snippet)
        btn_edit = QPushButton("Edit")
        btn_edit.clicked.connect(self._edit_snippet)
        btn_copy = QPushButton("Copy Body")
        btn_copy.clicked.connect(self._copy_snippet)
        btn_del = QPushButton("Delete")
        btn_del.setObjectName("Danger")
        btn_del.clicked.connect(self._delete_snippet)
        top.addWidget(self.edit_snip_search, 1)
        top.addWidget(btn_new)
        top.addWidget(btn_edit)
        top.addWidget(btn_copy)
        top.addWidget(btn_del)
        lay.addLayout(top)

        self.list_snippets = QListWidget()
        self.list_snippets.currentRowChanged.connect(self._on_snippet_selected)
        self.list_snippets.itemDoubleClicked.connect(lambda _it: self._copy_snippet())
        self.txt_snip_preview = QPlainTextEdit()
        self.txt_snip_preview.setReadOnly(True)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.list_snippets)
        splitter.addWidget(self.txt_snip_preview)
        splitter.setSizes([380, 460])
        lay.addWidget(splitter, 1)
        return page

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        t = QLabel("Security & Retention Settings")
        t.setObjectName("Title")
        lay.addWidget(t)

        card = QFrame()
        card.setObjectName("Card")
        form = QFormLayout(card)
        form.setContentsMargins(18, 16, 18, 16)
        form.setSpacing(12)

        self.spin_max_items = QSpinBox()
        self.spin_max_items.setRange(20, 10_000)
        self.spin_max_items.setValue(int(self.store.get_setting("max_history", "300") or 300))
        form.addRow("Max unpinned history entries:", self.spin_max_items)

        self.spin_ttl = QSpinBox()
        self.spin_ttl.setRange(0, 1440)
        self.spin_ttl.setValue(int(self.store.get_setting("sensitive_ttl_min", "15") or 15))
        self.spin_ttl.setSuffix(" min (0 = never)")
        form.addRow("Auto-expire detected secrets after:", self.spin_ttl)

        btn_save = QPushButton("Save Retention Settings")
        btn_save.setObjectName("Primary")
        btn_save.clicked.connect(self._save_settings)
        form.addRow("", btn_save)
        lay.addWidget(card)

        sec_card = QFrame()
        sec_card.setObjectName("Card")
        sl = QVBoxLayout(sec_card)
        sl.setContentsMargins(18, 16, 18, 16)
        sl.setSpacing(10)
        st = QLabel("Master Password Encryption")
        st.setObjectName("SectionTitle")
        sl.addWidget(st)
        self.lbl_pw_status = QLabel()
        self.lbl_pw_status.setObjectName("Muted")
        sl.addWidget(self.lbl_pw_status)

        pw_btns = QHBoxLayout()
        btn_set_pw = QPushButton("Set / Change Master Password…")
        btn_set_pw.clicked.connect(self._change_password)
        btn_lock = QPushButton("Lock Vault Now")
        btn_lock.clicked.connect(self._lock_vault)
        pw_btns.addWidget(btn_set_pw)
        pw_btns.addWidget(btn_lock)
        pw_btns.addStretch(1)
        sl.addLayout(pw_btns)
        lay.addWidget(sec_card)

        self.lbl_stats = QLabel()
        self.lbl_stats.setObjectName("Muted")
        lay.addWidget(self.lbl_stats)
        lay.addStretch(1)
        return page

    def _build_locked_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card = QFrame()
        card.setObjectName("Card")
        card.setFixedWidth(360)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(24, 24, 24, 24)
        cl.setSpacing(12)
        t = QLabel("Vault Locked")
        t.setObjectName("Title")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit_unlock_pw = QLineEdit()
        self.edit_unlock_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_unlock_pw.setPlaceholderText("Master password")
        self.edit_unlock_pw.returnPressed.connect(self._unlock_from_page)
        btn = QPushButton("Unlock")
        btn.setObjectName("Primary")
        btn.clicked.connect(self._unlock_from_page)
        cl.addWidget(t)
        cl.addWidget(self.edit_unlock_pw)
        cl.addWidget(btn)
        lay.addWidget(card)
        return page

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(QIcon.fromTheme("clip-vault"), self)
        menu = QMenu()
        a_show = QAction("Open Clip Vault", self)
        a_show.triggered.connect(self.showNormal)
        a_pause = QAction("Toggle Pause Capture", self)
        a_pause.triggered.connect(self._toggle_pause)
        a_lock = QAction("Lock Vault", self)
        a_lock.triggered.connect(self._lock_vault)
        a_quit = QAction("Quit", self)
        a_quit.triggered.connect(QApplication.quit)
        menu.addAction(a_show)
        menu.addAction(a_pause)
        menu.addAction(a_lock)
        menu.addSeparator()
        menu.addAction(a_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.showNormal() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def _open_history(self, mode: str) -> None:
        self._current_filter = mode
        idx_map = {"all": 0, "pinned": 1, "sensitive": 2, "images": 3}
        self._highlight_nav(idx_map.get(mode, 0))
        if not self.store.is_unlocked:
            self.stack.setCurrentIndex(3)
            return
        self.stack.setCurrentIndex(0)
        self._refresh_clips()

    def _open_snippets(self) -> None:
        self._highlight_nav(4)
        if not self.store.is_unlocked:
            self.stack.setCurrentIndex(3)
            return
        self.stack.setCurrentIndex(1)
        self._refresh_snippets()

    def _open_settings(self) -> None:
        self._highlight_nav(5)
        self.stack.setCurrentIndex(2)
        self._refresh_stats()

    def _refresh_all(self) -> None:
        self._refresh_clips()
        self._refresh_snippets()
        self._refresh_stats()

    def _refresh_stats(self) -> None:
        st = self.store.stats()
        if st["password_protected"]:
            state = "Unlocked" if self.store.is_unlocked else "Locked"
            self.lbl_pw_status.setText(f"Master password enabled ({state}) — PBKDF2-SHA256 + Fernet.")
            self.badge_enc.setText(f"Locked" if not self.store.is_unlocked else "Password: ON")
            self.badge_enc.setObjectName("BadgeWarn" if not self.store.is_unlocked else "BadgeOk")
        else:
            self.lbl_pw_status.setText("Using automatic 0600 local keyfile (~/.local/share/clip-vault/vault.key).")
            self.badge_enc.setText("AES/Fernet: Active")
            self.badge_enc.setObjectName("BadgeOk")
        self.badge_enc.style().unpolish(self.badge_enc)
        self.badge_enc.style().polish(self.badge_enc)
        self.lbl_stats.setText(
            f"Vault DB: {st['total_clips']} clips ({st['pinned']} pinned, {st['sensitive']} sensitive, "
            f"{st['images']} images) · {st['snippets']} snippets · {st['db_size_bytes'] / 1024:.1f} KB"
        )

    def _refresh_clips(self) -> None:
        if not self.store.is_unlocked:
            return
        self._clips = self.store.list_clips(
            filter_mode=self._current_filter,
            search=self.edit_search.text(),
        )
        self.list_clips.clear()
        for e in self._clips:
            prefix = ("📌 " if e.pinned else "") + ("⚠ " if e.sensitive else "") + ("🖼 " if e.kind == "image" else "")
            item = QListWidgetItem(f"{prefix}{e.preview}")
            if e.sensitive:
                item.setForeground(QColor("#fbbf24"))
            elif e.pinned:
                item.setForeground(QColor("#7dcfff"))
            self.list_clips.addItem(item)

    def _refresh_snippets(self) -> None:
        if not self.store.is_unlocked:
            return
        self._snippets = self.store.list_snippets(self.edit_snip_search.text())
        self.list_snippets.clear()
        for s in self._snippets:
            trig = f" [{s.trigger}]" if s.trigger else ""
            self.list_snippets.addItem(f"{s.category} · {s.title}{trig}")

    def _on_clipboard_changed(self) -> None:
        if self.paused or not self.store.is_unlocked:
            return
        if self._ignore_next_clipboard:
            self._ignore_next_clipboard = False
            return
        mime = self.clipboard.mimeData()
        try:
            if mime.hasImage():
                img = self.clipboard.image()
                if not img.isNull():
                    buf = QBuffer()
                    buf.open(QIODevice.OpenModeFlag.WriteOnly)
                    img.save(buf, "PNG")
                    self.store.add_clip("image", bytes(buf.data()))
                    self._refresh_clips()
                    return
            if mime.hasText():
                text = mime.text()
                if text and text.strip():
                    self.store.add_text(text)
                    self._refresh_clips()
        except VaultLockedError:
            pass

    def _on_clip_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._clips):
            self.txt_preview.clear()
            self.lbl_clip_meta.setText("Select an item to preview.")
            self.lbl_img_preview.setVisible(False)
            self.txt_preview.setVisible(True)
            return
        e = self._clips[row]
        dt = datetime.fromtimestamp(e.created_at).strftime("%Y-%m-%d %H:%M:%S")
        exp = ""
        if e.expires_at:
            exp = f" · expires {datetime.fromtimestamp(e.expires_at).strftime('%H:%M')}"
        self.lbl_clip_meta.setText(f"#{e.id} · {e.kind.upper()} · {dt}{exp}")
        self.edit_tags.setText(e.tags)
        if e.kind == "image":
            img = QImage.fromData(e.content, "PNG")
            pix = QPixmap.fromImage(img).scaled(380, 320, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.lbl_img_preview.setPixmap(pix)
            self.lbl_img_preview.setVisible(True)
            self.txt_preview.setVisible(False)
        else:
            self.txt_preview.setPlainText(e.text)
            self.txt_preview.setVisible(True)
            self.lbl_img_preview.setVisible(False)

    def _copy_selected_clip(self) -> None:
        row = self.list_clips.currentRow()
        if row < 0 or row >= len(self._clips):
            return
        e = self._clips[row]
        self._ignore_next_clipboard = True
        if e.kind == "image":
            self.clipboard.setImage(QImage.fromData(e.content, "PNG"))
        else:
            self.clipboard.setText(e.text)

    def _toggle_pin_selected(self) -> None:
        row = self.list_clips.currentRow()
        if row < 0 or row >= len(self._clips):
            return
        e = self._clips[row]
        self.store.set_pinned(e.id, not e.pinned)
        self._refresh_clips()

    def _save_selected_tags(self) -> None:
        row = self.list_clips.currentRow()
        if row < 0 or row >= len(self._clips):
            return
        self.store.set_tags(self._clips[row].id, self.edit_tags.text())
        self._refresh_clips()

    def _delete_selected_clip(self) -> None:
        row = self.list_clips.currentRow()
        if row < 0 or row >= len(self._clips):
            return
        self.store.delete_clip(self._clips[row].id)
        self._refresh_clips()

    def _add_manual_note(self) -> None:
        if not self.store.is_unlocked:
            return
        text, ok = QInputDialog.getMultiLineText(self, __app_name__, "Enter note/text to store encrypted:")
        if ok and text.strip():
            self.store.add_text(text)
            self._refresh_clips()

    def _clear_unpinned(self) -> None:
        if QMessageBox.question(self, __app_name__, "Delete all unpinned clipboard history?") != QMessageBox.StandardButton.Yes:
            return
        self.store.clear_unpinned()
        self._refresh_clips()

    def _on_snippet_selected(self, row: int) -> None:
        if 0 <= row < len(self._snippets):
            self.txt_snip_preview.setPlainText(self._snippets[row].body)
        else:
            self.txt_snip_preview.clear()

    def _new_snippet(self) -> None:
        dlg = SnippetDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.edit_title.text().strip():
            self.store.save_snippet(
                dlg.edit_title.text(),
                dlg.edit_body.toPlainText(),
                category=dlg.edit_category.text(),
                trigger=dlg.edit_trigger.text(),
            )
            self._refresh_snippets()

    def _edit_snippet(self) -> None:
        row = self.list_snippets.currentRow()
        if row < 0 or row >= len(self._snippets):
            return
        s = self._snippets[row]
        dlg = SnippetDialog(self, s)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.edit_title.text().strip():
            self.store.save_snippet(
                dlg.edit_title.text(),
                dlg.edit_body.toPlainText(),
                category=dlg.edit_category.text(),
                trigger=dlg.edit_trigger.text(),
                snippet_id=s.id,
            )
            self._refresh_snippets()

    def _copy_snippet(self) -> None:
        row = self.list_snippets.currentRow()
        if row < 0 or row >= len(self._snippets):
            return
        self._ignore_next_clipboard = True
        self.clipboard.setText(self._snippets[row].body)

    def _delete_snippet(self) -> None:
        row = self.list_snippets.currentRow()
        if row < 0 or row >= len(self._snippets):
            return
        self.store.delete_snippet(self._snippets[row].id)
        self._refresh_snippets()

    def _toggle_pause(self) -> None:
        self.paused = not self.paused
        self.btn_pause.setText("Resume Capture" if self.paused else "Pause Capture")

    def _save_settings(self) -> None:
        self.store.set_setting("max_history", str(self.spin_max_items.value()))
        self.store.set_setting("sensitive_ttl_min", str(self.spin_ttl.value()))
        if self.store.is_unlocked:
            self.store.prune_expired_and_overflow()
        self._refresh_stats()
        QMessageBox.information(self, __app_name__, "Settings saved.")

    def _change_password(self) -> None:
        if not self.store.is_unlocked:
            self._prompt_unlock()
            return
        pw, ok = QInputDialog.getText(
            self,
            __app_name__,
            "New master password (leave blank to revert to 0600 keyfile):",
            QLineEdit.EchoMode.Password,
        )
        if not ok:
            return
        self.store.set_master_password(pw)
        self._refresh_stats()
        QMessageBox.information(self, __app_name__, "Encryption key updated successfully.")

    def _lock_vault(self) -> None:
        if not self.store.is_password_protected:
            QMessageBox.information(self, __app_name__, "Set a master password in Security & Settings first to lock the vault.")
            return
        self.store.lock()
        self.list_clips.clear()
        self.txt_preview.clear()
        self.list_snippets.clear()
        self.txt_snip_preview.clear()
        self.stack.setCurrentIndex(3)
        self._refresh_stats()

    def _prompt_unlock(self) -> None:
        self.stack.setCurrentIndex(3)
        self._refresh_stats()

    def _unlock_from_page(self) -> None:
        pw = self.edit_unlock_pw.text()
        self.edit_unlock_pw.clear()
        if self.store.unlock(pw):
            self.stack.setCurrentIndex(0)
            self._refresh_all()
        else:
            QMessageBox.warning(self, __app_name__, "Incorrect master password.")

    def _periodic_prune(self) -> None:
        if self.store.is_unlocked:
            self.store.prune_expired_and_overflow()


def run_gui() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    win = ClipVaultWindow()
    win.show()
    return app.exec()
