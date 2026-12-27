"""TokyoNight-Sapphire dark stylesheet for WinUSB Flasher."""

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #161822;
    color: #e2e8f0;
    font-family: "Ubuntu", "Cantarell", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
QDialog {
    background-color: #161822;
    color: #e2e8f0;
}
QFrame#HeaderBar {
    background-color: #12141c;
    border-bottom: 1px solid #2d3348;
}
QFrame#Card {
    background-color: #1e2230;
    border: 1px solid #2d3348;
    border-radius: 10px;
}
QFrame#DropZone {
    background-color: #141722;
    border: 2px dashed #333b54;
    border-radius: 10px;
}
QFrame#DropZone[dragActive="true"] {
    background-color: #172a45;
    border: 2px dashed #7dcfff;
}
QLabel {
    background-color: transparent;
}
QLabel#AppTitle {
    font-size: 20px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel#Subtitle {
    color: #94a3b8;
    font-size: 12px;
}
QLabel#StepTitle {
    font-size: 13px;
    font-weight: 700;
    color: #7dcfff;
    letter-spacing: 0.3px;
}
QLabel#FileName {
    font-size: 14px;
    font-weight: 600;
    color: #f8fafc;
}
QLabel#Muted {
    color: #94a3b8;
    font-size: 12px;
}
QLabel#BadgeOk {
    background-color: #14332a;
    color: #4ade80;
    border: 1px solid #22c55e;
    border-radius: 6px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#BadgeWarn {
    background-color: #362814;
    color: #fbbf24;
    border: 1px solid #d97706;
    border-radius: 6px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#BadgeError {
    background-color: #3a1922;
    color: #fb7185;
    border: 1px solid #e11d48;
    border-radius: 6px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 600;
}
QLabel#BadgeInfo {
    background-color: #172a45;
    color: #7dcfff;
    border: 1px solid #38bdf8;
    border-radius: 6px;
    padding: 2px 9px;
    font-size: 12px;
    font-weight: 600;
}
QLineEdit, QComboBox, QPlainTextEdit {
    background-color: #141722;
    color: #e2e8f0;
    border: 1px solid #333b54;
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: #2c4a7c;
    selection-color: #f8fafc;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 1px solid #7aa2f7;
}
QLineEdit:disabled, QComboBox:disabled {
    color: #64748b;
    background-color: #12141c;
}
QComboBox::drop-down {
    border: none;
    width: 26px;
}
QComboBox::down-arrow {
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #94a3b8;
    margin-right: 8px;
}
QComboBox QAbstractItemView {
    background-color: #141722;
    color: #e2e8f0;
    border: 1px solid #333b54;
    selection-background-color: #263b5e;
    selection-color: #f8fafc;
    outline: none;
    padding: 4px;
}
QPushButton {
    background-color: #252b3d;
    color: #e2e8f0;
    border: 1px solid #3a435e;
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #2f374f;
    border-color: #7aa2f7;
}
QPushButton:pressed {
    background-color: #1c2030;
}
QPushButton:disabled {
    background-color: #1a1d28;
    color: #64748b;
    border-color: #262b3b;
}
QPushButton#PrimaryButton {
    background-color: #2563eb;
    color: #f8fafc;
    border: 1px solid #3b82f6;
    font-size: 14px;
    font-weight: 700;
    padding: 10px 22px;
    border-radius: 8px;
}
QPushButton#PrimaryButton:hover {
    background-color: #1d4ed8;
    border-color: #7dcfff;
}
QPushButton#PrimaryButton:pressed {
    background-color: #1e40af;
}
QPushButton#PrimaryButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}
QPushButton#DangerButton {
    background-color: #3a1922;
    color: #fb7185;
    border: 1px solid #9f1239;
    padding: 8px 16px;
}
QPushButton#DangerButton:hover {
    background-color: #4c1d2b;
    border-color: #fb7185;
}
QPushButton#EjectButton {
    background-color: #14332a;
    color: #4ade80;
    border: 1px solid #16a34a;
    padding: 10px 18px;
}
QPushButton#EjectButton:hover {
    background-color: #1a4437;
    border-color: #4ade80;
}
QPushButton#LinkButton {
    background-color: transparent;
    border: none;
    color: #7dcfff;
    padding: 2px 4px;
    font-weight: 600;
    font-size: 12px;
}
QPushButton#LinkButton:hover {
    color: #a5e3ff;
    text-decoration: underline;
}
QCheckBox {
    spacing: 8px;
    color: #e2e8f0;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 4px;
    border: 1px solid #3a435e;
    background-color: #141722;
}
QCheckBox::indicator:checked {
    background-color: #3b82f6;
    border-color: #7dcfff;
}
QCheckBox::indicator:hover {
    border-color: #7aa2f7;
}
QProgressBar {
    background-color: #141722;
    border: 1px solid #333b54;
    border-radius: 7px;
    height: 20px;
    text-align: center;
    color: #f8fafc;
    font-size: 12px;
    font-weight: 600;
}
QProgressBar::chunk {
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #3b82f6, stop: 1 #7dcfff
    );
    border-radius: 6px;
}
QPlainTextEdit#LogView {
    font-family: "JetBrains Mono", "Fira Code", "Ubuntu Mono", "DejaVu Sans Mono", monospace;
    font-size: 11.5px;
    background-color: #12141c;
    color: #cbd5e1;
    border: 1px solid #2d3348;
    border-radius: 7px;
}
QScrollBar:vertical {
    background-color: #12141c;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background-color: #333b54;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background-color: #4b5678;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QMessageBox {
    background-color: #161822;
}
QToolTip {
    background-color: #12141c;
    color: #e2e8f0;
    border: 1px solid #3a435e;
    padding: 5px 8px;
}
"""
