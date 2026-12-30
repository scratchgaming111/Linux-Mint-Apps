"""PyQt6 Overlay Mod Menu with Preloaded AI Assistant for Age of History II."""
from __future__ import annotations

import html
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QSettings, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QGuiApplication, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QSystemTrayIcon,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
    QMenu,
)

from . import __version__
from .ai_agent import AVAILABLE_MODELS, STRATEGY_PRESETS, AgentTurnResult, AoH2AIAgent
from .bridge_client import BridgeClient
from .game_files import GameFilesManager
from .hotkey import (
    X11HotkeyListener,
    activate_window,
    ensure_aoh2_not_fullscreen,
    find_aoh2_window_id,
    focus_aoh2_window,
    is_window_active,
)


EXPECTED_BRIDGE_VERSION = "2.0"

DARK_QSS = """
QMainWindow, QWidget {
    background-color: #161822;
    color: #e2e8f0;
    font-family: "Inter", "Segoe UI", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
QFrame#HeaderBar {
    background-color: #12141c;
    border-bottom: 1px solid #2d3348;
}
QFrame#HudStrip {
    background-color: #1e2230;
    border: 1px solid #2d3348;
    border-radius: 8px;
}
QTabWidget::pane {
    border: 1px solid #2d3348;
    border-radius: 6px;
    background-color: #161822;
}
QTabBar::tab {
    background-color: #12141c;
    color: #94a3b8;
    padding: 8px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 3px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1e2230;
    color: #7dcfff;
    border-bottom: 2px solid #7dcfff;
}
QTabBar::tab:hover:!selected {
    color: #f8fafc;
}
QGroupBox {
    background-color: #1e2230;
    border: 1px solid #2d3348;
    border-radius: 8px;
    margin-top: 10px;
    padding-top: 12px;
    font-weight: 600;
    color: #7aa2f7;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QPushButton {
    background-color: #1e2230;
    color: #e2e8f0;
    border: 1px solid #333b54;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #272d42;
    border-color: #7dcfff;
    color: #f8fafc;
}
QPushButton:pressed {
    background-color: #141722;
}
QPushButton:disabled {
    background-color: #141722;
    color: #475569;
    border-color: #24293a;
}
QPushButton#PrimaryBtn {
    background-color: #172a45;
    color: #7dcfff;
    border: 1px solid #7aa2f7;
}
QPushButton#PrimaryBtn:hover {
    background-color: #213a5e;
    color: #f8fafc;
    border-color: #7dcfff;
}
QPushButton#ChipBtn {
    background-color: #141722;
    color: #cbd5e1;
    border: 1px solid #333b54;
    border-radius: 14px;
    padding: 4px 11px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#ChipBtn:hover {
    border-color: #7dcfff;
    color: #7dcfff;
}
QPushButton#DangerBtn {
    background-color: #3a1922;
    color: #fb7185;
    border: 1px solid #881337;
}
QPushButton#DangerBtn:hover {
    background-color: #4c1d2a;
    border-color: #fb7185;
}
QPushButton#AutoAiBtn {
    background-color: #172a45;
    color: #cbd5e1;
    border: 1px solid #334155;
}
QPushButton#AutoAiBtn:hover {
    border-color: #7dcfff;
}
QPushButton#AutoAiBtn:checked {
    background-color: #14332a;
    color: #4ade80;
    border: 1px solid #4ade80;
}
QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget {
    background-color: #141722;
    color: #e2e8f0;
    border: 1px solid #333b54;
    border-radius: 6px;
    padding: 5px 8px;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #7dcfff;
}
QScrollBar:vertical {
    background: #12141c;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #333b54;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #7aa2f7;
}
QCheckBox {
    color: #e2e8f0;
    spacing: 6px;
}
"""


def make_tray_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#161822"))
    p.setPen(QColor("#7dcfff"))
    p.drawRoundedRect(4, 4, 56, 56, 12, 12)
    p.setPen(QColor("#7dcfff"))
    font = p.font()
    font.setBold(True)
    font.setPointSize(19)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "AoH")
    p.end()
    return QIcon(pix)


class AIWorker(QThread):
    progress = pyqtSignal(str)
    finished_result = pyqtSignal(object)

    def __init__(
        self,
        agent: AoH2AIAgent,
        prompt: str = "",
        mode: str = "task",
        is_round_start: bool = True,
        directive: str = "",
    ):
        super().__init__()
        self.agent = agent
        self.prompt = prompt
        self.mode = mode
        self.is_round_start = is_round_start
        self.directive = directive

    def run(self) -> None:
        try:
            if self.mode == "auto_everything":
                res = self.agent.run_auto_everything(
                    is_round_start=self.is_round_start,
                    directive=self.directive,
                    on_progress=self.progress.emit,
                )
            else:
                res = self.agent.run_task(self.prompt, on_progress=self.progress.emit)
        except Exception as exc:
            res = AgentTurnResult(ok=False, summary="", error=str(exc))
        self.finished_result.emit(res)


class StatusWorker(QThread):
    status_ready = pyqtSignal(dict)

    def __init__(self, bridge: BridgeClient, need_ideologies: bool = False):
        super().__init__()
        self.bridge = bridge
        self.need_ideologies = need_ideologies

    def run(self) -> None:
        st = self.bridge.get_status()
        if not st.get("connected"):
            st["windowDetected"] = find_aoh2_window_id() is not None
        elif st.get("inCampaign") and self.need_ideologies:
            res = self.bridge.inspect("ideologies")
            if res.get("ok") and res.get("ideologies"):
                st["_ideologies"] = res["ideologies"]
        self.status_ready.emit(st)


class ModMenuWindow(QMainWindow):
    def __init__(self, start_hidden: bool = False):
        super().__init__()
        self.bridge = BridgeClient()
        self.files = GameFilesManager()
        self.agent = AoH2AIAgent(self.bridge, self.files)
        self.settings = QSettings("aoh2-ai-mod-menu", "ModMenu")
        self.last_status: Dict[str, Any] = {"connected": False, "inCampaign": False}
        self._ai_worker: Optional[AIWorker] = None
        self._status_worker: Optional[StatusWorker] = None
        self._current_file_path: Optional[str] = None
        self._ideologies_loaded = False
        self._ai_auto_enabled = False
        self._auto_reject_peace = True
        self._bridge_was_connected = False
        self._was_in_campaign = False
        self._last_ai_auto_turn: Optional[int] = None
        self._all_editable_files: List[str] = []

        self.setWindowTitle(f"AoH2 AI Mod Menu v{__version__}")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.resize(1080, 770)
        self.setStyleSheet(DARK_QSS)
        self.setWindowIcon(make_tray_icon())

        self._build_ui()
        self._setup_tray()
        self._setup_hotkeys()
        self._restore_preferences()

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self.refresh_status)
        self._poll_timer.start(2000)
        self.refresh_status()

        if not start_hidden:
            self.show_centered()

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(10, 8, 10, 10)
        main_layout.setSpacing(8)

        # Top header bar
        header = QFrame()
        header.setObjectName("HeaderBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(10, 8, 10, 8)

        title = QLabel(f"Age of History II — AI Mod Menu <span style='color:#7dcfff;font-size:12px;'>v{__version__}</span>")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")
        hl.addWidget(title)

        self.conn_badge = QLabel("CHECKING...")
        self.conn_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #172a45; color: #7dcfff; font-weight: 700; font-size: 11px;")
        hl.addWidget(self.conn_badge)

        hl.addStretch()

        self.auto_ai_btn = QPushButton("Let AI Do Everything: OFF")
        self.auto_ai_btn.setObjectName("AutoAiBtn")
        self.auto_ai_btn.setCheckable(True)
        self.auto_ai_btn.setToolTip(
            "One click: Once the round starts, AI automatically manages everything within the Mod Menu."
        )
        self.auto_ai_btn.toggled.connect(self._on_auto_ai_toggled)
        hl.addWidget(self.auto_ai_btn)

        self.global_ins_cb = QCheckBox("Ins / Ctrl+Shift+M Anywhere")
        self.global_ins_cb.setToolTip(
            "When unchecked, Ins (Fn+Del), Ctrl+Shift+M, and your custom key only trigger while Age of History II or this menu is focused."
        )
        self.global_ins_cb.toggled.connect(self._on_ins_mode_changed)
        hl.addWidget(self.global_ins_cb)

        self.bind_key_btn = QPushButton("Bind Extra Key")
        self.bind_key_btn.setToolTip(
            "Click and press any key (for example Fn+Ins if your laptop sends a different keycode) to bind it as an extra toggle key."
        )
        self.bind_key_btn.clicked.connect(self._start_bind_custom_key)
        hl.addWidget(self.bind_key_btn)

        launch_btn = QPushButton("Launch AoH2")
        launch_btn.clicked.connect(self.launch_game)
        hl.addWidget(launch_btn)

        hide_btn = QPushButton("Back to Game (Ins / Esc)")
        hide_btn.setObjectName("PrimaryBtn")
        hide_btn.clicked.connect(self.hide_to_game)
        hl.addWidget(hide_btn)

        main_layout.addWidget(header)

        # Live HUD strip
        hud = QFrame()
        hud.setObjectName("HudStrip")
        hud_v = QVBoxLayout(hud)
        hud_v.setContentsMargins(12, 6, 12, 6)
        hud_v.setSpacing(3)
        hud_l = QHBoxLayout()
        self.hud_labels: Dict[str, QLabel] = {}
        for key, caption in [
            ("civ", "Civ: —"),
            ("turn", "Turn: —"),
            ("money", "Gold: —"),
            ("move", "Move: —"),
            ("diplo", "Diplo: —"),
            ("tech", "Tech: —"),
            ("prov", "Selected: —"),
        ]:
            lbl = QLabel(caption)
            lbl.setStyleSheet("font-weight: 600; color: #e2e8f0;")
            hud_l.addWidget(lbl)
            self.hud_labels[key] = lbl
        hud_v.addLayout(hud_l)

        hud_l2 = QHBoxLayout()
        for key, caption in [
            ("pop", "Pop: —"),
            ("econ", "Econ: —"),
            ("army", "Army: —"),
            ("provs", "Provinces: —"),
            ("wars", "Wars: —"),
            ("rts", "RTS: —"),
        ]:
            lbl = QLabel(caption)
            lbl.setStyleSheet("font-size: 12px; color: #94a3b8;")
            hud_l2.addWidget(lbl)
            self.hud_labels[key] = lbl
        hud_l2.addStretch()
        hud_v.addLayout(hud_l2)
        main_layout.addWidget(hud)

        # Tabs
        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs, 1)

        self.tabs.addTab(self._build_ai_tab(), "AI Assistant (Ins)")
        self.tabs.addTab(self._build_cheats_tab(), "Quick Cheats")
        self.tabs.addTab(self._build_editor_tab(), "Province & Civ Editor")
        self.tabs.addTab(self._build_files_tab(), "Game Files & Backups")

    def _build_ai_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)

        # Model + undo bar
        top = QHBoxLayout()
        top.addWidget(QLabel("Preloaded AI Model:"))
        self.model_combo = QComboBox()
        for mid, label in AVAILABLE_MODELS:
            self.model_combo.addItem(label, mid)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        top.addWidget(self.model_combo)
        top.addStretch()

        self.undo_btn = QPushButton("Undo Last Change")
        self.undo_btn.setEnabled(False)
        self.undo_btn.clicked.connect(self.undo_last_action)
        top.addWidget(self.undo_btn)

        clear_btn = QPushButton("Clear Chat")
        clear_btn.clicked.connect(self._clear_chat)
        top.addWidget(clear_btn)
        lay.addLayout(top)

        # One-click AI full round automation bar
        auto_bar = QFrame()
        auto_bar.setObjectName("HudStrip")
        ab_l = QHBoxLayout(auto_bar)
        ab_l.setContentsMargins(10, 6, 10, 6)
        ab_l.setSpacing(8)

        self.auto_ai_tab_btn = QPushButton("One-Click: Let AI Do Everything on Round Start")
        self.auto_ai_tab_btn.setObjectName("AutoAiBtn")
        self.auto_ai_tab_btn.setCheckable(True)
        self.auto_ai_tab_btn.toggled.connect(self._sync_auto_ai_from_tab)
        ab_l.addWidget(self.auto_ai_tab_btn)

        self.auto_every_turn_cb = QCheckBox("Re-run Every Turn")
        self.auto_every_turn_cb.setChecked(True)
        self.auto_every_turn_cb.setToolTip("Automatically let AI update mod-menu actions again whenever a new turn starts.")
        self.auto_every_turn_cb.toggled.connect(self._on_auto_options_changed)
        ab_l.addWidget(self.auto_every_turn_cb)

        self.auto_spectator_cb = QCheckBox("In-Game AI Plays Civ (Spectator)")
        self.auto_spectator_cb.setToolTip("Also enable Age of History II Spectator Mode so the game AI plays and advances turns automatically.")
        self.auto_spectator_cb.toggled.connect(self._on_spectator_option_changed)
        ab_l.addWidget(self.auto_spectator_cb)

        self.preset_combo = QComboBox()
        for text_val, label in STRATEGY_PRESETS:
            self.preset_combo.addItem(label, text_val)
        self.preset_combo.currentIndexChanged.connect(self._on_strategy_preset_changed)
        ab_l.addWidget(self.preset_combo)

        self.auto_directive_in = QLineEdit()
        self.auto_directive_in.setPlaceholderText("Optional AI strategy (e.g. 'Peaceful economy' or 'Conquer neighbors')...")
        self.auto_directive_in.editingFinished.connect(self._on_auto_options_changed)
        ab_l.addWidget(self.auto_directive_in, 1)

        lay.addWidget(auto_bar)

        # Quick suggestion chips
        chips_box = QHBoxLayout()
        chips_box.setSpacing(6)
        prompts = [
            ("+50k Gold & +50 Move", "Give me 50000 gold and 50 movement points."),
            ("Max Selected Province", "Max out happiness (100%), 0% rev risk, development 2.0, +50000 economy, add a core, and build level 3 farm, workshop, library, armoury, fort in my currently selected province."),
            ("100% Happy & Core Empire", "Make all of my provinces 100% happy with 0% revolutionary risk and add cores on all of them."),
            ("Golden Ages & +0.50 Tech", "Give my civilization 25 turns of Science, Military, and Prosperity Golden Ages plus +0.50 technology level."),
            ("Peace All Wars", "Make white peace in all wars my civilization is currently fighting."),
            ("Inspect Governments.json", "Read game/Governments.json and summarize the main differences between Democracy, Monarchy, Communism, and Fascism."),
        ]
        for label, prompt_text in prompts:
            btn = QPushButton(label)
            btn.setObjectName("ChipBtn")
            btn.clicked.connect(lambda _=False, p=prompt_text: self._run_chip(p))
            chips_box.addWidget(btn)
        chips_box.addStretch()
        lay.addLayout(chips_box)

        # Chat log
        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setHtml(
            f"<p style='color:#94a3b8;'><b>Preloaded AI v{__version__} Ready!</b> Press <b>Ins (Fn+Del)</b> anytime in game and tell me what to inspect or change "
            "(gold, movement, diplomacy, tech, armies, province stats, RTS pause/speed, wars/peace, alliances, or game JSON files).</p>"
        )
        lay.addWidget(self.chat_view, 1)

        # Input row
        inp_row = QHBoxLayout()
        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("Ask AI to do a task (e.g. 'Give me 100k gold and 10,000 soldiers in my capital' or 'Make France my vassal')...")
        self.prompt_input.returnPressed.connect(self.send_ai_prompt)
        inp_row.addWidget(self.prompt_input, 1)

        self.send_btn = QPushButton("Ask AI & Apply")
        self.send_btn.setObjectName("PrimaryBtn")
        self.send_btn.clicked.connect(self.send_ai_prompt)
        inp_row.addWidget(self.send_btn)
        lay.addLayout(inp_row)

        self.ai_status_lbl = QLabel("")
        self.ai_status_lbl.setStyleSheet("color: #7dcfff; font-size: 12px;")
        lay.addWidget(self.ai_status_lbl)
        return w

    def _build_cheats_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        grid = QGridLayout()

        # Resources box
        res_box = QGroupBox("Player Treasury, Points & Tech")
        rl = QGridLayout(res_box)
        rl.addWidget(QPushButton("+10,000 Gold"), 0, 0)
        rl.itemAtPosition(0, 0).widget().clicked.connect(lambda: self._quick_action([{"type": "add_money", "amount": 10000}], "+10,000 Gold"))
        rl.addWidget(QPushButton("+100,000 Gold"), 0, 1)
        rl.itemAtPosition(0, 1).widget().clicked.connect(lambda: self._quick_action([{"type": "add_money", "amount": 100000}], "+100,000 Gold"))
        rl.addWidget(QPushButton("+1,000,000 Gold"), 0, 2)
        rl.itemAtPosition(0, 2).widget().clicked.connect(lambda: self._quick_action([{"type": "add_money", "amount": 1000000}], "+1,000,000 Gold"))

        rl.addWidget(QPushButton("+25 Move Pts"), 1, 0)
        rl.itemAtPosition(1, 0).widget().clicked.connect(lambda: self._quick_action([{"type": "add_move_points", "amount": 25}], "+25 Move Points"))
        rl.addWidget(QPushButton("Set 999 Move Pts"), 1, 1)
        rl.itemAtPosition(1, 1).widget().clicked.connect(lambda: self._quick_action([{"type": "set_move_points", "amount": 999}], "999 Move Points"))
        rl.addWidget(QPushButton("+25 Diplo Pts"), 1, 2)
        rl.itemAtPosition(1, 2).widget().clicked.connect(lambda: self._quick_action([{"type": "add_diplomacy_points", "amount": 25}], "+25 Diplo Points"))

        rl.addWidget(QPushButton("+0.10 Tech"), 2, 0)
        rl.itemAtPosition(2, 0).widget().clicked.connect(lambda: self._quick_action([{"type": "add_technology", "amount": 0.10}], "+0.10 Technology"))
        rl.addWidget(QPushButton("+0.50 Tech"), 2, 1)
        rl.itemAtPosition(2, 1).widget().clicked.connect(lambda: self._quick_action([{"type": "add_technology", "amount": 0.50}], "+0.50 Technology"))
        rl.addWidget(QPushButton("0% War Weariness"), 2, 2)
        rl.itemAtPosition(2, 2).widget().clicked.connect(lambda: self._quick_action([{"type": "set_civ_stats", "warWeariness": 0.0}], "War Weariness cleared"))

        grid.addWidget(res_box, 0, 0)

        # Empire box
        emp_box = QGroupBox("Empire-Wide Actions (All Your Provinces)")
        el = QGridLayout(emp_box)
        b1 = QPushButton("100% Happiness & 0% Revolt")
        b1.clicked.connect(lambda: self._quick_action([{"type": "bulk_civ_provinces", "happiness": 1.0, "revolutionaryRisk": 0.0}], "Empire 100% happy"))
        el.addWidget(b1, 0, 0)

        b2 = QPushButton("+10,000 Economy (All Own)")
        b2.clicked.connect(lambda: self._quick_action([{"type": "bulk_civ_provinces", "economyAdd": 10000}], "+10k Economy all provinces"))
        el.addWidget(b2, 0, 1)

        b3 = QPushButton("Max Dev >= 1.5 (All Own)")
        b3.clicked.connect(lambda: self._quick_action([{"type": "bulk_civ_provinces", "developmentMin": 1.5}], "Min Dev 1.5 applied"))
        el.addWidget(b3, 1, 0)

        b4 = QPushButton("+2,500 Army (All Own)")
        b4.clicked.connect(lambda: self._quick_action([{"type": "bulk_civ_provinces", "armyAdd": 2500}], "+2,500 Army all provinces"))
        el.addWidget(b4, 1, 1)

        b5 = QPushButton("Build Lv3 Infra (All Own)")
        b5.clicked.connect(
            lambda: self._quick_action(
                [{"type": "bulk_civ_provinces", "farm": 3, "workshop": 3, "library": 3, "armoury": 3, "fort": 2, "supply": 2}],
                "Built Lv3 infra across empire",
            )
        )
        el.addWidget(b5, 2, 0, 1, 2)
        grid.addWidget(emp_box, 0, 1)

        # Rules & Speed box
        rules_box = QGroupBox("Campaign Rules, Speed & Ideology")
        rul_v = QVBoxLayout(rules_box)

        rul = QHBoxLayout()
        s_on = QPushButton("Sandbox Mode ON")
        s_on.clicked.connect(lambda: self._quick_action([{"type": "set_game_rules", "sandboxMode": True}], "Sandbox Mode ON"))
        s_off = QPushButton("Sandbox Mode OFF")
        s_off.clicked.connect(lambda: self._quick_action([{"type": "set_game_rules", "sandboxMode": False}], "Sandbox Mode OFF"))
        f_off = QPushButton("Fog of War: OFF")
        f_off.clicked.connect(lambda: self._quick_action([{"type": "set_game_rules", "fogOfWar": 0}], "Fog of War OFF"))
        f_cls = QPushButton("Fog of War: Classic")
        f_cls.clicked.connect(lambda: self._quick_action([{"type": "set_game_rules", "fogOfWar": 1}], "Fog of War Classic"))
        f_dis = QPushButton("Fog of War: Discovery")
        f_dis.clicked.connect(lambda: self._quick_action([{"type": "set_game_rules", "fogOfWar": 2}], "Fog of War Discovery"))
        for btn in (s_on, s_off, f_off, f_cls, f_dis):
            rul.addWidget(btn)
        self.auto_reject_peace_btn = QPushButton("Auto-Reject Peace: ON")
        self.auto_reject_peace_btn.setObjectName("AutoAiBtn")
        self.auto_reject_peace_btn.setCheckable(True)
        self.auto_reject_peace_btn.setChecked(True)
        self.auto_reject_peace_btn.setToolTip(
            "Automatically decline any incoming peace treaty offers from AI nations so you never have to click Decline or Accept."
        )
        self.auto_reject_peace_btn.toggled.connect(self._on_auto_reject_peace_toggled)
        rul.addWidget(self.auto_reject_peace_btn)
        rul_v.addLayout(rul)

        extra_r = QHBoxLayout()
        extra_r.addWidget(QLabel("Ideology:"))
        self.ideology_combo = QComboBox()
        for idx, name in enumerate(["Democracy", "Monarchy", "Communism", "Fascism", "Republic", "City State", "Horde", "Tribal"]):
            self.ideology_combo.addItem(name, idx)
        extra_r.addWidget(self.ideology_combo)
        btn_ideo = QPushButton("Switch Ideology")
        btn_ideo.clicked.connect(self._apply_ideology_cheat)
        extra_r.addWidget(btn_ideo)

        extra_r.addSpacing(12)
        extra_r.addWidget(QLabel("Game Speed:"))
        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(0.1, 5.0)
        self.speed_spin.setSingleStep(0.25)
        self.speed_spin.setValue(1.0)
        extra_r.addWidget(self.speed_spin)

        extra_r.addWidget(QLabel("AI Aggression:"))
        self.aggr_spin = QDoubleSpinBox()
        self.aggr_spin.setRange(0.0, 4.0)
        self.aggr_spin.setSingleStep(0.25)
        self.aggr_spin.setValue(1.0)
        extra_r.addWidget(self.aggr_spin)

        btn_spd = QPushButton("Apply Speed & AI")
        btn_spd.clicked.connect(
            lambda: self._quick_action(
                [{"type": "set_game_rules", "gameSpeed": self.speed_spin.value(), "aiAggressiveness": self.aggr_spin.value()}],
                f"Speed {self.speed_spin.value()}x / AI {self.aggr_spin.value()}x",
            )
        )
        extra_r.addWidget(btn_spd)
        extra_r.addStretch()
        rul_v.addLayout(extra_r)
        grid.addWidget(rules_box, 1, 0, 1, 2)

        # Custom amount + Empire boosters box
        custom_box = QGroupBox("Custom Resource Value & Empire Boosters")
        cl = QHBoxLayout(custom_box)
        self.custom_res_type = QComboBox()
        self.custom_res_type.addItem("Gold", "money")
        self.custom_res_type.addItem("Move Points", "move_points")
        self.custom_res_type.addItem("Diplomacy Points", "diplomacy_points")
        self.custom_res_type.addItem("Technology (x0.01)", "technology")
        cl.addWidget(self.custom_res_type)

        self.custom_res_val = QSpinBox()
        self.custom_res_val.setRange(0, 100000000)
        self.custom_res_val.setValue(50000)
        cl.addWidget(self.custom_res_val)

        btn_c_add = QPushButton("Add")
        btn_c_add.clicked.connect(lambda: self._apply_custom_resource(add=True))
        cl.addWidget(btn_c_add)

        btn_c_set = QPushButton("Set Exact")
        btn_c_set.clicked.connect(lambda: self._apply_custom_resource(add=False))
        cl.addWidget(btn_c_set)

        cl.addSpacing(12)
        btn_ga = QPushButton("All Golden Ages (25t)")
        btn_ga.clicked.connect(
            lambda: self._quick_action(
                [{"type": "set_civ_stats", "goldenAgeScience": 25, "goldenAgeMilitary": 25, "goldenAgeProsperity": 25}],
                "25-turn Golden Ages activated",
            )
        )
        cl.addWidget(btn_ga)

        btn_loans = QPushButton("Clear Loans")
        btn_loans.clicked.connect(lambda: self._quick_action([{"type": "set_civ_stats", "clearLoans": True}], "Cleared all loans"))
        cl.addWidget(btn_loans)

        btn_cores = QPushButton("Core All Own")
        btn_cores.clicked.connect(lambda: self._quick_action([{"type": "bulk_civ_provinces", "addCore": True}], "Added cores to all own provinces"))
        cl.addWidget(btn_cores)

        btn_peace = QPushButton("Peace All Wars")
        btn_peace.clicked.connect(lambda: self._quick_action([{"type": "diplomacy", "op": "white_peace_all"}], "White peace in all wars"))
        cl.addWidget(btn_peace)
        grid.addWidget(custom_box, 2, 0, 1, 2)

        # Real-time (RTS) Clock Controls
        rts_box = QGroupBox("Real-Time (RTS) Controls")
        rts_l = QHBoxLayout(rts_box)
        btn_rts_toggle = QPushButton("Pause / Resume RTS")
        btn_rts_toggle.clicked.connect(lambda: self._quick_action([{"type": "set_rts_state", "togglePause": True}], "Toggled RTS Pause"))
        rts_l.addWidget(btn_rts_toggle)
        for spd in (1, 2, 3, 4, 5):
            sb = QPushButton(f"Speed {spd}")
            sb.clicked.connect(lambda _=False, s=spd: self._quick_action([{"type": "set_rts_state", "speed": s, "paused": False}], f"RTS Speed {s}"))
            rts_l.addWidget(sb)
        rts_l.addStretch()
        grid.addWidget(rts_box, 3, 0, 1, 2)

        lay.addLayout(grid)
        lay.addStretch()
        return w

    def _build_editor_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)

        # Left: Province editor
        prov_box = QGroupBox("Province Editor")
        pl = QVBoxLayout(prov_box)
        search_row = QHBoxLayout()
        self.prov_search_in = QLineEdit()
        self.prov_search_in.setPlaceholderText("Province name or ID...")
        search_row.addWidget(self.prov_search_in)
        btn_find_p = QPushButton("Load")
        btn_find_p.clicked.connect(self._load_province_by_query)
        search_row.addWidget(btn_find_p)
        btn_sel_p = QPushButton("Use Selected")
        btn_sel_p.clicked.connect(self._load_selected_province)
        search_row.addWidget(btn_sel_p)
        pl.addLayout(search_row)

        self.prov_title_lbl = QLabel("No province loaded")
        self.prov_title_lbl.setStyleSheet("color: #7dcfff; font-weight: 700;")
        pl.addWidget(self.prov_title_lbl)

        form = QFormLayout()
        self.ed_prov_id = QSpinBox(); self.ed_prov_id.setRange(0, 99999); self.ed_prov_id.setReadOnly(True)
        self.ed_prov_pop = QSpinBox(); self.ed_prov_pop.setRange(100, 500000000)
        self.ed_prov_econ = QSpinBox(); self.ed_prov_econ.setRange(0, 500000000)
        self.ed_prov_army = QSpinBox(); self.ed_prov_army.setRange(0, 50000000)
        self.ed_prov_dev = QDoubleSpinBox(); self.ed_prov_dev.setRange(0.0, 20.0); self.ed_prov_dev.setSingleStep(0.1)
        self.ed_prov_happy = QDoubleSpinBox(); self.ed_prov_happy.setRange(0.0, 1.0); self.ed_prov_happy.setSingleStep(0.05)
        self.ed_prov_owner = QLineEdit(); self.ed_prov_owner.setPlaceholderText("Civ ID or name (optional)")

        form.addRow("Province ID:", self.ed_prov_id)
        form.addRow("Population:", self.ed_prov_pop)
        form.addRow("Economy:", self.ed_prov_econ)
        form.addRow("Army:", self.ed_prov_army)
        form.addRow("Development:", self.ed_prov_dev)
        form.addRow("Happiness (0-1):", self.ed_prov_happy)
        form.addRow("Owner Civ:", self.ed_prov_owner)
        pl.addLayout(form)

        bld_grid = QGridLayout()
        self.ed_bld: Dict[str, QSpinBox] = {}
        bld_defs = [
            ("farm", "Farm"),
            ("workshop", "Workshop"),
            ("library", "Library"),
            ("armoury", "Armoury"),
            ("fort", "Fort"),
            ("port", "Port"),
            ("watchTower", "Tower"),
            ("supply", "Supply"),
        ]
        for idx, (key, cap) in enumerate(bld_defs):
            sp = QSpinBox()
            sp.setRange(0, 10)
            self.ed_bld[key] = sp
            bld_grid.addWidget(QLabel(f"{cap}:"), idx // 4, (idx % 4) * 2)
            bld_grid.addWidget(sp, idx // 4, (idx % 4) * 2 + 1)
        pl.addLayout(bld_grid)

        p_btn_row = QHBoxLayout()
        self.ed_prov_core_cb = QCheckBox("Add Owner Core")
        p_btn_row.addWidget(self.ed_prov_core_cb)
        max_bld_btn = QPushButton("Max Buildings")
        max_bld_btn.clicked.connect(self._max_province_editor_buildings)
        p_btn_row.addWidget(max_bld_btn)
        focus_p_btn = QPushButton("Select on Map")
        focus_p_btn.clicked.connect(lambda: self._quick_action([{"type": "select_province", "provinceId": self.ed_prov_id.value()}], f"Focused province #{self.ed_prov_id.value()}"))
        p_btn_row.addWidget(focus_p_btn)
        apply_p_btn = QPushButton("Apply Province Changes")
        apply_p_btn.setObjectName("PrimaryBtn")
        apply_p_btn.clicked.connect(self._apply_province_editor)
        p_btn_row.addWidget(apply_p_btn)
        pl.addLayout(p_btn_row)
        pl.addStretch()

        # Right: Diplomacy & Civ actions
        dip_box = QGroupBox("Civilization & Diplomacy")
        dl = QVBoxLayout(dip_box)
        dform = QFormLayout()
        self.ed_civ_picker = QComboBox()
        self.ed_civ_picker.addItem("Select top active civ to fill Civ B...", "")
        self.ed_civ_picker.currentIndexChanged.connect(self._on_civ_picker_changed)
        self.ed_civ_a = QLineEdit("player")
        self.ed_civ_b = QLineEdit()
        self.ed_civ_b.setPlaceholderText("Target Civ name or ID (e.g. France)")
        self.ed_rel_val = QSpinBox(); self.ed_rel_val.setRange(-100, 100); self.ed_rel_val.setValue(100)
        dform.addRow("Quick Pick:", self.ed_civ_picker)
        dform.addRow("Civ A:", self.ed_civ_a)
        dform.addRow("Civ B:", self.ed_civ_b)
        dform.addRow("Relation / Turns:", self.ed_rel_val)
        dl.addLayout(dform)

        dgrid = QGridLayout()
        ops = [
            ("Declare War", "declare_war"),
            ("White Peace", "white_peace"),
            ("Peace All (Civ A)", "white_peace_all"),
            ("Set Relations", "set_relation"),
            ("Set Truce (Turns)", "set_truce"),
            ("Non-Aggression", "set_non_aggression"),
            ("Defensive Pact", "set_defensive_pact"),
            ("Make Vassal (B->A)", "set_vassal"),
            ("Free Vassal (B)", "free_vassal"),
            ("Annex Civ B -> A", "annex_civ"),
        ]
        for idx, (lbl, op) in enumerate(ops):
            b = QPushButton(lbl)
            if op == "annex_civ":
                b.setObjectName("DangerBtn")
            b.clicked.connect(lambda _=False, o=op: self._run_diplomacy_op(o))
            dgrid.addWidget(b, idx // 2, idx % 2)
        dl.addLayout(dgrid)

        peace_row = QHBoxLayout()
        self.auto_reject_peace_cb = QCheckBox("Auto-Reject Incoming Peace Offers")
        self.auto_reject_peace_cb.setChecked(True)
        self.auto_reject_peace_cb.setToolTip(
            "Automatically decline all incoming peace treaty offers and close any peace response prompt."
        )
        self.auto_reject_peace_cb.toggled.connect(self._sync_auto_reject_peace_from_cb)
        peace_row.addWidget(self.auto_reject_peace_cb)
        peace_row.addStretch()
        self.peace_rejected_lbl = QLabel("Auto-declined: 0")
        self.peace_rejected_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        peace_row.addWidget(self.peace_rejected_lbl)
        dl.addLayout(peace_row)

        self.wars_summary_lbl = QLabel("Active Wars: —")
        self.wars_summary_lbl.setWordWrap(True)
        self.wars_summary_lbl.setStyleSheet("color: #94a3b8; font-size: 12px; margin-top: 6px;")
        dl.addWidget(self.wars_summary_lbl)
        dl.addStretch()

        lay.addWidget(prov_box, 1)
        lay.addWidget(dip_box, 1)
        return w

    def _build_files_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        top_bar = QHBoxLayout()
        win_btn = QPushButton("Switch AoH2 to Windowed Mode (Best for Ins Overlay)")
        win_btn.clicked.connect(self._enable_windowed_mode)
        top_bar.addWidget(win_btn)

        fs_btn = QPushButton("Restore Fullscreen (config.ini)")
        fs_btn.clicked.connect(self._enable_fullscreen_mode)
        top_bar.addWidget(fs_btn)

        ref_btn = QPushButton("Refresh Lists")
        ref_btn.clicked.connect(self._refresh_files_and_backups)
        top_bar.addWidget(ref_btn)

        patch_btn = QPushButton("Verify / Re-Patch Live Bridge")
        patch_btn.clicked.connect(self._repatch_bridge)
        top_bar.addWidget(patch_btn)
        top_bar.addStretch()
        lay.addLayout(top_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_panel = QWidget()
        ll = QVBoxLayout(left_panel)
        ll.addWidget(QLabel("Editable Game Files (AoCII/):"))
        self.file_filter_in = QLineEdit()
        self.file_filter_in.setPlaceholderText("Filter files (e.g. Governments, scenarios, config)...")
        self.file_filter_in.textChanged.connect(self._filter_files_list)
        ll.addWidget(self.file_filter_in)
        self.files_list = QListWidget()
        self.files_list.itemClicked.connect(self._on_file_selected)
        ll.addWidget(self.files_list, 2)

        ll.addWidget(QLabel("Automatic Backups:"))
        self.backups_list = QListWidget()
        ll.addWidget(self.backups_list, 1)
        restore_btn = QPushButton("Restore Selected Backup")
        restore_btn.clicked.connect(self._restore_selected_backup)
        ll.addWidget(restore_btn)

        right_panel = QWidget()
        rl = QVBoxLayout(right_panel)
        self.file_header_lbl = QLabel("Select a file to inspect or edit:")
        rl.addWidget(self.file_header_lbl)
        self.file_editor = QPlainTextEdit()
        rl.addWidget(self.file_editor, 1)
        save_file_btn = QPushButton("Save File Changes (Auto-Backup First)")
        save_file_btn.setObjectName("PrimaryBtn")
        save_file_btn.clicked.connect(self._save_current_file)
        rl.addWidget(save_file_btn)

        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setSizes([310, 580])
        lay.addWidget(splitter, 1)

        self._refresh_files_and_backups()
        return w

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(make_tray_icon(), self)
        menu = QMenu()
        act_show = QAction("Open Mod Menu (Ins / Ctrl+Shift+M)", self)
        act_show.triggered.connect(self.toggle_overlay)
        act_quit = QAction("Quit Mod Menu", self)
        act_quit.triggered.connect(QApplication.quit)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.toggle_overlay() if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.setToolTip("AoH2 AI Mod Menu — Press Ins (Fn+Del) or Ctrl+Shift+M in game")
        self.tray.show()

    def _setup_hotkeys(self) -> None:
        esc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc.activated.connect(self.hide_to_game)

        self.hotkey = X11HotkeyListener(self)
        self.hotkey.triggered.connect(self.toggle_overlay)
        self.hotkey.key_captured.connect(self._on_custom_key_captured)
        self.hotkey.start()

    def _restore_preferences(self) -> None:
        ins_any = self.settings.value("ins_anywhere", True, type=bool)
        self.global_ins_cb.setChecked(ins_any)
        self.hotkey.only_when_game_or_menu = not ins_any

        custom_kc = self.settings.value("custom_hotkey_code", 0, type=int)
        custom_name = self.settings.value("custom_hotkey_name", "", type=str)
        if custom_kc:
            self.hotkey.custom_keycode = custom_kc
            self.bind_key_btn.setText(f"Extra Key: {custom_name or custom_kc}")

        saved_model = self.settings.value("ai_model", "", type=str)
        if saved_model:
            idx = self.model_combo.findData(saved_model)
            if idx >= 0:
                self.model_combo.setCurrentIndex(idx)

        every_turn = self.settings.value("ai_auto_every_turn", True, type=bool)
        self.auto_every_turn_cb.blockSignals(True)
        self.auto_every_turn_cb.setChecked(every_turn)
        self.auto_every_turn_cb.blockSignals(False)

        spec = self.settings.value("ai_auto_spectator", False, type=bool)
        self.auto_spectator_cb.blockSignals(True)
        self.auto_spectator_cb.setChecked(spec)
        self.auto_spectator_cb.blockSignals(False)

        directive = self.settings.value("ai_auto_directive", "", type=str)
        if directive:
            self.auto_directive_in.setText(directive)

        auto_reject = self.settings.value("auto_reject_peace", True, type=bool)
        self._auto_reject_peace = bool(auto_reject)
        self._update_auto_reject_peace_ui()

        auto_on = self.settings.value("ai_auto_enabled", False, type=bool)
        if auto_on:
            self.auto_ai_btn.blockSignals(True)
            self.auto_ai_btn.setChecked(True)
            self.auto_ai_btn.blockSignals(False)
            self.auto_ai_tab_btn.blockSignals(True)
            self.auto_ai_tab_btn.setChecked(True)
            self.auto_ai_tab_btn.blockSignals(False)
            self._ai_auto_enabled = True
        self._update_auto_ai_button_ui()

    def _on_ins_mode_changed(self, checked: bool) -> None:
        self.hotkey.only_when_game_or_menu = not checked
        self.settings.setValue("ins_anywhere", checked)

    def _start_bind_custom_key(self) -> None:
        if self.hotkey.capturing_next_key:
            self.hotkey.capturing_next_key = False
            custom_kc = self.hotkey.custom_keycode
            custom_name = self.settings.value("custom_hotkey_name", "", type=str)
            self.bind_key_btn.setText(f"Extra Key: {custom_name or custom_kc}" if custom_kc else "Bind Extra Key")
            return
        self.hotkey.capturing_next_key = True
        self.bind_key_btn.setText("Press Key... (Esc=Clear)")

    def _on_custom_key_captured(self, keycode: int, name: str) -> None:
        if name == "Escape":
            self.hotkey.custom_keycode = 0
            self.settings.setValue("custom_hotkey_code", 0)
            self.settings.setValue("custom_hotkey_name", "")
            self.bind_key_btn.setText("Bind Extra Key")
            self._append_chat("Hotkey", "Cleared extra custom toggle key (Ins / Ctrl+Shift+M remain active).", "#9fb0c9")
            return
        self.hotkey.custom_keycode = keycode
        self.settings.setValue("custom_hotkey_code", keycode)
        self.settings.setValue("custom_hotkey_name", name)
        self.bind_key_btn.setText(f"Extra Key: {name}")
        self._append_chat(
            "Hotkey",
            f"Bound extra toggle key: {name} (keycode {keycode}). Ins and Ctrl+Shift+M also remain active.",
            "#7be09b",
        )

    def _on_auto_options_changed(self) -> None:
        self.settings.setValue("ai_auto_every_turn", self.auto_every_turn_cb.isChecked())
        self.settings.setValue("ai_auto_directive", self.auto_directive_in.text().strip())

    def _on_strategy_preset_changed(self) -> None:
        preset_text = self.preset_combo.currentData()
        if preset_text:
            self.auto_directive_in.setText(str(preset_text))
            self._on_auto_options_changed()

    def _update_undo_button(self) -> None:
        n = len(self.agent.undo_stack)
        self.undo_btn.setEnabled(n > 0)
        self.undo_btn.setText(f"Undo Last Change ({n})" if n > 0 else "Undo Last Change")

    def _on_spectator_option_changed(self, checked: bool) -> None:
        self.settings.setValue("ai_auto_spectator", checked)
        if self._ai_auto_enabled and self.last_status.get("connected") and self.last_status.get("inCampaign"):
            self.bridge.run_actions(
                [{"type": "set_game_rules", "spectatorMode": checked}],
                toast=f"[AI Mod] Spectator {'ON' if checked else 'OFF'}",
            )

    def _sync_auto_ai_from_tab(self, checked: bool) -> None:
        if self.auto_ai_btn.isChecked() != checked:
            self.auto_ai_btn.setChecked(checked)

    def _update_auto_reject_peace_ui(self) -> None:
        self.auto_reject_peace_btn.blockSignals(True)
        self.auto_reject_peace_btn.setChecked(self._auto_reject_peace)
        self.auto_reject_peace_btn.setText(
            f"Auto-Reject Peace: {'ON' if self._auto_reject_peace else 'OFF'}"
        )
        self.auto_reject_peace_btn.blockSignals(False)

        self.auto_reject_peace_cb.blockSignals(True)
        self.auto_reject_peace_cb.setChecked(self._auto_reject_peace)
        self.auto_reject_peace_cb.blockSignals(False)

    def _sync_auto_reject_peace_from_cb(self, checked: bool) -> None:
        if checked != self._auto_reject_peace:
            self._on_auto_reject_peace_toggled(checked)

    def _on_auto_reject_peace_toggled(self, checked: bool) -> None:
        self._auto_reject_peace = bool(checked)
        self.settings.setValue("auto_reject_peace", self._auto_reject_peace)
        self._update_auto_reject_peace_ui()
        if self.last_status.get("connected"):
            res = self.bridge.run_actions(
                [{"type": "set_auto_reject_peace", "enabled": self._auto_reject_peace}],
                toast=f"[Mod] Auto-Reject Peace {'ON' if self._auto_reject_peace else 'OFF'}",
            )
            if not res.get("ok"):
                QMessageBox.warning(self, "Mod Menu", str(res.get("error", "Failed to update Auto-Reject Peace")))
            self.refresh_status()

    def _update_auto_ai_button_ui(self) -> None:
        running = bool(self._ai_worker and self._ai_worker.isRunning() and self._ai_worker.mode == "auto_everything")
        in_camp = bool(self.last_status.get("connected") and self.last_status.get("inCampaign"))
        if not self._ai_auto_enabled:
            self.auto_ai_btn.setText("Let AI Do Everything: OFF")
            self.auto_ai_tab_btn.setText("One-Click: Let AI Do Everything on Round Start")
        elif running:
            self.auto_ai_btn.setText("AI Everything: ON (Running...)")
            self.auto_ai_tab_btn.setText("AI Auto-Control: RUNNING...")
        elif in_camp:
            self.auto_ai_btn.setText("AI Everything: ON (Active)")
            self.auto_ai_tab_btn.setText("AI Auto-Control: ACTIVE (Click to Stop)")
        else:
            self.auto_ai_btn.setText("AI Everything: ARMED (Wait Round)")
            self.auto_ai_tab_btn.setText("AI Auto-Control: ARMED (Waiting for Round Start)")

    def _on_auto_ai_toggled(self, checked: bool) -> None:
        self._ai_auto_enabled = checked
        self.settings.setValue("ai_auto_enabled", checked)
        self.auto_ai_tab_btn.blockSignals(True)
        self.auto_ai_tab_btn.setChecked(checked)
        self.auto_ai_tab_btn.blockSignals(False)

        if checked:
            self._last_ai_auto_turn = None
            in_camp = bool(self.last_status.get("connected") and self.last_status.get("inCampaign"))
            if in_camp:
                if self.auto_spectator_cb.isChecked() and not self.last_status.get("spectatorMode"):
                    self.bridge.run_actions([{"type": "set_game_rules", "spectatorMode": True}], toast="[AI Mod] Spectator AI ON")
                self._last_ai_auto_turn = self.last_status.get("turn")
                self._trigger_ai_auto_everything(is_round_start=True)
            else:
                self._append_chat(
                    "AI Auto-Control",
                    "Armed! Once the round starts, AI will automatically manage everything within the Mod Menu.",
                    "#7be09b",
                )
        else:
            self._append_chat("AI Auto-Control", "Turned OFF.", "#9fb0c9")
        self._update_auto_ai_button_ui()

    def _trigger_ai_auto_everything(self, is_round_start: bool) -> None:
        if self._ai_worker and self._ai_worker.isRunning():
            return
        turn_txt = self.last_status.get("turn", "?")
        label = "Round started — letting AI manage everything in the Mod Menu..." if is_round_start else f"Turn {turn_txt} — AI managing Mod Menu..."
        self._append_chat("AI Auto-Control", label, "#7be09b")
        self.send_btn.setEnabled(False)
        self.ai_status_lbl.setText(label)

        self._ai_worker = AIWorker(
            self.agent,
            mode="auto_everything",
            is_round_start=is_round_start,
            directive=self.auto_directive_in.text(),
        )
        self._ai_worker.progress.connect(self.ai_status_lbl.setText)
        self._ai_worker.finished_result.connect(self._on_ai_finished)
        self._ai_worker.start()
        self._update_auto_ai_button_ui()

    def _on_model_changed(self) -> None:
        mid = self.model_combo.currentData()
        self.agent.model = mid
        self.settings.setValue("ai_model", mid)

    def show_centered(self) -> None:
        ensure_aoh2_not_fullscreen()
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        screen = QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(
                geo.x() + (geo.width() - self.width()) // 2,
                geo.y() + (geo.height() - self.height()) // 2,
            )
        self.show()
        self.raise_()
        self.activateWindow()
        win_id = int(self.winId())
        self.hotkey.menu_win_id = win_id
        activate_window(win_id)
        QTimer.singleShot(110, lambda: self._reassert_overlay_focus(win_id))
        self.prompt_input.setFocus()
        self.refresh_status()

    def _reassert_overlay_focus(self, win_id: int) -> None:
        if self.isVisible() and not self.isMinimized():
            self.raise_()
            self.activateWindow()
            activate_window(win_id)

    def hide_to_game(self) -> None:
        self.hide()
        QTimer.singleShot(50, focus_aoh2_window)

    def toggle_overlay(self) -> None:
        if self.isVisible() and not self.isMinimized() and (
            self.isActiveWindow() or is_window_active(int(self.winId()))
        ):
            self.hide_to_game()
        else:
            self.show_centered()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        event.ignore()
        self.hide_to_game()

    def launch_game(self) -> None:
        if shutil.which("steam"):
            cmd = ["steam", "steam://rungameid/603850"]
        elif shutil.which("flatpak"):
            cmd = ["flatpak", "run", "com.valvesoftware.Steam", "steam://rungameid/603850"]
        else:
            QMessageBox.warning(self, "Launch AoH2", "Steam executable was not found on PATH.")
            return
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            QMessageBox.warning(self, "Launch AoH2", f"Could not launch Steam: {exc}")

    def refresh_status(self) -> None:
        if self._status_worker and self._status_worker.isRunning():
            return
        self._status_worker = StatusWorker(self.bridge, need_ideologies=not self._ideologies_loaded)
        self._status_worker.status_ready.connect(self._on_status_ready)
        self._status_worker.start()

    def _on_status_ready(self, st: Dict[str, Any]) -> None:
        self.last_status = st
        if not st.get("connected"):
            self._bridge_was_connected = False
            self._ideologies_loaded = False
            self._was_in_campaign = False
            self._last_ai_auto_turn = None
            if st.get("windowDetected"):
                self.conn_badge.setText("GAME OPEN — BRIDGE OFFLINE (RESTART AOH2)")
                self.conn_badge.setToolTip(
                    "Age of History II window detected, but the in-game bridge on port 47202 is not responding. "
                    "Close and relaunch the game so the patched AoC2.exe loads."
                )
                self.conn_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #362814; color: #fbbf24; font-weight: 700; font-size: 11px;")
            else:
                self.conn_badge.setText("GAME OFFLINE (DISK MODE)")
                self.conn_badge.setToolTip("")
                self.conn_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #3a1922; color: #fb7185; font-weight: 700; font-size: 11px;")
            for k, cap in [
                ("civ", "Civ: —"), ("turn", "Turn: —"), ("money", "Gold: —"),
                ("move", "Move: —"), ("diplo", "Diplo: —"), ("tech", "Tech: —"),
                ("prov", "Selected: —"), ("pop", "Pop: —"), ("econ", "Econ: —"),
                ("army", "Army: —"), ("provs", "Provinces: —"), ("wars", "Wars: —"),
                ("rts", "RTS: —"),
            ]:
                self.hud_labels[k].setText(cap)
            self.wars_summary_lbl.setText("Active Wars: —")
            self._update_auto_ai_button_ui()
            return
        bridge_ver = str(st.get("bridgeVersion") or "1.0")
        bridge_outdated = bridge_ver != EXPECTED_BRIDGE_VERSION
        self.conn_badge.setToolTip(
            f"Bridge v{bridge_ver} is outdated (expected v{EXPECTED_BRIDGE_VERSION}). Re-patch & restart AoH2 for v2.0 features."
            if bridge_outdated
            else f"Live Mod Bridge v{bridge_ver} active on 127.0.0.1:47202"
        )
        just_connected = not self._bridge_was_connected
        self._bridge_was_connected = True
        rejected_count = int(st.get("peaceOffersRejected", 0) or 0)
        last_from = str(st.get("lastRejectedPeaceFrom") or "")
        if last_from:
            self.peace_rejected_lbl.setText(f"Auto-declined: {rejected_count} (last: {last_from})")
        else:
            self.peace_rejected_lbl.setText(f"Auto-declined: {rejected_count}")
        if just_connected or (
            "autoRejectPeace" in st and bool(st.get("autoRejectPeace")) != self._auto_reject_peace
        ):
            want_reject = self._auto_reject_peace
            threading.Thread(
                target=lambda: self.bridge.run_actions([{"type": "set_auto_reject_peace", "enabled": want_reject}]),
                daemon=True,
            ).start()

        if not st.get("inCampaign"):
            self._was_in_campaign = False
            self._last_ai_auto_turn = None
            tag = f"v{bridge_ver}" + (" — UPDATE" if bridge_outdated else "")
            self.conn_badge.setText(f"CONNECTED ({tag} MAIN MENU)")
            self.conn_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #362814; color: #fbbf24; font-weight: 700; font-size: 11px;")
            self.wars_summary_lbl.setText("Active Wars: —")
            self._update_auto_ai_button_ui()
            return

        is_round_start = not self._was_in_campaign
        self._was_in_campaign = True
        cur_turn = st.get("turn")

        ver_tag = f"v{bridge_ver}" + (" [OLD]" if bridge_outdated else "")
        self.conn_badge.setText(f"LIVE CAMPAIGN ({ver_tag})")
        self.conn_badge.setStyleSheet(
            "padding: 3px 9px; border-radius: 10px; background: #362814; color: #fbbf24; font-weight: 700; font-size: 11px;"
            if bridge_outdated
            else "padding: 3px 9px; border-radius: 10px; background: #14332a; color: #4ade80; font-weight: 700; font-size: 11px;"
        )
        p = st.get("player") or {}
        ap = st.get("activeProvince")
        ideo = f" ({p.get('ideologyName')})" if p.get("ideologyName") else ""
        self.hud_labels["civ"].setText(f"Civ: {p.get('name', '—')}{ideo}")
        self.hud_labels["turn"].setText(f"Turn {st.get('turn', '—')} ({st.get('date', '')})")
        self.hud_labels["money"].setText(f"Gold: {p.get('money', 0):,}")
        self.hud_labels["move"].setText(f"Move: {p.get('movePoints', 0)}")
        self.hud_labels["diplo"].setText(f"Diplo: {p.get('diplomacyPoints', 0)}")
        self.hud_labels["tech"].setText(f"Tech: {p.get('techLevel', 0)}")
        if ap:
            self.hud_labels["prov"].setText(f"Selected: {ap.get('name')} (#{ap.get('provinceId')}, Army {ap.get('army', 0):,})")
        else:
            self.hud_labels["prov"].setText("Selected: None")

        self.hud_labels["pop"].setText(f"Pop: {p.get('totalPopulation', 0):,}")
        self.hud_labels["econ"].setText(f"Econ: {p.get('totalEconomy', 0):,}")
        self.hud_labels["army"].setText(f"Army: {p.get('totalArmy', 0):,}")
        self.hud_labels["provs"].setText(f"Provinces: {p.get('numProvinces', 0)}")
        wars_now = st.get("wars") or []
        self.hud_labels["wars"].setText(f"Wars: {len(wars_now)}")
        rts_state = "Paused" if st.get("rtsPaused") else f"Running ({st.get('rtsSpeed', 1)}x)"
        self.hud_labels["rts"].setText(f"RTS: {rts_state}")

        if st.get("_ideologies"):
            self._ideologies_loaded = True
            self.ideology_combo.blockSignals(True)
            self.ideology_combo.clear()
            for item in st["_ideologies"]:
                self.ideology_combo.addItem(item["name"], item["ideologyId"])
            self.ideology_combo.blockSignals(False)

        top_civs = st.get("topCivs") or []
        if top_civs:
            cur_data = self.ed_civ_picker.currentData()
            self.ed_civ_picker.blockSignals(True)
            self.ed_civ_picker.clear()
            self.ed_civ_picker.addItem("Select active civ to fill Civ B...", "")
            for cv in top_civs:
                war_tag = " [AT WAR]" if cv.get("atWarWithPlayer") else ""
                self.ed_civ_picker.addItem(
                    f"{cv['name']} ({cv['numProvinces']}p, rel {cv.get('relationToPlayer', 0)}){war_tag}",
                    cv["name"],
                )
            if cur_data:
                idx = self.ed_civ_picker.findData(cur_data)
                if idx >= 0:
                    self.ed_civ_picker.setCurrentIndex(idx)
            self.ed_civ_picker.blockSignals(False)

        wars = st.get("wars") or []
        if wars:
            war_lines = []
            for w in wars[:6]:
                ag = ", ".join(a["name"] for a in w.get("aggressors", []))
                df = ", ".join(d["name"] for d in w.get("defenders", []))
                war_lines.append(f"{ag} vs {df}")
            suffix = f" (+{len(wars) - 6} more)" if len(wars) > 6 else ""
            self.wars_summary_lbl.setText(f"Active Wars ({len(wars)}): " + " | ".join(war_lines) + suffix)
        else:
            self.wars_summary_lbl.setText("Active Wars: None")

        if self._ai_auto_enabled:
            if is_round_start and self.auto_spectator_cb.isChecked() and not st.get("spectatorMode"):
                self.bridge.run_actions([{"type": "set_game_rules", "spectatorMode": True}], toast="[AI Mod] Spectator AI ON")
            if not (self._ai_worker and self._ai_worker.isRunning()):
                should_run = (self._last_ai_auto_turn is None) or (
                    self.auto_every_turn_cb.isChecked() and cur_turn is not None and cur_turn != self._last_ai_auto_turn
                )
                if should_run:
                    self._last_ai_auto_turn = cur_turn
                    self._trigger_ai_auto_everything(is_round_start=is_round_start)
        self._update_auto_ai_button_ui()

    def _append_chat(self, who: str, text: str, color: str = "#e2e8f0", extra: str = "") -> None:
        safe = html.escape(text).replace("\n", "<br>")
        extra_html = f"<div style='color:#94a3b8;font-size:11px;margin-top:3px;'>{html.escape(extra)}</div>" if extra else ""
        self.chat_view.append(
            f"<div style='margin:6px 0;padding:8px 10px;background:#1e2230;border-left:3px solid {color};border-radius:4px;'>"
            f"<b style='color:{color};'>{html.escape(who)}:</b> {safe}{extra_html}</div>"
        )

    def _clear_chat(self) -> None:
        self.agent.history.clear()
        self.chat_view.clear()

    def _run_chip(self, prompt_text: str) -> None:
        self.prompt_input.setText(prompt_text)
        self.send_ai_prompt()

    def send_ai_prompt(self) -> None:
        prompt = self.prompt_input.text().strip()
        if not prompt:
            return
        if self._ai_worker and self._ai_worker.isRunning():
            return
        self.prompt_input.clear()
        self._append_chat("You", prompt, "#7bb6ff")
        self.send_btn.setEnabled(False)
        self.ai_status_lbl.setText("Starting AI...")

        self._ai_worker = AIWorker(self.agent, prompt)
        self._ai_worker.progress.connect(self.ai_status_lbl.setText)
        self._ai_worker.finished_result.connect(self._on_ai_finished)
        self._ai_worker.start()

    def _on_ai_finished(self, res: AgentTurnResult) -> None:
        self.send_btn.setEnabled(True)
        self.ai_status_lbl.setText("")
        extra_parts: List[str] = []
        if res.inspected:
            extra_parts.append("Inspected: " + ", ".join(res.inspected))
        if res.executed_actions:
            extra_parts.append("Actions: " + ", ".join(str(a.get("type")) for a in res.executed_actions))
        extra = " | ".join(extra_parts)

        if res.ok:
            self._append_chat("AI Modder", res.summary, "#7dcfff", extra)
        else:
            msg = res.summary + ("\nError: " + res.error if res.error else res.error)
            self._append_chat("AI Error", msg.strip(), "#fb7185", extra)

        self._update_undo_button()
        self._update_auto_ai_button_ui()
        self._refresh_files_and_backups()
        self.refresh_status()

    def undo_last_action(self) -> None:
        res = self.agent.undo_last()
        if res.get("ok"):
            self._append_chat("Undo", res.get("summary", "Reverted."), "#4ade80")
        else:
            self._append_chat("Undo Failed", res.get("error", "Could not undo."), "#fb7185")
        self._update_undo_button()
        self._update_auto_ai_button_ui()
        self._refresh_files_and_backups()
        self.refresh_status()

    def _quick_action(self, actions: List[Dict[str, Any]], toast: str) -> None:
        status_before = self.last_status
        res = self.bridge.run_actions(actions, toast=f"[Mod Menu] {toast}")
        if not res.get("ok"):
            QMessageBox.warning(self, "Mod Menu", str(res.get("error", "Action failed (is a campaign loaded?)")))
        else:
            results = res.get("results") or []
            errs = [r.get("error") for r in results if not r.get("ok")]
            if errs:
                QMessageBox.warning(self, "Mod Menu", "\n".join(str(e) for e in errs))
            if self.agent.record_manual_actions(status_before, actions, results):
                self._update_undo_button()
        self.refresh_status()

    def _apply_ideology_cheat(self) -> None:
        ideo_id = self.ideology_combo.currentData()
        ideo_name = self.ideology_combo.currentText()
        self._quick_action([{"type": "set_ideology", "civ": "player", "ideologyId": ideo_id}], f"Switched to {ideo_name}")

    def _apply_custom_resource(self, add: bool) -> None:
        res_kind = self.custom_res_type.currentData()
        raw_val = self.custom_res_val.value()
        if res_kind == "technology":
            val = raw_val / 100.0
            act_type = "add_technology" if add else "set_technology"
            key = "amount" if add else "level"
            self._quick_action([{"type": act_type, key: val}], f"Tech {'+' if add else '='} {val:.2f}")
            return
        act_type = f"{'add' if add else 'set'}_{res_kind}"
        self._quick_action([{"type": act_type, "amount": raw_val}], f"{res_kind} {'+' if add else '='} {raw_val:,}")

    def _populate_province_editor(self, p: Dict[str, Any]) -> None:
        core_txt = " [Core]" if p.get("hasOwnerCore") else ""
        self.prov_title_lbl.setText(f"{p.get('name')} (#{p.get('provinceId')}) — Owner: {p.get('ownerName')}{core_txt}")
        self.ed_prov_id.setValue(int(p.get("provinceId", 0)))
        self.ed_prov_pop.setValue(int(p.get("population", 1000)))
        self.ed_prov_econ.setValue(int(p.get("economy", 100)))
        self.ed_prov_army.setValue(int(p.get("army", 0)))
        self.ed_prov_dev.setValue(float(p.get("development", 1.0)))
        self.ed_prov_happy.setValue(float(p.get("happiness", 1.0)))
        self.ed_prov_owner.setText(str(p.get("ownerCivId", "")))
        blds = p.get("buildings") or {}
        for key, sp in self.ed_bld.items():
            sp.setValue(int(blds.get(key, 0)))
        self.ed_prov_core_cb.setChecked(False)

    def _max_province_editor_buildings(self) -> None:
        for key, sp in self.ed_bld.items():
            sp.setValue(1 if key == "port" else 3)

    def _on_civ_picker_changed(self) -> None:
        val = self.ed_civ_picker.currentData()
        if val:
            self.ed_civ_b.setText(str(val))

    def _load_selected_province(self) -> None:
        st = self.bridge.get_status()
        ap = st.get("activeProvince")
        if not ap:
            QMessageBox.information(self, "Province Editor", "Click a province on the map in Age of History II first.")
            return
        self._populate_province_editor(ap)

    def _load_province_by_query(self) -> None:
        q = self.prov_search_in.text().strip()
        if not q:
            self._load_selected_province()
            return
        kw: Dict[str, Any] = {"item_id": int(q)} if q.isdigit() else {"q": q}
        res = self.bridge.inspect("province", **kw)
        if not res.get("ok") or not res.get("province"):
            QMessageBox.warning(self, "Province Editor", str(res.get("error", "Province not found")))
            return
        self._populate_province_editor(res["province"])

    def _apply_province_editor(self) -> None:
        act: Dict[str, Any] = {
            "type": "set_province",
            "provinceId": self.ed_prov_id.value(),
            "population": self.ed_prov_pop.value(),
            "economy": self.ed_prov_econ.value(),
            "army": self.ed_prov_army.value(),
            "development": self.ed_prov_dev.value(),
            "happiness": self.ed_prov_happy.value(),
        }
        owner = self.ed_prov_owner.text().strip()
        if owner:
            act["owner"] = int(owner) if owner.isdigit() else owner
        for key, sp in self.ed_bld.items():
            act[key] = sp.value()
        if self.ed_prov_core_cb.isChecked():
            act["addCore"] = True
        self._quick_action([act], f"Updated province #{self.ed_prov_id.value()}")

    def _run_diplomacy_op(self, op: str) -> None:
        cA = self.ed_civ_a.text().strip() or "player"
        if op == "white_peace_all":
            self._quick_action([{"type": "diplomacy", "op": op, "civA": int(cA) if cA.isdigit() else cA}], "White peace all wars")
            return
        cB = self.ed_civ_b.text().strip()
        if not cB:
            QMessageBox.information(self, "Diplomacy", "Enter Civ B (name or ID) first.")
            return
        act = {
            "type": "diplomacy",
            "op": op,
            "civA": int(cA) if cA.isdigit() else cA,
            "civB": int(cB) if cB.isdigit() else cB,
            "value": self.ed_rel_val.value(),
        }
        self._quick_action([act], f"Diplomacy: {op}")

    def _repatch_bridge(self) -> None:
        patch_script = Path(__file__).resolve().parent.parent / "bridge" / "patch_jar.py"
        try:
            proc = subprocess.run(
                [sys.executable, str(patch_script), "--game-dir", str(self.files.game_dir), "--install"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            st = subprocess.run(
                [sys.executable, str(patch_script), "--game-dir", str(self.files.game_dir), "--status"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            msg = (proc.stdout or proc.stderr or "").strip() + "\n\n" + (st.stdout or "").strip()
            if proc.returncode == 0:
                QMessageBox.information(self, "Live Bridge", msg.strip())
            else:
                QMessageBox.warning(self, "Live Bridge Error", msg.strip())
        except Exception as exc:
            QMessageBox.warning(self, "Live Bridge Error", str(exc))

    def _refresh_files_and_backups(self) -> None:
        self._all_editable_files = self.files.list_editable_files()
        self._filter_files_list(self.file_filter_in.text() if hasattr(self, "file_filter_in") else "")

        self.backups_list.clear()
        for b in self.files.list_backups():
            item = QListWidgetItem(f"{b['created']} — {b['rel_path']}")
            item.setData(Qt.ItemDataRole.UserRole, b["backup_path"])
            self.backups_list.addItem(item)

    def _filter_files_list(self, text: str) -> None:
        needle = (text or "").strip().lower()
        self.files_list.clear()
        for rel in self._all_editable_files:
            if not needle or needle in rel.lower():
                self.files_list.addItem(rel)

    def _on_file_selected(self, item: QListWidgetItem) -> None:
        rel = item.text()
        res = self.files.read_file(rel, max_chars=80000)
        if res.get("ok"):
            self._current_file_path = rel
            self.file_header_lbl.setText(f"Editing: {rel} ({res['size']} bytes)")
            self.file_editor.setPlainText(res["content"])

    def _save_current_file(self) -> None:
        if not self._current_file_path:
            return
        res = self.files.write_file_full(self._current_file_path, self.file_editor.toPlainText())
        if res.get("ok"):
            QMessageBox.information(self, "Saved", f"Saved {self._current_file_path} (backup created).")
            self._refresh_files_and_backups()
        else:
            QMessageBox.warning(self, "Error", str(res.get("error", "Failed to save")))

    def _restore_selected_backup(self) -> None:
        item = self.backups_list.currentItem()
        if not item:
            return
        bp = item.data(Qt.ItemDataRole.UserRole)
        res = self.files.restore_backup(bp)
        if res.get("ok"):
            QMessageBox.information(self, "Restored", f"Restored {res['restored']}")
            if self._current_file_path == res["restored"]:
                reread = self.files.read_file(self._current_file_path, max_chars=80000)
                if reread.get("ok"):
                    self.file_editor.setPlainText(reread["content"])
        else:
            QMessageBox.warning(self, "Error", str(res.get("error", "Restore failed")))

    def _enable_windowed_mode(self) -> None:
        screen = QGuiApplication.primaryScreen()
        w, h = (1600, 900)
        if screen:
            geo = screen.availableGeometry()
            w = max(1280, geo.width() - 40)
            h = max(720, geo.height() - 40)
        self.files.set_windowed_mode(width=w, height=h, fullscreen=False)
        self._refresh_files_and_backups()
        QMessageBox.information(self, "Windowed Mode Saved", f"Updated AoCII/config.ini to {w}x{h} windowed.\nRestart Age of History II if it is currently open.")

    def _enable_fullscreen_mode(self) -> None:
        screen = QGuiApplication.primaryScreen()
        w, h = (1920, 1080)
        if screen:
            geo = screen.geometry()
            w, h = geo.width(), geo.height()
        self.files.set_windowed_mode(width=w, height=h, fullscreen=True)
        self._refresh_files_and_backups()
        QMessageBox.information(self, "Fullscreen Saved", f"Updated AoCII/config.ini to {w}x{h} fullscreen.")
