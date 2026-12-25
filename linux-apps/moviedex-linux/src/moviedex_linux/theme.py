"""TokyoNight-Sapphire dark theme stylesheet matching workspace AGENTS.md."""

from __future__ import annotations

PALETTE = {
    "bg_base": "#161822",
    "bg_sidebar": "#12141c",
    "bg_card": "#1e2230",
    "border_card": "#2d3348",
    "bg_input": "#141722",
    "border_input": "#333b54",
    "text_primary": "#e2e8f0",
    "text_heading": "#f8fafc",
    "text_muted": "#94a3b8",
    "accent_cyan": "#7dcfff",
    "accent_blue": "#7aa2f7",
    "ok_bg": "#14332a",
    "ok_fg": "#4ade80",
    "warn_bg": "#362814",
    "warn_fg": "#fbbf24",
    "error_bg": "#3a1922",
    "error_fg": "#fb7185",
    "info_bg": "#172a45",
    "info_fg": "#7dcfff",
}

TOKYO_NIGHT_QSS = f"""
QMainWindow, QDialog {{
    background-color: {PALETTE['bg_base']};
    color: {PALETTE['text_primary']};
    font-family: "Inter", "Noto Sans", "Ubuntu", "Cantarell", sans-serif;
    font-size: 13px;
}}

QWidget {{
    color: {PALETTE['text_primary']};
    background-color: transparent;
}}

QWidget#RootSurface {{
    background-color: {PALETTE['bg_base']};
}}

QFrame#Sidebar {{
    background-color: {PALETTE['bg_sidebar']};
    border-right: 1px solid {PALETTE['border_card']};
}}

QFrame#TopBar {{
    background-color: {PALETTE['bg_sidebar']};
    border-bottom: 1px solid {PALETTE['border_card']};
}}

QLabel#BrandTitle {{
    color: {PALETTE['text_heading']};
    font-size: 20px;
    font-weight: 800;
    letter-spacing: 0.4px;
}}

QLabel#PageHeading {{
    color: {PALETTE['text_heading']};
    font-size: 22px;
    font-weight: 700;
}}

QLabel#SectionHeading {{
    color: {PALETTE['text_heading']};
    font-size: 16px;
    font-weight: 700;
}}

QLabel#MutedText {{
    color: {PALETTE['text_muted']};
    font-size: 12px;
}}

QPushButton#NavButton {{
    background-color: transparent;
    color: {PALETTE['text_muted']};
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 10px 14px;
    text-align: left;
    font-size: 13px;
    font-weight: 600;
}}

QPushButton#NavButton:hover {{
    background-color: {PALETTE['bg_card']};
    color: {PALETTE['text_heading']};
}}

QPushButton#NavButton:checked {{
    background-color: {PALETTE['info_bg']};
    color: {PALETTE['accent_cyan']};
    border: 1px solid #264873;
}}

QPushButton {{
    background-color: {PALETTE['bg_card']};
    color: {PALETTE['text_primary']};
    border: 1px solid {PALETTE['border_card']};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}}

QPushButton:hover {{
    border-color: {PALETTE['accent_blue']};
    color: {PALETTE['text_heading']};
}}

QPushButton:pressed {{
    background-color: #252b3d;
}}

QPushButton:disabled {{
    color: #5b647a;
    border-color: #232838;
}}

QPushButton#PrimaryButton {{
    background-color: {PALETTE['accent_blue']};
    color: #0e121b;
    border: 1px solid {PALETTE['accent_blue']};
    font-weight: 700;
    padding: 9px 18px;
    border-radius: 8px;
}}

QPushButton#PrimaryButton:hover {{
    background-color: {PALETTE['accent_cyan']};
    border-color: {PALETTE['accent_cyan']};
}}

QPushButton#DangerButton {{
    background-color: {PALETTE['error_bg']};
    color: {PALETTE['error_fg']};
    border: 1px solid #5e2433;
}}

QPushButton#DangerButton:hover {{
    background-color: #4d202c;
}}

QFrame#Card, QGroupBox {{
    background-color: {PALETTE['bg_card']};
    border: 1px solid {PALETTE['border_card']};
    border-radius: 12px;
}}

QGroupBox {{
    margin-top: 14px;
    padding: 16px 14px 14px 14px;
    font-weight: 700;
    color: {PALETTE['text_heading']};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {PALETTE['accent_cyan']};
}}

QFrame#PosterCard {{
    background-color: {PALETTE['bg_card']};
    border: 1px solid {PALETTE['border_card']};
    border-radius: 10px;
}}

QFrame#PosterCard:hover {{
    border: 1px solid {PALETTE['accent_cyan']};
    background-color: #24293a;
}}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{
    background-color: {PALETTE['bg_input']};
    color: {PALETTE['text_primary']};
    border: 1px solid {PALETTE['border_input']};
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: {PALETTE['accent_blue']};
    selection-color: #0e121b;
}}

QLineEdit:focus, QTextEdit:focus, QComboBox:focus {{
    border-color: {PALETTE['accent_cyan']};
}}

QComboBox::drop-down {{
    border: none;
    width: 24px;
}}

QComboBox QAbstractItemView {{
    background-color: {PALETTE['bg_card']};
    color: {PALETTE['text_primary']};
    border: 1px solid {PALETTE['border_input']};
    selection-background-color: {PALETTE['info_bg']};
    selection-color: {PALETTE['accent_cyan']};
}}

QTableWidget, QListWidget {{
    background-color: {PALETTE['bg_input']};
    color: {PALETTE['text_primary']};
    border: 1px solid {PALETTE['border_input']};
    border-radius: 10px;
    gridline-color: {PALETTE['border_card']};
    alternate-background-color: #181c29;
}}

QTableWidget::item, QListWidget::item {{
    padding: 6px 8px;
}}

QTableWidget::item:selected, QListWidget::item:selected {{
    background-color: {PALETTE['info_bg']};
    color: {PALETTE['accent_cyan']};
}}

QHeaderView::section {{
    background-color: {PALETTE['bg_card']};
    color: {PALETTE['text_muted']};
    border: none;
    border-bottom: 1px solid {PALETTE['border_card']};
    padding: 8px 10px;
    font-weight: 700;
}}

QTabWidget::pane {{
    border: 1px solid {PALETTE['border_card']};
    border-radius: 10px;
    background-color: {PALETTE['bg_base']};
}}

QTabBar::tab {{
    background-color: {PALETTE['bg_sidebar']};
    color: {PALETTE['text_muted']};
    border: 1px solid {PALETTE['border_card']};
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 8px 16px;
    margin-right: 4px;
    font-weight: 600;
}}

QTabBar::tab:selected {{
    background-color: {PALETTE['bg_card']};
    color: {PALETTE['accent_cyan']};
}}

QScrollArea {{
    border: none;
    background-color: transparent;
}}

QScrollBar:vertical {{
    background: {PALETTE['bg_sidebar']};
    width: 10px;
    margin: 2px;
    border-radius: 5px;
}}

QScrollBar::handle:vertical {{
    background: #30374d;
    min-height: 28px;
    border-radius: 5px;
}}

QScrollBar::handle:vertical:hover {{
    background: {PALETTE['accent_blue']};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: {PALETTE['bg_sidebar']};
    height: 10px;
    margin: 2px;
    border-radius: 5px;
}}

QScrollBar::handle:horizontal {{
    background: #30374d;
    min-width: 28px;
    border-radius: 5px;
}}

QScrollBar::handle:horizontal:hover {{
    background: {PALETTE['accent_blue']};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QSlider::groove:horizontal {{
    border: none;
    height: 6px;
    background: #2b3247;
    border-radius: 3px;
}}

QSlider::sub-page:horizontal {{
    background: {PALETTE['accent_cyan']};
    border-radius: 3px;
}}

QSlider::handle:horizontal {{
    background: {PALETTE['text_heading']};
    border: 2px solid {PALETTE['accent_cyan']};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}

QProgressBar {{
    background-color: {PALETTE['bg_input']};
    border: 1px solid {PALETTE['border_card']};
    border-radius: 6px;
    text-align: center;
    color: {PALETTE['text_heading']};
}}

QProgressBar::chunk {{
    background-color: {PALETTE['accent_cyan']};
    border-radius: 5px;
}}

QLabel#BadgeOk {{
    background-color: {PALETTE['ok_bg']};
    color: {PALETTE['ok_fg']};
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#BadgeWarn {{
    background-color: {PALETTE['warn_bg']};
    color: {PALETTE['warn_fg']};
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#BadgeError {{
    background-color: {PALETTE['error_bg']};
    color: {PALETTE['error_fg']};
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 700;
}}

QLabel#BadgeInfo {{
    background-color: {PALETTE['info_bg']};
    color: {PALETTE['info_fg']};
    border-radius: 6px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 700;
}}
"""
