"""Shared UI table, sorting, and context-menu helpers for TimeStats."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMenu,
    QMessageBox,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ..config import DEFAULT_CATEGORIES
from ..db import Database


class SortableTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically via Qt.ItemDataRole.UserRole when available."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        v1 = self.data(Qt.ItemDataRole.UserRole)
        v2 = other.data(Qt.ItemDataRole.UserRole)
        if v1 is not None and v2 is not None:
            try:
                return float(v1) < float(v2)
            except (TypeError, ValueError):
                return str(v1).lower() < str(v2).lower()
        return super().__lt__(other)


def make_table_item(
    text: str,
    *,
    sort_value: float | int | str | None = None,
    align_right: bool = False,
    user_payload: object | None = None,
) -> SortableTableItem:
    """Create a SortableTableItem with optional numeric sort key and payload."""
    item = SortableTableItem(text)
    if sort_value is not None:
        item.setData(Qt.ItemDataRole.UserRole, sort_value)
    if user_payload is not None:
        item.setData(Qt.ItemDataRole.UserRole + 1, user_payload)
    if align_right:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return item


def open_add_rule_dialog(
    parent: QWidget,
    db: Database,
    *,
    match_field: str,
    pattern: str,
    on_changed: Callable[[], None] | None = None,
) -> None:
    """Prompt the user to add a category rule prefilled from a table row."""
    dlg = QDialog(parent)
    dlg.setWindowTitle("Add Category Rule")
    form = QFormLayout(dlg)

    prio_spin = QSpinBox()
    prio_spin.setRange(1, 999)
    prio_spin.setValue(5)

    field_combo = QComboBox()
    field_combo.addItems(["domain", "app", "title"])
    idx_f = field_combo.findText(match_field)
    if idx_f >= 0:
        field_combo.setCurrentIndex(idx_f)

    pat_edit = QLineEdit(pattern)
    cat_combo = QComboBox()
    cat_combo.addItems(DEFAULT_CATEGORIES)

    form.addRow("Priority (lower first):", prio_spin)
    form.addRow("Match Field:", field_combo)
    form.addRow("Pattern:", pat_edit)
    form.addRow("Category:", cat_combo)

    btns = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    btns.accepted.connect(dlg.accept)
    btns.rejected.connect(dlg.reject)
    form.addRow(btns)

    if dlg.exec() != QDialog.DialogCode.Accepted:
        return
    pat_val = pat_edit.text().strip()
    if not pat_val:
        return
    db.add_category_rule(
        prio_spin.value(),
        field_combo.currentText(),
        pat_val,
        cat_combo.currentText(),
    )
    updated = db.recategorize_all()
    QMessageBox.information(
        parent,
        "Category Rule Added",
        f"Added rule '{pat_val}' -> {cat_combo.currentText()}.\nRe-categorized {updated} historical session(s).",
    )
    if on_changed:
        on_changed()


def show_entity_context_menu(
    parent: QWidget,
    table: QTableWidget,
    pos: QPoint,
    db: Database | None,
    *,
    app_name: str | None = None,
    site_domain: str | None = None,
    on_changed: Callable[[], None] | None = None,
) -> None:
    """Display a right-click menu to add a category rule or ignore the selected app/domain."""
    if db is None or (not app_name and not site_domain):
        return
    menu = QMenu(parent)

    act_rule = None
    act_ignore_app = None
    act_ignore_dom = None

    if site_domain:
        act_rule = menu.addAction(f"Add Category Rule for '{site_domain}'...")
        act_ignore_dom = menu.addAction(f"Ignore Domain '{site_domain}'")
    if app_name:
        if act_rule is None:
            act_rule = menu.addAction(f"Add Category Rule for '{app_name}'...")
        else:
            menu.addSeparator()
        act_ignore_app = menu.addAction(f"Ignore App '{app_name}'")

    chosen = menu.exec(table.viewport().mapToGlobal(pos))
    if chosen is None:
        return
    if chosen == act_rule:
        field = "domain" if site_domain else "app"
        pat = site_domain or app_name or ""
        open_add_rule_dialog(
            parent, db, match_field=field, pattern=pat, on_changed=on_changed
        )
    elif chosen == act_ignore_dom and site_domain:
        added = db.add_ignored_item("domain", site_domain)
        msg = (
            f"Added '{site_domain}' to ignored domains."
            if added
            else f"'{site_domain}' is already ignored."
        )
        QMessageBox.information(parent, "Ignore Domain", msg)
        if on_changed:
            on_changed()
    elif chosen == act_ignore_app and app_name:
        added = db.add_ignored_item("app", app_name)
        msg = (
            f"Added '{app_name}' to ignored apps."
            if added
            else f"'{app_name}' is already ignored."
        )
        QMessageBox.information(parent, "Ignore App", msg)
        if on_changed:
            on_changed()
