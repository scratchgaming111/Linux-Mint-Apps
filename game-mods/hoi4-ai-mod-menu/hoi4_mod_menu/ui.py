"""PyQt6 Always-On-Top Overlay Mod Menu with Built-in Gemini AI for Hearts of Iron IV.

Styled with the workspace TokyoNight-Sapphire dark theme (AGENTS.md).
"""
from __future__ import annotations

import html
import subprocess
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QSettings, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QColor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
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
    QMenu,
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
)

from .ai_agent import AVAILABLE_MODELS, AgentTurnResult, HOI4AIAgent
from .console_bridge import HOI4ConsoleBridge
from .hotkey import (
    X11HotkeyListener,
    activate_window,
    ensure_hoi4_not_fullscreen,
    find_hoi4_window_id,
    focus_hoi4_window,
    is_window_active,
)
from .mod_generator import SPIRIT_DEFINITIONS, CompanionModManager
from .paths import HOI4FilesManager


# TokyoNight-Sapphire Dark Theme (matching /home/linux/Project/AGENTS.md)
TOKYO_DARK_QSS = """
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
    border-radius: 8px;
    background-color: #161822;
}
QTabBar::tab {
    background-color: #12141c;
    color: #94a3b8;
    padding: 8px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #1e2230;
    color: #7dcfff;
    border-bottom: 2px solid #7aa2f7;
}
QTabBar::tab:hover:!selected {
    color: #e2e8f0;
    background-color: #1a1e2b;
}
QGroupBox {
    background-color: #1e2230;
    border: 1px solid #2d3348;
    border-radius: 8px;
    margin-top: 10px;
    padding: 12px 8px 8px 8px;
    font-weight: 600;
    color: #7dcfff;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: #7dcfff;
}
QGroupBox QWidget, QGroupBox QLabel, QGroupBox QCheckBox {
    background-color: transparent;
}
QPushButton {
    background-color: #252b3d;
    color: #e2e8f0;
    border: 1px solid #333b54;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #2f3750;
    border-color: #7aa2f7;
    color: #f8fafc;
}
QPushButton:pressed {
    background-color: #1a1f2e;
}
QPushButton:disabled {
    color: #64748b;
    background-color: #1a1d28;
    border-color: #262c3f;
}
QPushButton#PrimaryBtn {
    background-color: #2b4c7e;
    color: #f8fafc;
    border: 1px solid #7aa2f7;
}
QPushButton#PrimaryBtn:hover {
    background-color: #365f9e;
    border-color: #7dcfff;
}
QPushButton#SuperBtn {
    background-color: #14332a;
    color: #4ade80;
    border: 1px solid #4ade80;
    padding: 9px 16px;
    font-size: 13px;
}
QPushButton#SuperBtn:hover {
    background-color: #1b4538;
    color: #86efac;
}
QPushButton#ChipBtn {
    background-color: #172a45;
    color: #7dcfff;
    border: 1px solid #2d4c73;
    border-radius: 14px;
    padding: 4px 11px;
    font-size: 12px;
    font-weight: 500;
}
QPushButton#ChipBtn:hover {
    border-color: #7dcfff;
    color: #f8fafc;
}
QPushButton#DangerBtn {
    background-color: #3a1922;
    color: #fb7185;
    border: 1px solid #7f293b;
}
QPushButton#DangerBtn:hover {
    background-color: #4f202d;
    border-color: #fb7185;
}
QPushButton#ToggleBtn:checked {
    background-color: #14332a;
    color: #4ade80;
    border: 1px solid #4ade80;
}
QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox, QListWidget {
    background-color: #141722;
    color: #e2e8f0;
    border: 1px solid #333b54;
    border-radius: 6px;
    padding: 5px 8px;
}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #7dcfff;
}
QListWidget::item:selected {
    background-color: #172a45;
    color: #7dcfff;
}
QScrollArea {
    border: none;
    background-color: #161822;
}
QScrollBar:vertical {
    background: #12141c;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #2d3348;
    min-height: 24px;
    border-radius: 5px;
}
QScrollBar::handle:vertical:hover {
    background: #7aa2f7;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


def make_tray_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#12141c"))
    p.setPen(QColor("#7dcfff"))
    p.drawRoundedRect(4, 4, 56, 56, 12, 12)
    p.setPen(QColor("#7aa2f7"))
    font = p.font()
    font.setBold(True)
    font.setPointSize(17)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "HOI4")
    p.end()
    return QIcon(pix)


class AIWorker(QThread):
    progress = pyqtSignal(str)
    finished_result = pyqtSignal(object)

    def __init__(
        self,
        agent: HOI4AIAgent,
        prompt: str = "",
        mode: str = "task",
        target_tag: str = "",
        directive: str = "",
        auto_send: bool = True,
    ):
        super().__init__()
        self.agent = agent
        self.prompt = prompt
        self.mode = mode
        self.target_tag = target_tag
        self.directive = directive
        self.auto_send = auto_send

    def run(self) -> None:
        try:
            if self.mode == "recommend_apply":
                res = self.agent.run_recommend_and_apply(
                    target_tag=self.target_tag,
                    directive=self.directive,
                    auto_send=self.auto_send,
                    on_progress=self.progress.emit,
                )
            else:
                res = self.agent.run_task(
                    user_request=self.prompt,
                    target_tag=self.target_tag,
                    auto_send=self.auto_send,
                    on_progress=self.progress.emit,
                )
        except Exception as exc:
            res = AgentTurnResult(ok=False, summary="", error=str(exc))
        self.finished_result.emit(res)


class HOI4ModMenuWindow(QMainWindow):
    def __init__(self, start_hidden: bool = False):
        super().__init__()
        self.files = HOI4FilesManager()
        self.mod_mgr = CompanionModManager(self.files)
        self.bridge = HOI4ConsoleBridge(self.files)
        self.agent = HOI4AIAgent(self.bridge, self.files, self.mod_mgr)
        self.settings = QSettings("hoi4-ai-mod-menu", "ModMenu")

        self._ai_worker: Optional[AIWorker] = None
        self._current_file_path: Optional[str] = None
        self._country_tags = self.files.list_country_tags()

        self.setWindowTitle("HOI4 AI Mod Menu")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.resize(1100, 780)
        self.setStyleSheet(TOKYO_DARK_QSS)
        self.setWindowIcon(make_tray_icon())

        self._build_ui()
        self._setup_tray()
        self._setup_hotkeys()
        self._restore_preferences()

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self.refresh_status)
        self._poll_timer.start(2500)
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
        hl.setContentsMargins(12, 8, 12, 8)
        hl.setSpacing(8)

        title = QLabel("Hearts of Iron IV — AI Mod Menu")
        title.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc; background: transparent;")
        hl.addWidget(title)

        self.game_badge = QLabel("GAME: CHECKING")
        self.game_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #172a45; color: #7dcfff; font-weight: 700; font-size: 11px;")
        hl.addWidget(self.game_badge)

        self.mod_badge = QLabel("MOD: CHECKING")
        self.mod_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #172a45; color: #7dcfff; font-weight: 700; font-size: 11px;")
        hl.addWidget(self.mod_badge)

        hl.addStretch()

        self.auto_send_cb = QCheckBox("Auto-Send (`) to HOI4")
        self.auto_send_cb.setChecked(True)
        self.auto_send_cb.setToolTip(
            "When checked, clicking any cheat or AI command writes ai_mod_run.txt, focuses HOI4, opens console (`), runs it, and closes console."
        )
        self.auto_send_cb.toggled.connect(lambda c: self.settings.setValue("auto_send", c))
        hl.addWidget(self.auto_send_cb)

        self.global_ins_cb = QCheckBox("Ins Anywhere")
        self.global_ins_cb.setChecked(True)
        self.global_ins_cb.setToolTip("Toggle with Ins (Fn+Del) / Ctrl+Shift+M even if HOI4 isn't focused.")
        self.global_ins_cb.toggled.connect(self._on_ins_mode_changed)
        hl.addWidget(self.global_ins_cb)

        self.bind_key_btn = QPushButton("Bind Extra Key")
        self.bind_key_btn.clicked.connect(self._start_bind_custom_key)
        hl.addWidget(self.bind_key_btn)

        launch_btn = QPushButton("Launch HOI4")
        launch_btn.clicked.connect(self.launch_game)
        hl.addWidget(launch_btn)

        hide_btn = QPushButton("Back to Game (Ins / Esc)")
        hide_btn.setObjectName("PrimaryBtn")
        hide_btn.clicked.connect(self.hide_to_game)
        hl.addWidget(hide_btn)

        main_layout.addWidget(header)

        # HUD strip
        hud = QFrame()
        hud.setObjectName("HudStrip")
        hud_l = QHBoxLayout(hud)
        hud_l.setContentsMargins(12, 6, 12, 6)
        hud_l.setSpacing(12)

        ver_lbl = QLabel(f"HOI4: {self.files.get_game_version()}")
        ver_lbl.setStyleSheet("color: #94a3b8; font-weight: 600;")
        hud_l.addWidget(ver_lbl)

        hud_l.addWidget(QLabel("Target Tag (optional):"))
        self.tag_combo = QComboBox()
        self.tag_combo.setMinimumWidth(200)
        self.tag_combo.addItem("Current Player Country (auto)", "")
        for code, name in self._country_tags:
            self.tag_combo.addItem(f"{code} — {name}", code)
        self.tag_combo.currentIndexChanged.connect(lambda: self.settings.setValue("target_tag", self.tag_combo.currentData()))
        hud_l.addWidget(self.tag_combo)

        hud_l.addStretch()

        self.last_status_lbl = QLabel("Ready — press Ins (Fn+Del) anytime in game.")
        self.last_status_lbl.setStyleSheet("color: #7dcfff; font-size: 12px; font-weight: 500;")
        hud_l.addWidget(self.last_status_lbl)

        copy_run_btn = QPushButton("Copy `run ai_mod_run.txt`")
        copy_run_btn.setToolTip("Copy the console command to clipboard in case you want to paste it manually in HOI4.")
        copy_run_btn.clicked.connect(self._copy_run_cmd)
        hud_l.addWidget(copy_run_btn)

        main_layout.addWidget(hud)

        # Tabs
        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs, 1)

        self.tabs.addTab(self._build_ai_tab(), "AI Assistant (Ins)")
        self.tabs.addTab(self._build_cheats_tab(), "One-Click Cheats")
        self.tabs.addTab(self._build_nation_tab(), "Nation, Armies & Diplomacy")
        self.tabs.addTab(self._build_mod_tab(), "Companion Mod & Backups")

    def _build_ai_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(8)

        # Model + Undo bar
        top = QHBoxLayout()
        top.addWidget(QLabel("Gemini Model:"))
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

        # One-Click AI Super Setup bar
        auto_bar = QFrame()
        auto_bar.setObjectName("HudStrip")
        ab_l = QHBoxLayout(auto_bar)
        ab_l.setContentsMargins(10, 8, 10, 8)
        ab_l.setSpacing(8)

        self.ai_super_btn = QPushButton("One-Click: AI Recommend & Apply Everything")
        self.ai_super_btn.setObjectName("SuperBtn")
        self.ai_super_btn.setToolTip(
            "Gemini inspects your chosen nation's history, recommends the best tech/weapons/money/factories/army setup, and applies it!"
        )
        self.ai_super_btn.clicked.connect(self._run_ai_recommend_apply)
        ab_l.addWidget(self.ai_super_btn)

        self.ai_directive_in = QLineEdit()
        self.ai_directive_in.setPlaceholderText("Optional strategy (e.g. 'Blitzkrieg tanks + air supremacy' or 'Peaceful mega economy')...")
        self.ai_directive_in.editingFinished.connect(
            lambda: self.settings.setValue("ai_directive", self.ai_directive_in.text().strip())
        )
        ab_l.addWidget(self.ai_directive_in, 1)
        lay.addWidget(auto_bar)

        # Quick chips
        chips = QHBoxLayout()
        chips.setSpacing(6)
        presets = [
            ("Research All + Weapons + Money", "Research all technologies and special projects, give me massive weapons stockpiles, +50000 CIC bank, +2000 PP, +5M manpower, +500 XP/CP, +500k fuel, and 100% stability/war support."),
            ("Add Recommended Armies", "Spawn an elite balanced army group for my country with infantry, tanks, and motorized divisions plus matching equipment and support."),
            ("Max Factories & Resources", "Build factories, infrastructure, AA, and dockyards across my owned states and add plenty of all 7 resources (steel, oil, aluminium, rubber, tungsten, chromium, coal) to my capital."),
            ("God Mode Spirits", "Enable all 4 AI Mod national spirits (Super Economy, Invincible Army, Hyper Research, Infinite Fuel) and turn on instant construction & fast training."),
            ("Best Setup for Selected Nation", "Inspect the currently selected country tag's history file and recommend the best strategy, factories, armies, and tech focus — don't execute yet, just advise."),
            ("Search Console Docs", "Search console_commands_documentation.md for `internationalmarket` or `cic` commands and explain how money/CIC balance works in HOI4 v1.20."),
        ]
        for label, prompt_text in presets:
            btn = QPushButton(label)
            btn.setObjectName("ChipBtn")
            btn.clicked.connect(lambda _=False, p=prompt_text: self._run_chip(p))
            chips.addWidget(btn)
        chips.addStretch()
        lay.addLayout(chips)

        # Chat log
        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setHtml(
            "<p style='color:#94a3b8;'><b style='color:#7dcfff;'>Gemini AI Ready for HOI4 v1.20!</b> "
            "Press <b>Ins (Fn+Del)</b> anytime in single-player (non-Ironman) and ask in plain English to "
            "research all tech, add weapons, boost CIC/PP/manpower balance, spawn armies, build factories, "
            "manage diplomacy, or inspect game files/docs.<br>"
            "<span style='color:#fbbf24;'>Tip:</span> Install/enable the <b>Companion Mod</b> (last tab) "
            "for one-click in-game Decisions and army/factory/spirit scripted effects.</p>"
        )
        lay.addWidget(self.chat_view, 1)

        # Input row
        inp_row = QHBoxLayout()
        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("Ask Gemini AI (e.g. 'Give me 100k rifles, 50k CIC bank, 6 tank divs, and annex Austria')...")
        self.prompt_input.returnPressed.connect(self.send_ai_prompt)
        inp_row.addWidget(self.prompt_input, 1)

        self.send_btn = QPushButton("Ask Gemini & Apply")
        self.send_btn.setObjectName("PrimaryBtn")
        self.send_btn.clicked.connect(self.send_ai_prompt)
        inp_row.addWidget(self.send_btn)
        lay.addLayout(inp_row)

        self.ai_status_lbl = QLabel("")
        self.ai_status_lbl.setStyleSheet("color: #7dcfff; font-size: 12px;")
        lay.addWidget(self.ai_status_lbl)
        return w

    def _build_cheats_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setSpacing(8)

        # Master one-click bar
        master_box = QGroupBox("Recommended One-Click Package")
        ml = QHBoxLayout(master_box)
        super_btn = QPushButton("SUPER START: Research All + Mega Weapons + Huge Balance + Factories + Resources + 24 Divs + Spirits")
        super_btn.setObjectName("SuperBtn")
        super_btn.clicked.connect(self._do_super_start)
        ml.addWidget(super_btn)
        lay.addWidget(master_box)

        grid = QGridLayout()
        grid.setSpacing(8)

        # Research & Tech
        res_box = QGroupBox("One-Click Research & Special Projects")
        rl = QGridLayout(res_box)
        self._add_cmd_btn(rl, 0, 0, "Research All Tech + SP", self.bridge.preset_research_all(), "Research All")
        self._add_cmd_btn(rl, 0, 1, "Research All Tech Only", ["research all"], "Research All Tech")
        self._add_cmd_btn(rl, 1, 0, "Unlock & Research SP", ["sp_unlock_all", "sp_research_all"], "SP Research All")
        self._add_cmd_btn(rl, 1, 1, "Fast Research (1 RP)", ["research_fast"], "Fast Research")
        self._add_cmd_btn(rl, 2, 0, "Click-to-Research (roic)", ["research_on_icon_click"], "ROIC Toggle")
        self._add_cmd_btn(rl, 2, 1, "Instant SP (sp_instant)", ["sp_instant"], "Instant SP")
        grid.addWidget(res_box, 0, 0)

        # Weapons & Equipment
        wpn_box = QGroupBox("One-Click Weapons & Equipment")
        wl = QGridLayout(wpn_box)
        self._add_cmd_btn(wl, 0, 0, "MEGA Weapons Pack (50k+)", self.bridge.preset_weapons_mega(50000), "Mega Weapons")
        self._add_cmd_btn(wl, 0, 1, "+50k Latest All (ale)", ["ale 50000"], "+50k Latest Equip")
        self._add_cmd_btn(wl, 1, 0, "+100k Rifles & +25k Arty/Sup", [
            "ae 100000 infantry_equipment_3",
            "ae 25000 artillery_equipment_3",
            "ae 25000 support_equipment_1",
            "ae 15000 anti_air_equipment_3",
            "ae 15000 anti_tank_equipment_3",
        ], "Infantry + Arty Pack")
        self._add_cmd_btn(wl, 1, 1, "+15k Tanks & +25k Mot/Mech", [
            "ae 8000 light_tank_equipment_3",
            "ae 12000 medium_tank_equipment_3",
            "ae 6000 heavy_tank_equipment_3",
            "ae 8000 modern_tank_equipment_1",
            "ae 25000 motorized_equipment_1",
            "ae 20000 mechanized_equipment_3",
        ], "Armor & Mech Pack")
        self._add_cmd_btn(wl, 2, 0, "+10k Planes (Fight/CAS/Bomb)", [
            "ae 6000 fighter_equipment_3",
            "ae 3000 jet_fighter_equipment_2",
            "ae 4000 CAS_equipment_3",
            "ae 2500 tac_bomber_equipment_3",
            "ae 2000 strat_bomber_equipment_3",
            "ae 2000 nav_bomber_equipment_3",
        ], "Air Force Pack")
        self._add_cmd_btn(wl, 2, 1, "+2k Convoys & +1k Trains", [
            "ae 2000 convoy_1",
            "ae 1000 train_equipment_3",
        ], "Logistics Pack")
        grid.addWidget(wpn_box, 0, 1)

        # Money / Balance / Power
        bal_box = QGroupBox("Money Balance (CIC Bank), PP, Manpower & XP")
        bl = QGridLayout(bal_box)
        self._add_cmd_btn(bl, 0, 0, "MEGA Balance + Super Econ", self.bridge.preset_money_balance(), "Mega Balance")
        self._add_cmd_btn(bl, 0, 1, "+50,000 CIC Bank (stonks)", ["add_cic_bank 50000"], "+50k CIC")
        self._add_cmd_btn(bl, 1, 0, "+250,000 CIC Bank", ["add_cic_bank 250000"], "+250k CIC")
        self._add_cmd_btn(bl, 1, 1, "+2,000 Political Power", ["pp 2000"], "+2000 PP")
        self._add_cmd_btn(bl, 2, 0, "+5,000,000 Manpower", ["manpower 5000000"], "+5M Manpower")
        self._add_cmd_btn(bl, 2, 1, "+500 All XP & +500 CP", ["xp 500", "cp 500"], "+500 XP & CP")
        self._add_cmd_btn(bl, 3, 0, "+500k Fuel & +25 Nukes", ["fuel 500000", "nukes 25"], "+500k Fuel/Nukes")
        self._add_cmd_btn(bl, 3, 1, "100% Stability & War Supp", ["st 100", "ws 100"], "Max Stab/WS")
        grid.addWidget(bal_box, 1, 0)

        # Armies & Factories
        af_box = QGroupBox("Armies, Factories, Resources & Cores")
        al = QGridLayout(af_box)
        self._add_effect_btn(al, 0, 0, "Spawn Full Army Group (24 Divs)", "ai_mod_spawn_elite_army_group")
        self._add_effect_btn(al, 0, 1, "Spawn 10 Elite Infantry Divs", "ai_mod_spawn_infantry_army")
        self._add_effect_btn(al, 1, 0, "Spawn 6 Armored Tank Divs", "ai_mod_spawn_tank_army")
        self._add_effect_btn(al, 1, 1, "Spawn 8 Fast Motorized Divs", "ai_mod_spawn_motorized_army")
        self._add_cmd_btn(al, 2, 0, "Build Factories (Capital +5/+5)", self.bridge.preset_factories("capital", 5, 5, 3), "Capital Factories")
        self._add_cmd_btn(al, 2, 1, "Build Factories (Empire +4/+4)", self.bridge.preset_factories("empire", 4, 4, 2), "Empire Factories")
        self._add_cmd_btn(al, 3, 0, "Add All 7 Resources (Capital)", self.bridge.preset_resources_capital(250), "Capital Resources")
        self._add_cmd_btn(al, 3, 1, "Core All Owned States", self.bridge.preset_core_all(), "Core All")
        grid.addWidget(af_box, 1, 1)

        # Rules & Toggles
        tog_box = QGroupBox("Game Rules & Toggle Cheats (Press Again to Toggle Off)")
        tl = QGridLayout(tog_box)
        toggles = [
            ("Instant Construct (ic)", "instantconstruction"),
            ("Instant Training (it)", "instanttraining"),
            ("Auto-Complete Focus", "Focus.AutoComplete"),
            ("Ignore Focus Prereqs", "Focus.IgnorePrerequisites"),
            ("Decision No Checks", "Decision.NoChecks"),
            ("Allow All Diplo (nocb)", "allowdiplo"),
            ("AI Accepts All (yesman)", "ai_accept"),
            ("Instant Agency / Intel", "Agency.Instant"),
        ]
        for idx, (label, cmd) in enumerate(toggles):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, c=cmd, l=label: self._send_cmds([c], l))
            tl.addWidget(b, idx // 4, idx % 4)
        grid.addWidget(tog_box, 2, 0, 1, 2)

        # Companion Mod National Spirits
        sp_box = QGroupBox("Toggleable Super National Spirits (Companion Mod)")
        sl = QGridLayout(sp_box)
        for idx, (sid, sname, sdesc) in enumerate(SPIRIT_DEFINITIONS):
            b_add = QPushButton(f"ON: {sname.replace('AI Mod: ', '')}")
            b_add.setToolTip(sdesc)
            b_add.clicked.connect(lambda _=False, i=sid, n=sname: self._send_cmds([f"add_ideas {i}"], f"Enable {n}"))
            b_rem = QPushButton("OFF")
            b_rem.setMaximumWidth(60)
            b_rem.clicked.connect(lambda _=False, i=sid, n=sname: self._send_cmds([f"remove_ideas {i}"], f"Disable {n}"))
            row_w = QWidget()
            rw = QHBoxLayout(row_w)
            rw.setContentsMargins(0, 0, 0, 0)
            rw.setSpacing(4)
            rw.addWidget(b_add, 1)
            rw.addWidget(b_rem)
            sl.addWidget(row_w, idx // 2, idx % 2)
        grid.addWidget(sp_box, 3, 0, 1, 2)

        lay.addLayout(grid)
        lay.addStretch()
        scroll.setWidget(inner)
        return scroll

    def _build_nation_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)

        # Left: Diplomacy & Country Ops
        dip_box = QGroupBox("Diplomacy, Ideology & Tag Control")
        dl = QVBoxLayout(dip_box)

        dform = QFormLayout()
        self.dip_target_combo = QComboBox()
        for code, name in self._country_tags:
            self.dip_target_combo.addItem(f"{code} — {name}", code)
        dform.addRow("Target Country:", self.dip_target_combo)

        self.dip_ideo_combo = QComboBox()
        for code, label in [("democratic", "Democratic"), ("fascism", "Fascist"), ("communism", "Communist"), ("neutrality", "Non-Aligned")]:
            self.dip_ideo_combo.addItem(label, code)
        dform.addRow("Ideology:", self.dip_ideo_combo)
        dl.addLayout(dform)

        dgrid = QGridLayout()
        dip_ops = [
            ("Play As Country (tag)", lambda t: [f"tag {t}"]),
            ("Annex Country", lambda t: [f"annex {t}"]),
            ("Puppet Country", lambda t: [f"puppet {t}"]),
            ("White Peace With Target", lambda t: [f"whitepeace {t} {self._current_player_tag_or_arg(t)}"]),
            ("Add +100 Opinion", lambda t: [f"add_opinion {t}"]),
            ("Enable Yesman + nocb", lambda _t: ["ai_accept", "allowdiplo"]),
        ]
        for idx, (lbl, fn) in enumerate(dip_ops):
            b = QPushButton(lbl)
            if "Annex" in lbl:
                b.setObjectName("DangerBtn")
            b.clicked.connect(lambda _=False, f=fn, l=lbl: self._send_cmds(f(self.dip_target_combo.currentData()), l))
            dgrid.addWidget(b, idx // 2, idx % 2)
        dl.addLayout(dgrid)

        ideo_row = QHBoxLayout()
        b_set_ideo = QPushButton("Set Ruling Ideology")
        b_set_ideo.clicked.connect(
            lambda: self._send_cmds(
                [f"eval_effect set_politics = {{ ruling_party = {self.dip_ideo_combo.currentData()} elections_allowed = no }}"],
                "Set Ideology",
            )
        )
        b_boost_pop = QPushButton("+50% Party Popularity")
        b_boost_pop.clicked.connect(
            lambda: self._send_cmds(
                [f"add_party_popularity {self.dip_ideo_combo.currentData()} 50"],
                "Boost Popularity",
            )
        )
        ideo_row.addWidget(b_set_ideo)
        ideo_row.addWidget(b_boost_pop)
        dl.addLayout(ideo_row)

        spd_row = QHBoxLayout()
        spd_row.addWidget(QLabel("Game Speed (0-5):"))
        self.speed_spin = QSpinBox()
        self.speed_spin.setRange(0, 5)
        self.speed_spin.setValue(4)
        spd_row.addWidget(self.speed_spin)
        b_spd = QPushButton("Apply Speed")
        b_spd.clicked.connect(lambda: self._send_cmds([f"gamespeed {self.speed_spin.value()}"], "Game Speed"))
        spd_row.addWidget(b_spd)
        b_ai = QPushButton("Toggle AI On/Off")
        b_ai.clicked.connect(lambda: self._send_cmds(["ai"], "Toggle AI"))
        spd_row.addWidget(b_ai)
        dl.addLayout(spd_row)

        dl.addStretch()

        # Right: Custom Builders & Raw Console
        cust_box = QGroupBox("Custom Factories, Balance & Console Runner")
        cl = QVBoxLayout(cust_box)

        fform = QFormLayout()
        self.c_civ_spin = QSpinBox(); self.c_civ_spin.setRange(0, 20); self.c_civ_spin.setValue(5)
        self.c_mil_spin = QSpinBox(); self.c_mil_spin.setRange(0, 20); self.c_mil_spin.setValue(5)
        self.c_dock_spin = QSpinBox(); self.c_dock_spin.setRange(0, 15); self.c_dock_spin.setValue(3)
        self.c_scope_combo = QComboBox()
        self.c_scope_combo.addItem("Capital State", "capital")
        self.c_scope_combo.addItem("All Owned Controlled States", "empire")
        fform.addRow("Factory Scope:", self.c_scope_combo)
        fform.addRow("Civilian Factories:", self.c_civ_spin)
        fform.addRow("Military Factories:", self.c_mil_spin)
        fform.addRow("Dockyards (coastal):", self.c_dock_spin)
        cl.addLayout(fform)

        b_build = QPushButton("Build Custom Factories Now")
        b_build.setObjectName("PrimaryBtn")
        b_build.clicked.connect(
            lambda: self._send_cmds(
                self.bridge.preset_factories(
                    self.c_scope_combo.currentData(),
                    self.c_civ_spin.value(),
                    self.c_mil_spin.value(),
                    self.c_dock_spin.value(),
                ),
                "Custom Factories",
            )
        )
        cl.addWidget(b_build)

        rform = QFormLayout()
        self.c_cic_spin = QSpinBox(); self.c_cic_spin.setRange(0, 10000000); self.c_cic_spin.setValue(50000)
        self.c_pp_spin = QSpinBox(); self.c_pp_spin.setRange(0, 100000); self.c_pp_spin.setValue(2000)
        self.c_mp_spin = QSpinBox(); self.c_mp_spin.setRange(0, 100000000); self.c_mp_spin.setValue(5000000)
        self.c_ale_spin = QSpinBox(); self.c_ale_spin.setRange(100, 1000000); self.c_ale_spin.setValue(50000)
        rform.addRow("CIC Bank (Money):", self.c_cic_spin)
        rform.addRow("Political Power:", self.c_pp_spin)
        rform.addRow("Manpower:", self.c_mp_spin)
        rform.addRow("Latest Equip (ale):", self.c_ale_spin)
        cl.addLayout(rform)

        b_res = QPushButton("Apply Custom Balance & Weapons")
        b_res.clicked.connect(
            lambda: self._send_cmds(
                [
                    f"add_cic_bank {self.c_cic_spin.value()}",
                    f"pp {self.c_pp_spin.value()}",
                    f"manpower {self.c_mp_spin.value()}",
                    f"ale {self.c_ale_spin.value()}",
                ],
                "Custom Balance",
            )
        )
        cl.addWidget(b_res)

        cl.addWidget(QLabel("Raw Console Commands / `eval_effect` (one per line):"))
        self.raw_cmd_edit = QPlainTextEdit()
        self.raw_cmd_edit.setPlaceholderText("pp 1000\nadd_cic_bank 50000\nresearch all\nale 25000")
        cl.addWidget(self.raw_cmd_edit, 1)

        b_run_raw = QPushButton("Write & Execute Commands")
        b_run_raw.setObjectName("PrimaryBtn")
        b_run_raw.clicked.connect(
            lambda: self._send_cmds(
                [ln.strip() for ln in self.raw_cmd_edit.toPlainText().splitlines() if ln.strip()],
                "Custom Console Batch",
            )
        )
        cl.addWidget(b_run_raw)

        lay.addWidget(dip_box, 1)
        lay.addWidget(cust_box, 1)
        return w

    def _build_mod_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        top = QHBoxLayout()
        install_mod_btn = QPushButton("Install / Rebuild & Enable Companion Mod")
        install_mod_btn.setObjectName("PrimaryBtn")
        install_mod_btn.clicked.connect(self._install_companion_mod)
        top.addWidget(install_mod_btn)

        borderless_btn = QPushButton("Set Borderless Windowed (settings.txt)")
        borderless_btn.clicked.connect(self._set_borderless)
        top.addWidget(borderless_btn)

        fs_btn = QPushButton("Restore Fullscreen")
        fs_btn.clicked.connect(self._set_fullscreen)
        top.addWidget(fs_btn)

        debug_btn = QPushButton("Launch HOI4 (-debug_mode)")
        debug_btn.clicked.connect(lambda: self.launch_game(debug_mode=True))
        top.addWidget(debug_btn)

        ref_btn = QPushButton("Refresh")
        ref_btn.clicked.connect(self._refresh_files_and_backups)
        top.addWidget(ref_btn)
        top.addStretch()
        lay.addLayout(top)

        self.mod_info_lbl = QLabel("")
        self.mod_info_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        self.mod_info_lbl.setWordWrap(True)
        lay.addWidget(self.mod_info_lbl)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(QLabel("Editable HOI4 Mod / Run Files:"))
        self.files_list = QListWidget()
        self.files_list.itemClicked.connect(self._on_file_selected)
        ll.addWidget(self.files_list, 2)

        ll.addWidget(QLabel("Automatic Backups:"))
        self.backups_list = QListWidget()
        ll.addWidget(self.backups_list, 1)
        restore_btn = QPushButton("Restore Selected Backup")
        restore_btn.clicked.connect(self._restore_selected_backup)
        ll.addWidget(restore_btn)

        right = QWidget()
        rl = QVBoxLayout(right)
        self.file_header_lbl = QLabel("Select a file to inspect or edit:")
        rl.addWidget(self.file_header_lbl)
        self.file_editor = QPlainTextEdit()
        rl.addWidget(self.file_editor, 1)
        save_btn = QPushButton("Save Changes (Auto-Backup First)")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.clicked.connect(self._save_current_file)
        rl.addWidget(save_btn)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([340, 620])
        lay.addWidget(splitter, 1)

        self._refresh_files_and_backups()
        return w

    def _add_cmd_btn(self, grid: QGridLayout, row: int, col: int, label: str, cmds: List[str], toast: str) -> None:
        b = QPushButton(label)
        b.clicked.connect(lambda _=False, c=cmds, t=toast: self._send_cmds(c, t))
        grid.addWidget(b, row, col)

    def _add_effect_btn(self, grid: QGridLayout, row: int, col: int, label: str, effect_name: str) -> None:
        b = QPushButton(label)
        b.clicked.connect(lambda _=False, e=effect_name, l=label: self._run_companion_effect(e, l))
        grid.addWidget(b, row, col)

    def _current_player_tag_or_arg(self, fallback: str) -> str:
        t = str(self.tag_combo.currentData() or "").strip().upper()
        return t if t and t != fallback else ""

    def _run_companion_effect(self, effect_name: str, label: str) -> None:
        st = self.mod_mgr.status()
        if not st["installed"]:
            QMessageBox.information(
                self,
                "Companion Mod Needed",
                "Install & enable the Companion Mod first (under Companion Mod & Backups tab), then restart HOI4.",
            )
            return
        tag = str(self.tag_combo.currentData() or "").strip().upper()
        cmd = self.bridge.effect_cmd(effect_name, tag)
        self._send_cmds([cmd], label)

    def _do_super_start(self) -> None:
        st = self.mod_mgr.status()
        tag = str(self.tag_combo.currentData() or "").strip().upper()
        cmds = self.bridge.preset_super_start(tag=tag, use_companion_mod=st["installed"])
        self._send_cmds(cmds, "SUPER START Package")

    def _send_cmds(self, commands: List[str], label: str) -> None:
        auto_send = self.auto_send_cb.isChecked()
        res = self.bridge.execute_commands(
            commands,
            auto_send=auto_send,
            label=label,
            hide_cb=(self.hide if (auto_send and self.bridge.is_game_running()) else None),
        )
        msg = res.get("message") or res.get("error") or "Done."
        self.last_status_lbl.setText(f"[{label}] {msg[:90]}")
        self._append_chat(label, msg, "#4ade80" if res.get("ok") else "#fb7185", " | ".join(commands[:6]))
        if not res.get("ok"):
            QMessageBox.warning(self, "HOI4 Mod Menu", msg)

    def _copy_run_cmd(self) -> None:
        QApplication.clipboard().setText(self.bridge.RUN_CMD)
        self.last_status_lbl.setText(f"Copied `{self.bridge.RUN_CMD}` — press ` in HOI4 and paste.")

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(make_tray_icon(), self)
        menu = QMenu()
        act_show = QAction("Open HOI4 AI Mod Menu (Ins / Ctrl+Shift+M)", self)
        act_show.triggered.connect(self.toggle_overlay)
        act_quit = QAction("Quit HOI4 AI Mod Menu", self)
        act_quit.triggered.connect(QApplication.quit)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.toggle_overlay() if reason == QSystemTrayIcon.ActivationReason.Trigger else None
        )
        self.tray.setToolTip("HOI4 AI Mod Menu — Press Ins (Fn+Del) or Ctrl+Shift+M in game")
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

        auto_send = self.settings.value("auto_send", True, type=bool)
        self.auto_send_cb.setChecked(auto_send)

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
                self.agent.model = saved_model

        saved_tag = self.settings.value("target_tag", "", type=str)
        if saved_tag:
            idx = self.tag_combo.findData(saved_tag)
            if idx >= 0:
                self.tag_combo.setCurrentIndex(idx)

        directive = self.settings.value("ai_directive", "", type=str)
        if directive:
            self.ai_directive_in.setText(directive)

    def _on_ins_mode_changed(self, checked: bool) -> None:
        self.hotkey.only_when_game_or_menu = not checked
        self.settings.setValue("ins_anywhere", checked)

    def _on_model_changed(self) -> None:
        mid = self.model_combo.currentData()
        self.agent.model = mid
        self.settings.setValue("ai_model", mid)

    def _start_bind_custom_key(self) -> None:
        if self.hotkey.capturing_next_key:
            self.hotkey.capturing_next_key = False
            kc = self.hotkey.custom_keycode
            nm = self.settings.value("custom_hotkey_name", "", type=str)
            self.bind_key_btn.setText(f"Extra Key: {nm or kc}" if kc else "Bind Extra Key")
            return
        self.hotkey.capturing_next_key = True
        self.bind_key_btn.setText("Press Key... (Esc=Clear)")

    def _on_custom_key_captured(self, keycode: int, name: str) -> None:
        if name == "Escape":
            self.hotkey.custom_keycode = 0
            self.settings.setValue("custom_hotkey_code", 0)
            self.settings.setValue("custom_hotkey_name", "")
            self.bind_key_btn.setText("Bind Extra Key")
            self._append_chat("Hotkey", "Cleared extra custom key (Ins / Ctrl+Shift+M stay active).", "#94a3b8")
            return
        self.hotkey.custom_keycode = keycode
        self.settings.setValue("custom_hotkey_code", keycode)
        self.settings.setValue("custom_hotkey_name", name)
        self.bind_key_btn.setText(f"Extra Key: {name}")
        self._append_chat("Hotkey", f"Bound extra toggle key: {name} (keycode {keycode}).", "#4ade80")

    def show_centered(self) -> None:
        ensure_hoi4_not_fullscreen()
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        screen = QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + (geo.height() - self.height()) // 2)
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
        QTimer.singleShot(50, focus_hoi4_window)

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

    def launch_game(self, debug_mode: bool = False) -> None:
        if debug_mode:
            run_sh = self.files.game_dir / "run_hoi4"
            if run_sh.is_file():
                subprocess.Popen([str(run_sh), "-gdpr-compliant", "-debug_mode"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
        subprocess.Popen(["steam", "steam://rungameid/394360"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def refresh_status(self) -> None:
        running = find_hoi4_window_id() is not None
        if running:
            self.game_badge.setText("HOI4: RUNNING")
            self.game_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #14332a; color: #4ade80; font-weight: 700; font-size: 11px;")
        else:
            self.game_badge.setText("HOI4: OFFLINE (READY)")
            self.game_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #362814; color: #fbbf24; font-weight: 700; font-size: 11px;")

        mst = self.mod_mgr.status()
        if mst["installed"] and mst["enabled"]:
            self.mod_badge.setText("COMPANION MOD: ON")
            self.mod_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #14332a; color: #4ade80; font-weight: 700; font-size: 11px;")
        elif mst["installed"]:
            self.mod_badge.setText("COMPANION MOD: INSTALLED (DISABLED)")
            self.mod_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #362814; color: #fbbf24; font-weight: 700; font-size: 11px;")
        else:
            self.mod_badge.setText("COMPANION MOD: NOT INSTALLED")
            self.mod_badge.setStyleSheet("padding: 3px 9px; border-radius: 10px; background: #3a1922; color: #fb7185; font-weight: 700; font-size: 11px;")

        self.mod_info_lbl.setText(
            f"Mod dir: {mst['mod_dir']}  |  Supported: {mst['supported_version']}  |  "
            f"Run script: {self.files.run_script_path}"
        )

    def _append_chat(self, who: str, text: str, color: str = "#e2e8f0", extra: str = "") -> None:
        safe = html.escape(text).replace("\n", "<br>")
        extra_html = f"<div style='color:#94a3b8;font-size:11px;margin-top:4px;'>{html.escape(extra)}</div>" if extra else ""
        self.chat_view.append(
            f"<div style='margin:6px 0;padding:8px 10px;background:#1e2230;border-left:3px solid {color};border-radius:6px;'>"
            f"<b style='color:{color};'>{html.escape(who)}:</b> {safe}{extra_html}</div>"
        )

    def _clear_chat(self) -> None:
        self.agent.history.clear()
        self.chat_view.clear()

    def _run_chip(self, prompt_text: str) -> None:
        self.prompt_input.setText(prompt_text)
        self.send_ai_prompt()

    def _run_ai_recommend_apply(self) -> None:
        if self._ai_worker and self._ai_worker.isRunning():
            return
        tag = str(self.tag_combo.currentData() or "")
        directive = self.ai_directive_in.text().strip()
        self._append_chat(
            "AI Super Setup",
            f"Analyzing {tag or 'your nation'} and preparing recommended tech, weapons, balance, factories, resources & armies...",
            "#4ade80",
        )
        self.send_btn.setEnabled(False)
        self.ai_super_btn.setEnabled(False)
        self.ai_status_lbl.setText("Starting Gemini AI Super Setup...")
        self._ai_worker = AIWorker(
            self.agent,
            mode="recommend_apply",
            target_tag=tag,
            directive=directive,
            auto_send=self.auto_send_cb.isChecked(),
        )
        self._ai_worker.progress.connect(self.ai_status_lbl.setText)
        self._ai_worker.finished_result.connect(self._on_ai_finished)
        self._ai_worker.start()

    def send_ai_prompt(self) -> None:
        prompt = self.prompt_input.text().strip()
        if not prompt or (self._ai_worker and self._ai_worker.isRunning()):
            return
        self.prompt_input.clear()
        self._append_chat("You", prompt, "#7aa2f7")
        self.send_btn.setEnabled(False)
        self.ai_super_btn.setEnabled(False)
        self.ai_status_lbl.setText("Starting Gemini AI...")
        self._ai_worker = AIWorker(
            self.agent,
            prompt=prompt,
            mode="task",
            target_tag=str(self.tag_combo.currentData() or ""),
            auto_send=self.auto_send_cb.isChecked(),
        )
        self._ai_worker.progress.connect(self.ai_status_lbl.setText)
        self._ai_worker.finished_result.connect(self._on_ai_finished)
        self._ai_worker.start()

    def _on_ai_finished(self, res: AgentTurnResult) -> None:
        self.send_btn.setEnabled(True)
        self.ai_super_btn.setEnabled(True)
        self.ai_status_lbl.setText("")

        parts: List[str] = []
        if res.inspected:
            parts.append("Inspected: " + ", ".join(res.inspected))
        if res.commands:
            parts.append(f"Commands ({len(res.commands)}): " + "; ".join(res.commands[:8]))
        if res.bridge_message:
            parts.append(res.bridge_message)
        extra = " | ".join(parts)

        if res.ok:
            self._append_chat("Gemini AI", res.summary, "#7dcfff", extra)
            self.last_status_lbl.setText(res.bridge_message or res.summary[:80])
        else:
            msg = (res.summary + ("\nError: " + res.error if res.error else "")).strip()
            self._append_chat("AI Error", msg or res.error, "#fb7185", extra)

        self.undo_btn.setEnabled(len(self.agent.undo_stack) > 0)
        self._refresh_files_and_backups()
        self.refresh_status()

    def undo_last_action(self) -> None:
        res = self.agent.undo_last()
        if res.get("ok"):
            self._append_chat("Undo", res.get("summary", "Reverted."), "#4ade80")
        else:
            self._append_chat("Undo Failed", res.get("error", "Could not undo."), "#fb7185")
        self.undo_btn.setEnabled(len(self.agent.undo_stack) > 0)
        self._refresh_files_and_backups()

    def _install_companion_mod(self) -> None:
        res = self.mod_mgr.install(enable_in_launcher=True)
        self._refresh_files_and_backups()
        self.refresh_status()
        QMessageBox.information(
            self,
            "Companion Mod Installed",
            f"Installed & enabled HOI4 AI Mod Menu!\n\n"
            f"Path: {res['mod_dir']}\n"
            f"Supported Version: {res['supported_version']}\n"
            f"Techs Indexed: {res['tech_count']}\n"
            f"Weapons/Equipment Indexed: {res['equipment_count']}\n\n"
            f"Restart HOI4 (or launch via Steam/Paradox Launcher) to load the in-game Decisions & Spirits.",
        )

    def _set_borderless(self) -> None:
        res = self.files.set_borderless_windowed(True)
        if res.get("ok"):
            QMessageBox.information(self, "Borderless Windowed", "Updated settings.txt to borderless windowed mode. Restart HOI4 if open.")
        else:
            QMessageBox.warning(self, "settings.txt Not Found", res.get("error", "Failed."))
        self._refresh_files_and_backups()

    def _set_fullscreen(self) -> None:
        res = self.files.set_borderless_windowed(False)
        if res.get("ok"):
            QMessageBox.information(self, "Fullscreen Restored", "Updated settings.txt to fullscreen mode.")
        else:
            QMessageBox.warning(self, "settings.txt Not Found", res.get("error", "Failed."))
        self._refresh_files_and_backups()

    def _refresh_files_and_backups(self) -> None:
        self.files_list.clear()
        for rel in self.files.list_editable_files():
            self.files_list.addItem(rel)

        self.backups_list.clear()
        for b in self.files.list_backups():
            item = QListWidgetItem(f"{b['created']} — {b['rel_path']}")
            item.setData(Qt.ItemDataRole.UserRole, b["backup_path"])
            self.backups_list.addItem(item)

    def _on_file_selected(self, item: QListWidgetItem) -> None:
        rel = item.text()
        res = self.files.read_file(rel, max_chars=90000)
        if res.get("ok"):
            self._current_file_path = rel
            self.file_header_lbl.setText(f"Editing: {rel} ({res['size']} bytes)")
            self.file_editor.setPlainText(res["content"])

    def _save_current_file(self) -> None:
        if not self._current_file_path:
            return
        utf8_bom = self._current_file_path.endswith(".yml")
        res = self.files.write_file_full(self._current_file_path, self.file_editor.toPlainText(), utf8_bom=utf8_bom)
        if res.get("ok"):
            QMessageBox.information(self, "Saved", f"Saved {self._current_file_path} (backup created).")
            self._refresh_files_and_backups()
        else:
            QMessageBox.warning(self, "Error", res.get("error", "Failed to save"))

    def _restore_selected_backup(self) -> None:
        item = self.backups_list.currentItem()
        if not item:
            return
        bp = item.data(Qt.ItemDataRole.UserRole)
        res = self.files.restore_backup(bp)
        if res.get("ok"):
            QMessageBox.information(self, "Restored", f"Restored {res['restored']}")
            if self._current_file_path == res["restored"]:
                reread = self.files.read_file(self._current_file_path, max_chars=90000)
                if reread.get("ok"):
                    self.file_editor.setPlainText(reread["content"])
        else:
            QMessageBox.warning(self, "Error", res.get("error", "Restore failed"))
