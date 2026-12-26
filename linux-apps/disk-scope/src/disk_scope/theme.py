"""Shared TokyoNight-Sapphire dark stylesheet for Disk Scope."""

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
QLabel#StatValue {
    font-size: 20px;
    font-weight: 700;
    color: #7dcfff;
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
    padding: 3px 9px;
    font-weight: 600;
}
QLabel#BadgeWarn {
    background-color: #362814;
    color: #fbbf24;
    border: 1px solid #f59e0b;
    border-radius: 8px;
    padding: 3px 9px;
    font-weight: 600;
}
QLabel#BadgeInfo {
    background-color: #172a45;
    color: #7dcfff;
    border: 1px solid #7aa2f7;
    border-radius: 8px;
    padding: 3px 9px;
    font-weight: 600;
}
QLineEdit, QComboBox, QTableWidget, QTreeWidget, QSpinBox {
    background-color: #141722;
    color: #f1f5f9;
    border: 1px solid #333b54;
    border-radius: 7px;
    padding: 5px 8px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #7aa2f7;
}
QComboBox QAbstractItemView {
    background-color: #141722;
    color: #e2e8f0;
    selection-background-color: #263554;
    border: 1px solid #333b54;
}
QTableWidget, QTreeWidget {
    gridline-color: #23283b;
    alternate-background-color: #191d2b;
    selection-background-color: #243554;
    selection-color: #f8fafc;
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
QPushButton#Primary { background-color: #2563eb; color: #f8fafc; border-color: #7aa2f7; }
QPushButton#Primary:hover { background-color: #1d4ed8; }
QPushButton#Danger { background-color: #3a1922; color: #fb7185; border-color: #ef4444; }
QPushButton#Danger:hover { background-color: #4c1d2a; }
QPushButton#NavBtn {
    text-align: left;
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 9px 12px;
    color: #94a3b8;
    font-weight: 600;
}
QPushButton#NavBtn:hover {
    background-color: #1c2030;
    color: #e2e8f0;
}
QPushButton#NavBtn[active="true"] {
    background-color: #172a45;
    color: #7dcfff;
    border: 1px solid #2d4d7a;
}
QProgressBar {
    background-color: #141722;
    border: 1px solid #333b54;
    border-radius: 6px;
    text-align: center;
    color: #f8fafc;
    height: 16px;
}
QProgressBar::chunk {
    background-color: #7aa2f7;
    border-radius: 5px;
}
QScrollBar:vertical { background: #12141c; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #333b54; border-radius: 5px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #12141c; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: #333b54; border-radius: 5px; min-width: 24px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QSplitter::handle { background-color: #272c3f; width: 3px; height: 3px; }
"""
