"""TokyoNight-Sapphire dark theme matching /home/linux/Project/AGENTS.md."""

from __future__ import annotations

# Exact workspace palette tokens
BG_BASE = "#161822"
BG_SIDEBAR = "#12141c"
BG_CARD = "#1e2230"
BORDER_CARD = "#2d3348"
BG_INPUT = "#141722"
BORDER_INPUT = "#333b54"
TEXT_PRIMARY = "#e2e8f0"
TEXT_HEADING = "#f8fafc"
TEXT_MUTED = "#94a3b8"
ACCENT_CYAN = "#7dcfff"
ACCENT_BLUE = "#7aa2f7"

BADGE_OK_BG = "#14332a"
BADGE_OK_FG = "#4ade80"
BADGE_WARN_BG = "#362814"
BADGE_WARN_FG = "#fbbf24"
BADGE_ERR_BG = "#3a1922"
BADGE_ERR_FG = "#fb7185"
BADGE_INFO_BG = "#172a45"
BADGE_INFO_FG = "#7dcfff"

DARK_STYLESHEET = f"""
QMainWindow, QDialog {{
    background-color: {BG_BASE};
    color: {TEXT_PRIMARY};
    font-family: "Inter", "Noto Sans", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QWidget {{
    background-color: transparent;
    color: {TEXT_PRIMARY};
}}

#Sidebar {{
    background-color: {BG_SIDEBAR};
    border-right: 1px solid {BORDER_CARD};
}}

#SidebarTitle {{
    color: {TEXT_HEADING};
    font-size: 16px;
    font-weight: 700;
}}

#SidebarSubtitle {{
    color: {TEXT_MUTED};
    font-size: 11px;
}}

QPushButton#NavButton {{
    text-align: left;
    padding: 9px 14px;
    border-radius: 8px;
    border: 1px solid transparent;
    color: {TEXT_MUTED};
    background-color: transparent;
    font-weight: 500;
}}

QPushButton#NavButton:hover {{
    background-color: #1a1e2e;
    color: {TEXT_PRIMARY};
}}

QPushButton#NavButton:checked {{
    background-color: {BADGE_INFO_BG};
    border: 1px solid {ACCENT_BLUE};
    color: {ACCENT_CYAN};
    font-weight: 600;
}}

QFrame#Card, QGroupBox {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_CARD};
    border-radius: 10px;
}}

QGroupBox {{
    margin-top: 12px;
    padding-top: 16px;
    font-weight: 600;
    color: {TEXT_HEADING};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {ACCENT_CYAN};
}}

QLabel#PageTitle {{
    color: {TEXT_HEADING};
    font-size: 20px;
    font-weight: 700;
}}

QLabel#PageSubtitle {{
    color: {TEXT_MUTED};
    font-size: 12px;
}}

QLabel#CardTitle {{
    color: {TEXT_HEADING};
    font-size: 14px;
    font-weight: 600;
}}

QLabel#Muted {{
    color: {TEXT_MUTED};
}}

QPushButton {{
    background-color: #252b3d;
    border: 1px solid {BORDER_INPUT};
    border-radius: 7px;
    padding: 6px 14px;
    color: {TEXT_PRIMARY};
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: #2f3750;
    border-color: {ACCENT_BLUE};
}}

QPushButton:pressed {{
    background-color: #1c2130;
}}

QPushButton#PrimaryButton {{
    background-color: #1f4f73;
    border: 1px solid {ACCENT_CYAN};
    color: {TEXT_HEADING};
    font-weight: 600;
}}

QPushButton#PrimaryButton:hover {{
    background-color: #27628f;
}}

QPushButton#DangerButton {{
    background-color: {BADGE_ERR_BG};
    border: 1px solid {BADGE_ERR_FG};
    color: {BADGE_ERR_FG};
}}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background-color: {BG_INPUT};
    border: 1px solid {BORDER_INPUT};
    border-radius: 6px;
    padding: 6px 8px;
    color: {TEXT_PRIMARY};
    selection-background-color: #264f78;
    selection-color: {TEXT_HEADING};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{
    border-color: {ACCENT_CYAN};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_INPUT};
    color: {TEXT_PRIMARY};
    selection-background-color: {BADGE_INFO_BG};
    selection-color: {ACCENT_CYAN};
}}

QTableWidget, QListWidget {{
    background-color: {BG_INPUT};
    border: 1px solid {BORDER_INPUT};
    border-radius: 8px;
    gridline-color: {BORDER_CARD};
    alternate-background-color: #181c29;
    color: {TEXT_PRIMARY};
}}

QHeaderView::section {{
    background-color: {BG_CARD};
    color: {TEXT_MUTED};
    padding: 6px 10px;
    border: none;
    border-bottom: 1px solid {BORDER_CARD};
    font-weight: 600;
}}

QCheckBox {{
    spacing: 8px;
    color: {TEXT_PRIMARY};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {BORDER_INPUT};
    background-color: {BG_INPUT};
}}

QCheckBox::indicator:checked {{
    background-color: {ACCENT_BLUE};
    border-color: {ACCENT_CYAN};
}}

QScrollBar:vertical {{
    background: {BG_BASE};
    width: 10px;
    margin: 0;
}}

QScrollBar::handle:vertical {{
    background: #333b54;
    border-radius: 5px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: #475273;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}

QTabWidget::pane {{
    border: 1px solid {BORDER_CARD};
    border-radius: 8px;
    background-color: {BG_CARD};
}}

QTabBar::tab {{
    background-color: {BG_INPUT};
    color: {TEXT_MUTED};
    padding: 7px 14px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 2px;
}}

QTabBar::tab:selected {{
    background-color: {BG_CARD};
    color: {ACCENT_CYAN};
    border-bottom: 2px solid {ACCENT_CYAN};
}}

QProgressBar {{
    background-color: {BG_INPUT};
    border: 1px solid {BORDER_INPUT};
    border-radius: 6px;
    text-align: center;
    color: {TEXT_HEADING};
    height: 18px;
}}

QProgressBar::chunk {{
    background-color: {ACCENT_BLUE};
    border-radius: 5px;
}}
"""


def badge_style(kind: str) -> str:
    palette = {
        "ok": (BADGE_OK_BG, BADGE_OK_FG),
        "warn": (BADGE_WARN_BG, BADGE_WARN_FG),
        "error": (BADGE_ERR_BG, BADGE_ERR_FG),
        "info": (BADGE_INFO_BG, BADGE_INFO_FG),
    }
    bg, fg = palette.get(kind, (BADGE_INFO_BG, BADGE_INFO_FG))
    return (
        f"background-color: {bg}; color: {fg}; border: 1px solid {fg};"
        "border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
    )
