"""Scientific dark-slate theme and color palette for TimeStats UI."""

from __future__ import annotations

PALETTE = {
    "bg": "#0b1120",
    "surface": "#111827",
    "card": "#1e293b",
    "card_alt": "#162032",
    "border": "#334155",
    "text": "#f1f5f9",
    "text_muted": "#94a3b8",
    "accent": "#38bdf8",
    "accent2": "#818cf8",
    "green": "#34d399",
    "amber": "#fbbf24",
    "red": "#f87171",
    "pink": "#f472b6",
    "teal": "#2dd4bf",
}

SERIES_COLORS = [
    "#38bdf8",  # Sky
    "#818cf8",  # Indigo
    "#34d399",  # Emerald
    "#fbbf24",  # Amber
    "#f472b6",  # Pink
    "#2dd4bf",  # Teal
    "#fb923c",  # Orange
    "#a78bfa",  # Violet
    "#60a5fa",  # Blue
    "#4ade80",  # Green
]

CATEGORY_COLORS = {
    "Academic & Stats": "#818cf8",
    "Coding & Dev": "#38bdf8",
    "Research & Docs": "#2dd4bf",
    "Productivity": "#34d399",
    "Communication": "#fbbf24",
    "Media & Video": "#f472b6",
    "Social & Forums": "#fb923c",
    "System & Utilities": "#94a3b8",
    "Other": "#64748b",
}

APP_STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {PALETTE['bg']};
    color: {PALETTE['text']};
    font-family: "Inter", "Segoe UI", "Ubuntu", sans-serif;
    font-size: 13px;
}}
QFrame#Card, QGroupBox {{
    background-color: {PALETTE['card']};
    border: 1px solid {PALETTE['border']};
    border-radius: 8px;
}}
QGroupBox {{
    margin-top: 12px;
    padding-top: 14px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {PALETTE['accent']};
}}
QFrame#Sidebar {{
    background-color: {PALETTE['surface']};
    border-right: 1px solid {PALETTE['border']};
}}
QFrame#TopBar {{
    background-color: {PALETTE['surface']};
    border-bottom: 1px solid {PALETTE['border']};
}}
QPushButton#NavBtn {{
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-radius: 6px;
    color: {PALETTE['text_muted']};
    background-color: transparent;
    font-weight: 500;
}}
QPushButton#NavBtn:hover {{
    background-color: {PALETTE['card']};
    color: {PALETTE['text']};
}}
QPushButton#NavBtn[active="true"] {{
    background-color: #1d4ed8;
    color: #ffffff;
    font-weight: 600;
}}
QPushButton {{
    background-color: {PALETTE['card']};
    border: 1px solid {PALETTE['border']};
    border-radius: 6px;
    padding: 6px 12px;
    color: {PALETTE['text']};
}}
QPushButton:hover {{
    border-color: {PALETTE['accent']};
    background-color: #26354d;
}}
QPushButton#PrimaryBtn {{
    background-color: #0284c7;
    border-color: #0ea5e9;
    color: #ffffff;
    font-weight: 600;
}}
QPushButton#PrimaryBtn:hover {{
    background-color: #0369a1;
}}
QComboBox, QLineEdit, QDateTimeEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {PALETTE['card_alt']};
    border: 1px solid {PALETTE['border']};
    border-radius: 6px;
    padding: 5px 8px;
    color: {PALETTE['text']};
}}
QComboBox::drop-down {{
    border: none;
}}
QTableWidget, QTreeWidget {{
    background-color: {PALETTE['card_alt']};
    alternate-background-color: {PALETTE['card']};
    border: 1px solid {PALETTE['border']};
    border-radius: 6px;
    gridline-color: {PALETTE['border']};
    selection-background-color: #1e40af;
}}
QHeaderView::section {{
    background-color: {PALETTE['surface']};
    color: {PALETTE['text_muted']};
    border: none;
    border-bottom: 1px solid {PALETTE['border']};
    border-right: 1px solid {PALETTE['border']};
    padding: 6px 8px;
    font-weight: 600;
}}
QScrollArea {{
    border: none;
}}
QCheckBox {{
    spacing: 6px;
}}
QLabel#KpiTitle {{
    color: {PALETTE['text_muted']};
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
}}
QLabel#KpiValue {{
    color: {PALETTE['text']};
    font-size: 20px;
    font-weight: 700;
}}
QLabel#KpiSub {{
    color: {PALETTE['accent']};
    font-size: 11px;
}}
QTabWidget::pane {{
    border: 1px solid {PALETTE['border']};
    border-radius: 6px;
    background-color: {PALETTE['bg']};
    top: -1px;
}}
QTabBar::tab {{
    background-color: {PALETTE['surface']};
    color: {PALETTE['text_muted']};
    border: 1px solid {PALETTE['border']};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 3px;
    font-weight: 500;
}}
QTabBar::tab:selected {{
    background-color: {PALETTE['card']};
    color: {PALETTE['accent']};
    font-weight: 700;
}}
QTabBar::tab:hover:!selected {{
    background-color: {PALETTE['card_alt']};
    color: {PALETTE['text']};
}}
"""
