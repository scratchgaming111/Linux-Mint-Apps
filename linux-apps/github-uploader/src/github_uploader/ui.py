"""PyQt6 desktop interface for GitHub Uploader."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import threading
from typing import Any, Callable

from PyQt6.QtCore import QObject, Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QDesktopServices, QDragEnterEvent, QDropEvent, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .config import ConfigManager, DEFAULT_PROJECTS_DIR, SavedRepo
from .git_engine import (
    EmailPrivacyError,
    RemoteRejectedError,
    UploadRequest,
    amend_unpushed_commits_author,
    build_preview_commands,
    execute_upload,
    sync_and_push_branch,
)
from .github_api import (
    GITHUB_TOKEN_NEW_URL,
    GitHubApiError,
    GitHubClient,
    RepoInfo,
    parse_github_link,
)
from .recommender import FolderSummary, inspect_folder, recommend_repo_setup
from .releases import sync_new_version_releases


class WorkerTask(QObject):
    """Generic background QObject task for non-blocking API and git calls."""

    finished = pyqtSignal(object)
    failed = pyqtSignal(str)
    failed_exc = pyqtSignal(object)
    log_line = pyqtSignal(str)

    def __init__(self, fn: Callable[[Callable[[str], None]], Any]) -> None:
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn(self.log_line.emit)
            self.finished.emit(result)
        except Exception as exc:
            self.failed_exc.emit(exc)
            self.failed.emit(str(exc))


class DropFolderListWidget(QListWidget):
    """QListWidget accepting dragged folder paths from the file manager."""

    folders_dropped = pyqtSignal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        paths: list[str] = []
        for url in event.mimeData().urls():
            local = url.toLocalFile()
            if local and Path(local).is_dir():
                paths.append(local)
        if paths:
            self.folders_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class MainWindow(QMainWindow):
    """Main desktop window for GitHub Uploader."""

    def __init__(self, config_manager: ConfigManager | None = None) -> None:
        super().__init__()
        self.cfg_mgr = config_manager or ConfigManager()
        self.cfg = self.cfg_mgr.config
        self._threads: list[tuple[QThread, WorkerTask]] = []
        self._closing: bool = False
        self._deferred_close: bool = False
        self._cancel_event: threading.Event | None = None
        self._oauth_stop_event: threading.Event | None = None
        self._account_repos: list[RepoInfo] = []
        self._current_recommendation: Any = None
        self._populating_tree = False

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.resize(1180, 820)
        self._apply_theme()
        self._build_ui()
        self._load_state_into_ui()

    def _apply_theme(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background-color: #161822;
                color: #e2e8f0;
            }
            QGroupBox {
                font-weight: 600;
                border: 1px solid #2d3348;
                border-radius: 8px;
                margin-top: 10px;
                padding-top: 12px;
                background-color: #1e2230;
                color: #f8fafc;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 6px;
                color: #7dcfff;
            }
            QTabWidget::pane {
                border: 1px solid #2d3348;
                border-radius: 6px;
                background-color: #161822;
            }
            QTabBar::tab {
                background-color: #12141c;
                color: #94a3b8;
                border: 1px solid #2d3348;
                border-bottom: none;
                padding: 7px 14px;
                margin-right: 2px;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
            }
            QTabBar::tab:selected {
                background-color: #1e2230;
                color: #7dcfff;
                font-weight: 600;
            }
            QTabBar::tab:hover:!selected {
                background-color: #1a1e2e;
                color: #e2e8f0;
            }
            QPushButton {
                padding: 6px 12px;
                border-radius: 6px;
                border: 1px solid #394260;
                background-color: #272d42;
                color: #e2e8f0;
                font-weight: 600;
            }
            QPushButton:hover { background-color: #313954; }
            QPushButton:disabled {
                background-color: #1c2030;
                color: #64748b;
                border-color: #262b3d;
            }
            QPushButton#primaryBtn {
                background-color: #16a34a;
                color: #ffffff;
                border: 1px solid #22c55e;
                font-weight: 600;
            }
            QPushButton#primaryBtn:hover { background-color: #15803d; }
            QPushButton#dangerBtn {
                color: #fecaca;
                border-color: #ef4444;
                background-color: #7f1d1d;
            }
            QPushButton#dangerBtn:hover { background-color: #991b1b; }
            QLineEdit, QComboBox, QPlainTextEdit, QListWidget, QTreeWidget, QTableWidget {
                border: 1px solid #333b54;
                border-radius: 6px;
                background-color: #141722;
                color: #f1f5f9;
                selection-background-color: #264f78;
                selection-color: #f8fafc;
            }
            QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
                border-color: #7aa2f7;
            }
            QHeaderView::section {
                background-color: #1a1e2e;
                color: #cbd5e1;
                border: none;
                border-bottom: 1px solid #2d3348;
                padding: 5px 8px;
                font-weight: 600;
            }
            QProgressBar {
                background-color: #141722;
                border: 1px solid #2d3348;
                border-radius: 5px;
                text-align: center;
                color: #e2e8f0;
            }
            QProgressBar::chunk {
                background-color: #38bdf8;
                border-radius: 4px;
            }
            QCheckBox, QRadioButton, QLabel {
                background-color: transparent;
                color: #e2e8f0;
            }
            QSplitter::handle { background-color: #2d3348; }
            QToolTip {
                background-color: #1e2230;
                color: #e2e8f0;
                border: 1px solid #394260;
            }
            """
        )

    def _build_ui(self) -> None:
        central = QWidget()
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(12, 10, 12, 10)
        root_layout.setSpacing(8)

        # Header bar
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_lbl = QLabel(f"<b>{__app_name__}</b>")
        title_lbl.setStyleSheet("font-size: 18px; color: #f8fafc;")
        subtitle_lbl = QLabel("Upload projects & folders to GitHub via Link, API Key, Login, or Smart Recommendations")
        subtitle_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        title_box.addWidget(title_lbl)
        title_box.addWidget(subtitle_lbl)
        header.addLayout(title_box, 1)

        self.auth_status_lbl = QLabel("Not Connected")
        self.auth_status_lbl.setStyleSheet(
            "padding: 4px 10px; border-radius: 12px; background: #272d42; color: #e2e8f0; border: 1px solid #394260; font-weight: 600;"
        )
        header.addWidget(self.auth_status_lbl)

        self.header_settings_btn = QPushButton("API Key / Login Settings")
        self.header_settings_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(2))
        header.addWidget(self.header_settings_btn)
        root_layout.addLayout(header)

        # Main Tabs
        self.tabs = QTabWidget()
        root_layout.addWidget(self.tabs, 1)

        self.tabs.addTab(self._build_upload_tab(), "Upload Workspace")
        self.tabs.addTab(self._build_repos_tab(), "Repositories")
        self.tabs.addTab(self._build_settings_tab(), "Auth & Settings")

        self.setCentralWidget(central)

    def _build_upload_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        splitter = QSplitter(Qt.Orientation.Vertical)
        layout.addWidget(splitter, 1)

        top_split = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(top_split)

        # Left Pane: Source Folders & Project Tree
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 4, 0)

        folders_group = QGroupBox("1. Source Folders (Drag & Drop supported)")
        fg_layout = QVBoxLayout(folders_group)
        self.source_list = DropFolderListWidget()
        self.source_list.setMaximumHeight(125)
        self.source_list.folders_dropped.connect(self._on_folders_dropped)
        fg_layout.addWidget(self.source_list)

        folder_btns = QHBoxLayout()
        self.add_folder_btn = QPushButton("Add Folder...")
        self.add_folder_btn.clicked.connect(self._on_add_folder)
        self.remove_folder_btn = QPushButton("Remove Selected")
        self.remove_folder_btn.setObjectName("dangerBtn")
        self.remove_folder_btn.clicked.connect(self._on_remove_selected_folder)
        self.restore_default_btn = QPushButton("Restore Default")
        self.restore_default_btn.setToolTip(f"Re-add {DEFAULT_PROJECTS_DIR}")
        self.restore_default_btn.clicked.connect(self._on_restore_default_folder)
        folder_btns.addWidget(self.add_folder_btn)
        folder_btns.addWidget(self.remove_folder_btn)
        folder_btns.addWidget(self.restore_default_btn)
        fg_layout.addLayout(folder_btns)
        left_layout.addWidget(folders_group)

        tree_group = QGroupBox("Projects & Subfolders to Upload")
        tg_layout = QVBoxLayout(tree_group)
        self.project_tree = QTreeWidget()
        self.project_tree.setHeaderLabels(["Folder / Project", "Info"])
        self.project_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.project_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.project_tree.itemChanged.connect(self._on_tree_item_changed)
        tg_layout.addWidget(self.project_tree, 1)

        tree_btns = QHBoxLayout()
        self.select_all_btn = QPushButton("Select All")
        self.select_all_btn.clicked.connect(lambda: self._set_all_tree_checks(Qt.CheckState.Checked))
        self.clear_sel_btn = QPushButton("Clear")
        self.clear_sel_btn.clicked.connect(lambda: self._set_all_tree_checks(Qt.CheckState.Unchecked))
        self.rescan_btn = QPushButton("Rescan")
        self.rescan_btn.clicked.connect(self._refresh_project_tree)
        tree_btns.addWidget(self.select_all_btn)
        tree_btns.addWidget(self.clear_sel_btn)
        tree_btns.addWidget(self.rescan_btn)
        tg_layout.addLayout(tree_btns)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Upload Mode:"))
        self.upload_mode_combo = QComboBox()
        self.upload_mode_combo.addItem("Auto (Direct 1 folder / Combined Staging multi)", "auto")
        self.upload_mode_combo.addItem("Direct In-Place (git init in folder)", "direct")
        self.upload_mode_combo.addItem("Combined Staging Repo (multi-folder)", "staging")
        self.upload_mode_combo.currentIndexChanged.connect(self._update_command_preview)
        mode_row.addWidget(self.upload_mode_combo, 1)
        tg_layout.addLayout(mode_row)
        left_layout.addWidget(tree_group, 1)

        top_split.addWidget(left_panel)

        # Right Pane: Target Repo & Git Setup
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(4, 0, 0, 0)

        target_group = QGroupBox("2. Target GitHub Repository")
        target_layout = QVBoxLayout(target_group)

        mode_radios = QHBoxLayout()
        self.radio_link = QRadioButton("GitHub Link / Provided Repo")
        self.radio_existing = QRadioButton("My GitHub Repos")
        self.radio_create = QRadioButton("Create New (Recommended)")
        self.radio_link.setChecked(True)
        for idx, rb in enumerate((self.radio_link, self.radio_existing, self.radio_create)):
            rb.toggled.connect(lambda checked, i=idx: self._on_target_mode_changed(i, checked))
            mode_radios.addWidget(rb)
        target_layout.addLayout(mode_radios)

        self.target_stack = QStackedWidget()
        self.target_stack.addWidget(self._build_link_target_page())
        self.target_stack.addWidget(self._build_existing_target_page())
        self.target_stack.addWidget(self._build_create_target_page())
        target_layout.addWidget(self.target_stack)
        right_layout.addWidget(target_group)

        setup_group = QGroupBox("3. Git Setup & Command Preview")
        setup_layout = QVBoxLayout(setup_group)

        form = QFormLayout()
        self.branch_edit = QLineEdit(self.cfg.default_branch)
        self.branch_edit.textChanged.connect(self._update_command_preview)
        self.commit_msg_edit = QLineEdit("first commit")
        self.commit_msg_edit.textChanged.connect(self._update_command_preview)

        branch_commit_row = QHBoxLayout()
        branch_commit_row.addWidget(QLabel("Branch:"))
        branch_commit_row.addWidget(self.branch_edit, 1)
        branch_commit_row.addWidget(QLabel("Commit:"))
        branch_commit_row.addWidget(self.commit_msg_edit, 2)
        setup_layout.addLayout(branch_commit_row)

        opts_row1 = QHBoxLayout()
        self.chk_readme = QCheckBox("Create README.md if missing")
        self.chk_readme.setChecked(self.cfg.auto_create_readme)
        self.chk_readme.toggled.connect(self._update_command_preview)
        self.chk_gitignore = QCheckBox("Apply .gitignore")
        self.chk_gitignore.setChecked(self.cfg.auto_apply_gitignore)
        self.chk_exclude_env = QCheckBox("Exclude .env & create ENV_SETUP.md")
        self.chk_exclude_env.setChecked(self.cfg.exclude_env_files)
        self.chk_exclude_env.setToolTip(
            "Ignore .env files during upload (without deleting local files) and generate ENV_SETUP.md with setup instructions."
        )
        opts_row1.addWidget(self.chk_readme)
        opts_row1.addWidget(self.chk_gitignore)
        opts_row1.addWidget(self.chk_exclude_env)
        opts_row1.addStretch(1)
        setup_layout.addLayout(opts_row1)

        opts_row2 = QHBoxLayout()
        self.chk_include_deb = QCheckBox("Include .deb packages")
        self.chk_include_deb.setChecked(self.cfg.include_deb_files)
        self.chk_pull_rebase = QCheckBox("Pull --rebase if remote exists")
        self.chk_mirror_local = QCheckBox("Match local deletions")
        self.chk_mirror_local.setToolTip(
            "When syncing with an existing remote branch, match your local folder exactly "
            "(deletes removed files/folders on GitHub while keeping commit history)."
        )
        self.chk_auto_releases = QCheckBox("Auto-upload new .deb versions to Releases")
        self.chk_auto_releases.setChecked(self.cfg.auto_upload_releases)
        self.chk_auto_releases.setToolTip(
            "Automatically create GitHub Releases and attach dist/*.deb packages for any new project versions."
        )
        opts_row2.addWidget(self.chk_include_deb)
        opts_row2.addWidget(self.chk_pull_rebase)
        opts_row2.addWidget(self.chk_mirror_local)
        opts_row2.addWidget(self.chk_auto_releases)
        opts_row2.addStretch(1)
        setup_layout.addLayout(opts_row2)

        cmd_header = QHBoxLayout()
        cmd_header.addWidget(QLabel("<b>Equivalent Git Commands:</b>"))
        cmd_header.addStretch(1)
        self.copy_cmds_btn = QPushButton("Copy Commands")
        self.copy_cmds_btn.clicked.connect(self._on_copy_commands)
        cmd_header.addWidget(self.copy_cmds_btn)
        setup_layout.addLayout(cmd_header)

        self.cmd_preview_edit = QPlainTextEdit()
        self.cmd_preview_edit.setReadOnly(True)
        self.cmd_preview_edit.setFont(QFont("Monospace", 9))
        self.cmd_preview_edit.setMaximumHeight(135)
        setup_layout.addWidget(self.cmd_preview_edit)
        setup_layout.addLayout(form)

        action_row = QHBoxLayout()
        self.dry_run_btn = QPushButton("Dry Run")
        self.dry_run_btn.clicked.connect(lambda: self._start_upload(dry_run=True))
        self.sync_releases_btn = QPushButton("Publish Releases")
        self.sync_releases_btn.setToolTip("Check dist/*.deb files and publish any new versions as GitHub Releases")
        self.sync_releases_btn.clicked.connect(self._on_publish_releases)
        self.upload_btn = QPushButton("Upload & Push to GitHub")
        self.upload_btn.setObjectName("primaryBtn")
        self.upload_btn.clicked.connect(lambda: self._start_upload(dry_run=False))
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._on_cancel_upload)
        action_row.addWidget(self.dry_run_btn)
        action_row.addWidget(self.sync_releases_btn)
        action_row.addWidget(self.upload_btn, 1)
        action_row.addWidget(self.cancel_btn)
        setup_layout.addLayout(action_row)

        right_layout.addWidget(setup_group, 1)
        top_split.addWidget(right_panel)
        top_split.setSizes([450, 680])

        # Bottom Console
        console_group = QGroupBox("Upload Progress & Log")
        cg_layout = QVBoxLayout(console_group)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        cg_layout.addWidget(self.progress_bar)

        self.log_console = QPlainTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setFont(QFont("Monospace", 9))
        cg_layout.addWidget(self.log_console)
        splitter.addWidget(console_group)
        splitter.setSizes([580, 190])

        return tab

    def _build_link_target_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)

        saved_row = QHBoxLayout()
        saved_row.addWidget(QLabel("Provided / Saved:"))
        self.saved_repo_combo = QComboBox()
        self.saved_repo_combo.currentIndexChanged.connect(self._on_saved_repo_selected)
        saved_row.addWidget(self.saved_repo_combo, 1)
        self.save_link_btn = QPushButton("Bookmark Link")
        self.save_link_btn.clicked.connect(self._on_bookmark_current_link)
        saved_row.addWidget(self.save_link_btn)
        layout.addLayout(saved_row)

        link_row = QHBoxLayout()
        link_row.addWidget(QLabel("GitHub Link:"))
        self.repo_link_edit = QLineEdit()
        self.repo_link_edit.setPlaceholderText("https://github.com/scratchgaming111/Linux-Mint-Apps.git")
        self.repo_link_edit.textChanged.connect(self._update_command_preview)
        link_row.addWidget(self.repo_link_edit, 1)
        self.inspect_link_btn = QPushButton("Check Link")
        self.inspect_link_btn.clicked.connect(self._on_inspect_link)
        link_row.addWidget(self.inspect_link_btn)
        layout.addLayout(link_row)

        self.link_status_lbl = QLabel("Paste a GitHub repository URL or pick a provided repository above.")
        self.link_status_lbl.setWordWrap(True)
        self.link_status_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(self.link_status_lbl)
        return page

    def _build_existing_target_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)

        top = QHBoxLayout()
        self.repo_filter_edit = QLineEdit()
        self.repo_filter_edit.setPlaceholderText("Filter your repositories...")
        self.repo_filter_edit.textChanged.connect(self._filter_account_repos_combo)
        top.addWidget(self.repo_filter_edit, 1)
        self.fetch_repos_btn = QPushButton("Fetch My Repos")
        self.fetch_repos_btn.clicked.connect(self._on_fetch_account_repos)
        top.addWidget(self.fetch_repos_btn)
        layout.addLayout(top)

        self.account_repo_combo = QComboBox()
        self.account_repo_combo.currentIndexChanged.connect(self._on_account_repo_picked)
        layout.addWidget(self.account_repo_combo)

        self.existing_repo_status = QLabel("Requires API Key or GitHub Login in Auth & Settings.")
        self.existing_repo_status.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(self.existing_repo_status)
        return page

    def _build_create_target_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)

        top_bar = QHBoxLayout()
        self.recommend_btn = QPushButton("Analyze Folders & Recommend Setup")
        self.recommend_btn.clicked.connect(self._on_run_recommendation)
        self.create_repo_btn = QPushButton("Create Repo on GitHub")
        self.create_repo_btn.setObjectName("primaryBtn")
        self.create_repo_btn.clicked.connect(self._on_create_github_repo)
        top_bar.addWidget(self.recommend_btn)
        top_bar.addWidget(self.create_repo_btn)
        layout.addLayout(top_bar)

        form = QFormLayout()
        self.new_repo_name_edit = QLineEdit("Linux-Mint-Apps")
        self.new_repo_name_edit.textChanged.connect(self._on_new_repo_name_changed)
        self.new_repo_desc_edit = QLineEdit()
        self.new_repo_desc_edit.setPlaceholderText("Description for the new GitHub repository")
        self.new_repo_vis_combo = QComboBox()
        self.new_repo_vis_combo.addItem("Public", False)
        self.new_repo_vis_combo.addItem("Private", True)
        self.new_repo_topics_edit = QLineEdit("linux-mint, debian, python")

        form.addRow("Repo Name:", self.new_repo_name_edit)
        form.addRow("Description:", self.new_repo_desc_edit)
        form.addRow("Visibility:", self.new_repo_vis_combo)
        form.addRow("Topics:", self.new_repo_topics_edit)
        layout.addLayout(form)

        self.recommend_notes = QPlainTextEdit()
        self.recommend_notes.setReadOnly(True)
        self.recommend_notes.setMaximumHeight(75)
        self.recommend_notes.setPlaceholderText("Click 'Analyze Folders & Recommend Setup' for tailored repository advice.")
        layout.addWidget(self.recommend_notes)
        return page

    def _build_repos_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        saved_group = QGroupBox("Provided & Saved Repositories")
        sg_layout = QVBoxLayout(saved_group)
        self.saved_repos_table = QTableWidget(0, 4)
        self.saved_repos_table.setHorizontalHeaderLabels(["Name", "Owner", "URL", "Notes"])
        self.saved_repos_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.saved_repos_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.saved_repos_table.cellDoubleClicked.connect(lambda _r, _c: self._on_use_saved_table_repo())
        sg_layout.addWidget(self.saved_repos_table)

        s_btns = QHBoxLayout()
        use_saved_btn = QPushButton("Use Selected in Upload Workspace")
        use_saved_btn.clicked.connect(self._on_use_saved_table_repo)
        open_saved_btn = QPushButton("Open in Browser")
        open_saved_btn.clicked.connect(self._on_open_saved_table_repo)
        del_saved_btn = QPushButton("Remove Selected")
        del_saved_btn.setObjectName("dangerBtn")
        del_saved_btn.clicked.connect(self._on_delete_saved_table_repo)
        s_btns.addWidget(use_saved_btn)
        s_btns.addWidget(open_saved_btn)
        s_btns.addWidget(del_saved_btn)
        s_btns.addStretch(1)
        sg_layout.addLayout(s_btns)
        layout.addWidget(saved_group)

        acct_group = QGroupBox("Your GitHub Account Repositories")
        ag_layout = QVBoxLayout(acct_group)
        self.acct_repos_table = QTableWidget(0, 4)
        self.acct_repos_table.setHorizontalHeaderLabels(["Full Name", "Visibility", "Branch", "Description"])
        self.acct_repos_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.acct_repos_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.acct_repos_table.cellDoubleClicked.connect(lambda _r, _c: self._on_use_acct_table_repo())
        ag_layout.addWidget(self.acct_repos_table)

        a_btns = QHBoxLayout()
        refresh_acct_btn = QPushButton("Refresh Account Repositories")
        refresh_acct_btn.clicked.connect(self._on_fetch_account_repos)
        use_acct_btn = QPushButton("Use Selected as Target")
        use_acct_btn.clicked.connect(self._on_use_acct_table_repo)
        open_acct_btn = QPushButton("Open in Browser")
        open_acct_btn.clicked.connect(self._on_open_acct_table_repo)
        a_btns.addWidget(refresh_acct_btn)
        a_btns.addWidget(use_acct_btn)
        a_btns.addWidget(open_acct_btn)
        a_btns.addStretch(1)
        ag_layout.addLayout(a_btns)
        layout.addWidget(acct_group)

        return tab

    def _build_settings_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        pat_group = QGroupBox("Option A: GitHub API Key / Personal Access Token (PAT)")
        pat_layout = QVBoxLayout(pat_group)
        pat_row = QHBoxLayout()
        self.token_edit = QLineEdit()
        self.token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_edit.setPlaceholderText("ghp_... or github_pat_...")
        pat_row.addWidget(self.token_edit, 1)

        self.show_token_chk = QCheckBox("Show")
        self.show_token_chk.toggled.connect(
            lambda show: self.token_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
            )
        )
        pat_row.addWidget(self.show_token_chk)
        pat_layout.addLayout(pat_row)

        pat_btns = QHBoxLayout()
        self.open_pat_url_btn = QPushButton("Generate Token on GitHub")
        self.open_pat_url_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl(GITHUB_TOKEN_NEW_URL))
        )
        self.verify_save_token_btn = QPushButton("Verify & Save Token")
        self.verify_save_token_btn.setObjectName("primaryBtn")
        self.verify_save_token_btn.clicked.connect(self._on_verify_save_token)
        self.clear_token_btn = QPushButton("Clear Token")
        self.clear_token_btn.setObjectName("dangerBtn")
        self.clear_token_btn.clicked.connect(self._on_clear_token)
        pat_btns.addWidget(self.open_pat_url_btn)
        pat_btns.addWidget(self.verify_save_token_btn)
        pat_btns.addWidget(self.clear_token_btn)
        pat_layout.addLayout(pat_btns)

        self.token_storage_lbl = QLabel("")
        self.token_storage_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        pat_layout.addWidget(self.token_storage_lbl)
        layout.addWidget(pat_group)

        oauth_group = QGroupBox("Option B: GitHub Browser Login (OAuth Device Flow)")
        oauth_layout = QVBoxLayout(oauth_group)
        oauth_form = QHBoxLayout()
        oauth_form.addWidget(QLabel("OAuth Client ID:"))
        self.oauth_client_edit = QLineEdit(self.cfg.oauth_client_id)
        self.oauth_client_edit.setPlaceholderText("GitHub OAuth App Client ID (e.g. Ov23li...)")
        oauth_form.addWidget(self.oauth_client_edit, 1)
        self.oauth_login_btn = QPushButton("Login with Browser Code")
        self.oauth_login_btn.clicked.connect(self._on_start_oauth_device_flow)
        oauth_form.addWidget(self.oauth_login_btn)
        oauth_layout.addLayout(oauth_form)

        self.oauth_status_lbl = QLabel("Enter a GitHub OAuth App Client ID to sign in via github.com/login/device.")
        self.oauth_status_lbl.setWordWrap(True)
        self.oauth_status_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        oauth_layout.addWidget(self.oauth_status_lbl)
        layout.addWidget(oauth_group)

        sys_group = QGroupBox("Option C: Git Identity & System Credentials")
        sys_layout = QFormLayout(sys_group)
        self.git_name_edit = QLineEdit(self.cfg.git_user_name)
        self.git_email_edit = QLineEdit(self.cfg.git_user_email)
        email_row = QHBoxLayout()
        email_row.addWidget(self.git_email_edit, 1)
        self.use_noreply_btn = QPushButton("Use GitHub Noreply")
        self.use_noreply_btn.setToolTip("Use your private GitHub noreply email to prevent GH007 push rejections")
        self.use_noreply_btn.clicked.connect(self._on_use_noreply_email)
        email_row.addWidget(self.use_noreply_btn)

        self.default_dir_edit = QLineEdit(self.cfg.default_folder)
        self.use_system_git_chk = QCheckBox("Prefer system git/SSH credentials (do not require API token to push)")
        self.use_system_git_chk.setChecked(self.cfg.auth_mode == "system_git")

        sys_layout.addRow("git user.name:", self.git_name_edit)
        sys_layout.addRow("git user.email:", email_row)
        sys_layout.addRow("Default Projects Dir:", self.default_dir_edit)
        sys_layout.addRow("", self.use_system_git_chk)

        self.sys_cred_lbl = QLabel(self._detect_system_git_summary())
        self.sys_cred_lbl.setWordWrap(True)
        self.sys_cred_lbl.setStyleSheet("color: #94a3b8; font-size: 12px;")
        sys_layout.addRow("Detected System:", self.sys_cred_lbl)

        save_settings_btn = QPushButton("Save Settings")
        save_settings_btn.setObjectName("primaryBtn")
        save_settings_btn.clicked.connect(self._on_save_settings)
        sys_layout.addRow("", save_settings_btn)
        layout.addWidget(sys_group)
        layout.addStretch(1)

        return tab

    def _detect_system_git_summary(self) -> str:
        ssh_dir = Path.home() / ".ssh"
        pub_keys = list(ssh_dir.glob("*.pub")) if ssh_dir.is_dir() else []
        gh_installed = shutil.which("gh") is not None
        parts = [
            f"SSH public keys: {len(pub_keys)}" if pub_keys else "SSH public keys: none",
            "gh CLI: installed" if gh_installed else "gh CLI: not installed",
        ]
        try:
            gname = subprocess.check_output(["git", "config", "--global", "user.name"], text=True).strip()
            if gname:
                parts.append(f"global git user: {gname}")
        except Exception:
            pass
        return " | ".join(parts)

    def _load_state_into_ui(self) -> None:
        self._refresh_source_list()
        self._refresh_project_tree()
        self._refresh_saved_repos_widgets()
        self.repo_link_edit.setText(self.cfg.selected_repo_url)
        token, source = self.cfg_mgr.resolve_token()
        if token:
            self.token_edit.setText(token)
        storage_mode = "System Keyring (libsecret)" if self.cfg_mgr.secrets.keyring_available else "Local config (0600)"
        if source in ("env:GITHUB_TOKEN", "env-manager:GITHUB_TOKEN"):
            self.token_storage_lbl.setText(f"Active token source: {source} (fallback backend: {storage_mode})")
        else:
            self.token_storage_lbl.setText(f"Token storage backend: {storage_mode} (also reads GITHUB_TOKEN from env / Env Manager)")
        self._update_auth_badge()
        self._update_command_preview()

    def _update_auth_badge(self) -> None:
        token = self.cfg_mgr.get_token()
        if token and self.cfg.github_username:
            self.auth_status_lbl.setText(f"Connected: @{self.cfg.github_username}")
            self.auth_status_lbl.setStyleSheet(
                "padding: 4px 10px; border-radius: 12px; background: #14332a; color: #4ade80; border: 1px solid #22c55e; font-weight: 600;"
            )
        elif token:
            self.auth_status_lbl.setText("API Key Saved")
            self.auth_status_lbl.setStyleSheet(
                "padding: 4px 10px; border-radius: 12px; background: #172a45; color: #7dcfff; border: 1px solid #3b82f6; font-weight: 600;"
            )
        elif self.cfg.auth_mode == "system_git":
            self.auth_status_lbl.setText("System Git / SSH Mode")
            self.auth_status_lbl.setStyleSheet(
                "padding: 4px 10px; border-radius: 12px; background: #362814; color: #fbbf24; border: 1px solid #f59e0b; font-weight: 600;"
            )
        else:
            self.auth_status_lbl.setText("Link Only (No API Key)")
            self.auth_status_lbl.setStyleSheet(
                "padding: 4px 10px; border-radius: 12px; background: #272d42; color: #e2e8f0; border: 1px solid #394260; font-weight: 600;"
            )

    def _refresh_source_list(self) -> None:
        self.source_list.clear()
        default_dir = self.cfg.default_folder or DEFAULT_PROJECTS_DIR
        for folder in self.cfg.source_folders:
            tag = " [Default]" if folder == default_dir else ""
            exists_tag = "" if Path(folder).is_dir() else " [Missing]"
            item = QListWidgetItem(f"{folder}{tag}{exists_tag}")
            item.setData(Qt.ItemDataRole.UserRole, folder)
            self.source_list.addItem(item)
        self.restore_default_btn.setEnabled(default_dir not in self.cfg.source_folders)

    def _refresh_project_tree(self) -> None:
        self._populating_tree = True
        self._current_recommendation = None
        self.project_tree.clear()
        for folder_str in self.cfg.source_folders:
            root_path = Path(folder_str)
            summary: FolderSummary = inspect_folder(root_path, scan_children=True)
            badges: list[str] = []
            if summary.has_git:
                badges.append(".git")
            if summary.has_deb_packaging or summary.has_deb_files:
                badges.append(".deb")
            if summary.subprojects:
                badges.append(f"{len(summary.subprojects)} apps")
            elif summary.file_count:
                badges.append(f"{summary.file_count} files")

            root_item = QTreeWidgetItem([folder_str, ", ".join(badges) or ("missing" if not root_path.is_dir() else "empty")])
            root_item.setData(0, Qt.ItemDataRole.UserRole, str(root_path))
            root_item.setFlags(root_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            root_item.setCheckState(0, Qt.CheckState.Checked if root_path.is_dir() else Qt.CheckState.Unchecked)

            for sub in summary.subprojects:
                sub_badges = []
                if sub.has_deb_packaging:
                    sub_badges.append("deb")
                if sub.languages:
                    sub_badges.append("/".join(sub.languages[:2]))
                if sub.has_git:
                    sub_badges.append(".git")
                child = QTreeWidgetItem([sub.name, ", ".join(sub_badges)])
                child.setData(0, Qt.ItemDataRole.UserRole, str(sub.path))
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child.setCheckState(0, Qt.CheckState.Checked)
                root_item.addChild(child)

            self.project_tree.addTopLevelItem(root_item)
            root_item.setExpanded(True)

        self._populating_tree = False
        self._update_command_preview()

    def _on_tree_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._populating_tree or column != 0:
            return
        self._current_recommendation = None
        self._populating_tree = True
        state = item.checkState(0)
        if item.parent() is None:
            for i in range(item.childCount()):
                item.child(i).setCheckState(0, state)
        else:
            parent = item.parent()
            checked_children = sum(
                1 for i in range(parent.childCount()) if parent.child(i).checkState(0) == Qt.CheckState.Checked
            )
            if checked_children == parent.childCount():
                parent.setCheckState(0, Qt.CheckState.Checked)
            elif checked_children == 0:
                parent.setCheckState(0, Qt.CheckState.Unchecked)
            else:
                parent.setCheckState(0, Qt.CheckState.PartiallyChecked)
        self._populating_tree = False
        self._update_command_preview()

    def _set_all_tree_checks(self, state: Qt.CheckState) -> None:
        self._current_recommendation = None
        self._populating_tree = True
        for i in range(self.project_tree.topLevelItemCount()):
            top = self.project_tree.topLevelItem(i)
            top.setCheckState(0, state)
            for j in range(top.childCount()):
                top.child(j).setCheckState(0, state)
        self._populating_tree = False
        self._update_command_preview()

    def get_selected_upload_paths(self) -> list[Path]:
        """Return the concrete folders currently checked in the project tree."""
        selected: list[Path] = []
        for i in range(self.project_tree.topLevelItemCount()):
            top = self.project_tree.topLevelItem(i)
            top_path = Path(str(top.data(0, Qt.ItemDataRole.UserRole)))
            if top.childCount() == 0:
                if top.checkState(0) == Qt.CheckState.Checked:
                    selected.append(top_path)
            else:
                if top.checkState(0) == Qt.CheckState.Checked:
                    selected.append(top_path)
                else:
                    for j in range(top.childCount()):
                        child = top.child(j)
                        if child.checkState(0) == Qt.CheckState.Checked:
                            selected.append(Path(str(child.data(0, Qt.ItemDataRole.UserRole))))
        return selected

    def _on_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Folder to Include", str(Path.home()))
        if folder:
            if self.cfg_mgr.add_source_folder(folder):
                self._refresh_source_list()
                self._refresh_project_tree()
                self._append_log(f"Added source folder: {folder}")

    def _on_folders_dropped(self, paths: list[str]) -> None:
        added = 0
        for p in paths:
            if self.cfg_mgr.add_source_folder(p):
                added += 1
        if added:
            self._refresh_source_list()
            self._refresh_project_tree()
            self._append_log(f"Added {added} dropped folder(s).")

    def _on_remove_selected_folder(self) -> None:
        items = self.source_list.selectedItems()
        if not items:
            return
        for item in items:
            raw_folder = item.data(Qt.ItemDataRole.UserRole)
            if not raw_folder:
                continue
            folder = str(raw_folder)
            if self.cfg_mgr.remove_source_folder(folder):
                self._append_log(f"Removed source folder: {folder}")
        self._refresh_source_list()
        self._refresh_project_tree()

    def _on_restore_default_folder(self) -> None:
        if self.cfg_mgr.restore_default_folder():
            self._refresh_source_list()
            self._refresh_project_tree()
            self._append_log(f"Restored default folder: {self.cfg.default_folder}")

    def _refresh_saved_repos_widgets(self) -> None:
        self.saved_repo_combo.blockSignals(True)
        self.saved_repo_combo.clear()
        self.saved_repo_combo.addItem("-- Select Provided / Saved Repo --", "")
        for repo in self.cfg.saved_repos:
            label = f"{repo.name or repo.url} ({repo.url})"
            self.saved_repo_combo.addItem(label, repo.url)
        self.saved_repo_combo.blockSignals(False)

        self.saved_repos_table.setRowCount(0)
        for row_idx, repo in enumerate(self.cfg.saved_repos):
            self.saved_repos_table.insertRow(row_idx)
            self.saved_repos_table.setItem(row_idx, 0, QTableWidgetItem(repo.name))
            self.saved_repos_table.setItem(row_idx, 1, QTableWidgetItem(repo.owner))
            self.saved_repos_table.setItem(row_idx, 2, QTableWidgetItem(repo.url))
            self.saved_repos_table.setItem(row_idx, 3, QTableWidgetItem(repo.notes))

    def _on_saved_repo_selected(self, idx: int) -> None:
        url = self.saved_repo_combo.itemData(idx)
        if url:
            self.repo_link_edit.setText(str(url))

    def _on_bookmark_current_link(self) -> None:
        raw = self.repo_link_edit.text().strip()
        try:
            parsed = parse_github_link(raw)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Link", str(exc))
            return
        self.cfg_mgr.add_saved_repo(
            SavedRepo(name=parsed.repo, owner=parsed.owner, url=parsed.https_url, notes="Saved by user")
        )
        self._refresh_saved_repos_widgets()
        self._append_log(f"Bookmarked repository: {parsed.https_url}")

    def _on_target_mode_changed(self, index: int, checked: bool) -> None:
        if not checked:
            return
        self.target_stack.setCurrentIndex(index)
        if index == 2 and self._current_recommendation is None:
            self._on_run_recommendation()
        self._update_command_preview()

    def _on_new_repo_name_changed(self, _text: str) -> None:
        self._update_command_preview()

    def _current_target_url(self) -> str:
        idx = self.target_stack.currentIndex()
        if idx == 0:
            return self.repo_link_edit.text().strip()
        if idx == 1:
            data = self.account_repo_combo.currentData()
            return str(data or self.repo_link_edit.text().strip())
        name = self.new_repo_name_edit.text().strip() or "Linux-Mint-Apps"
        owner = self.cfg.github_username.strip() or "OWNER"
        return f"https://github.com/{owner}/{name}.git"

    def _update_command_preview(self) -> None:
        paths = self.get_selected_upload_paths()
        target_url = self._current_target_url()
        req = UploadRequest(
            selected_folders=paths,
            remote_url=target_url,
            repo_name=self.new_repo_name_edit.text().strip() if self.target_stack.currentIndex() == 2 else "",
            branch=self.branch_edit.text().strip() or "main",
            commit_message=self.commit_msg_edit.text().strip() or "first commit",
            mode=str(self.upload_mode_combo.currentData() or "auto"),
            create_readme=self.chk_readme.isChecked(),
            apply_gitignore=self.chk_gitignore.isChecked(),
            exclude_env_files=self.chk_exclude_env.isChecked(),
            generate_env_guide=self.chk_exclude_env.isChecked(),
        )
        cmds = build_preview_commands(req)
        self.cmd_preview_edit.setPlainText("\n".join(cmds))

    def _on_copy_commands(self) -> None:
        QApplication.clipboard().setText(self.cmd_preview_edit.toPlainText())
        self._append_log("Copied equivalent git commands to clipboard.")

    def _run_background(
        self,
        fn: Callable[[Callable[[str], None]], Any],
        on_done: Callable[[Any], None],
        on_fail: Callable[[str], None] | None = None,
        on_fail_exc: Callable[[Exception], None] | None = None,
    ) -> None:
        if self._closing:
            return
        thread = QThread(self)
        worker = WorkerTask(fn)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log_line.connect(self._append_log)

        def on_worker_done(result: Any) -> None:
            thread.quit()
            if self._closing:
                return
            on_done(result)

        def on_worker_fail_exc(exc: Exception) -> None:
            thread.quit()
            if self._closing:
                return
            if on_fail_exc:
                on_fail_exc(exc)
            elif on_fail:
                on_fail(str(exc))
            else:
                self._append_log(f"ERROR: {exc}")
                QMessageBox.critical(self, "Error", str(exc))

        def on_thread_finished() -> None:
            self._threads = [(t, w) for t, w in self._threads if t is not thread]
            worker.deleteLater()
            thread.deleteLater()
            if self._deferred_close and not self._threads:
                QTimer.singleShot(0, self._finish_deferred_close)

        worker.finished.connect(on_worker_done)
        worker.failed_exc.connect(on_worker_fail_exc)
        thread.finished.connect(on_thread_finished)
        self._threads.append((thread, worker))
        thread.start()

    def _finish_deferred_close(self) -> None:
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Cancel active background tasks and wait for QThreads before destroying window."""
        self._closing = True
        if self._cancel_event:
            self._cancel_event.set()
        if self._oauth_stop_event:
            self._oauth_stop_event.set()

        for thread, _worker in list(self._threads):
            if thread.isRunning():
                thread.quit()
                thread.wait(300)

        if any(thread.isRunning() for thread, _worker in self._threads):
            # Hide immediately and defer final destruction until the active OS thread finishes,
            # preventing Qt's fatal "QThread: Destroyed while thread is still running" abort.
            self._deferred_close = True
            self.hide()
            event.ignore()
            return

        self._deferred_close = False
        self._threads.clear()
        super().closeEvent(event)

    def _on_inspect_link(self) -> None:
        raw = self.repo_link_edit.text().strip()
        try:
            parsed = parse_github_link(raw)
        except ValueError as exc:
            self.link_status_lbl.setText(str(exc))
            return
        self.link_status_lbl.setText(f"Checking {parsed.full_name} on GitHub...")
        token = self.cfg_mgr.get_token()

        def task(_log: Callable[[str], None]) -> RepoInfo | None:
            client = GitHubClient(token=token)
            return client.inspect_repository(parsed.owner, parsed.repo)

        def done(info: RepoInfo | None) -> None:
            if info is None:
                self.link_status_lbl.setText(
                    f"Repository {parsed.full_name} not found (404) or private without token. "
                    "You can create it under 'Create New (Recommended)'."
                )
            else:
                state = "empty" if info.is_empty else f"branch: {info.default_branch}"
                vis = "Private" if info.private else "Public"
                self.link_status_lbl.setText(f"Found {info.full_name} ({vis}, {state}) — ready to push.")
                if not info.is_empty:
                    self.branch_edit.setText(info.default_branch)

        self._run_background(task, done, lambda e: self.link_status_lbl.setText(f"Check failed: {e}"))

    def _on_fetch_account_repos(self) -> None:
        token = self.cfg_mgr.get_token()
        if not token:
            QMessageBox.information(self, "API Key Needed", "Add an API Key or login under Auth & Settings first.")
            self.tabs.setCurrentIndex(2)
            return
        self.existing_repo_status.setText("Fetching repositories...")

        def task(_log: Callable[[str], None]) -> list[RepoInfo]:
            return GitHubClient(token=token).list_repositories()

        def done(repos: list[RepoInfo]) -> None:
            self._account_repos = repos
            self._filter_account_repos_combo()
            self._populate_account_repos_table()
            self.existing_repo_status.setText(f"Loaded {len(repos)} repository(ies).")

        self._run_background(task, done)

    def _filter_account_repos_combo(self) -> None:
        needle = self.repo_filter_edit.text().strip().lower()
        self.account_repo_combo.blockSignals(True)
        self.account_repo_combo.clear()
        for repo in self._account_repos:
            if needle and needle not in repo.full_name.lower() and needle not in repo.description.lower():
                continue
            vis = "Private" if repo.private else "Public"
            self.account_repo_combo.addItem(f"{repo.full_name} [{vis}]", repo.clone_url)
        self.account_repo_combo.blockSignals(False)
        if self.target_stack.currentIndex() == 1:
            self._update_command_preview()

    def _populate_account_repos_table(self) -> None:
        self.acct_repos_table.setRowCount(0)
        for row_idx, repo in enumerate(self._account_repos):
            self.acct_repos_table.insertRow(row_idx)
            self.acct_repos_table.setItem(row_idx, 0, QTableWidgetItem(repo.full_name))
            self.acct_repos_table.setItem(row_idx, 1, QTableWidgetItem("Private" if repo.private else "Public"))
            self.acct_repos_table.setItem(row_idx, 2, QTableWidgetItem(repo.default_branch))
            self.acct_repos_table.setItem(row_idx, 3, QTableWidgetItem(repo.description))

    def _on_account_repo_picked(self, _idx: int) -> None:
        url = self.account_repo_combo.currentData()
        if url:
            self.repo_link_edit.setText(str(url))
            self._update_command_preview()

    def _on_run_recommendation(self) -> None:
        paths = self.get_selected_upload_paths()
        rec = recommend_repo_setup(paths, include_deb_files=self.chk_include_deb.isChecked())
        self._current_recommendation = rec
        self.new_repo_name_edit.setText(rec.repo_name)
        self.new_repo_desc_edit.setText(rec.description)
        self.new_repo_vis_combo.setCurrentIndex(1 if rec.private else 0)
        self.new_repo_topics_edit.setText(", ".join(rec.topics))
        self.branch_edit.setText(rec.branch)

        notes = list(rec.rationale)
        for warn in rec.warnings:
            notes.append(f"WARNING: {warn}")
        self.recommend_notes.setPlainText("\n".join(notes))
        self._update_command_preview()

    def _on_create_github_repo(self) -> None:
        token = self.cfg_mgr.get_token()
        if not token:
            QMessageBox.warning(self, "Authentication Required", "Save a GitHub API Key or login first under Auth & Settings.")
            self.tabs.setCurrentIndex(2)
            return
        name = self.new_repo_name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Repo Name Required", "Enter a repository name.")
            return
        desc = self.new_repo_desc_edit.text().strip()
        private = bool(self.new_repo_vis_combo.currentData())
        topics = [t.strip() for t in self.new_repo_topics_edit.text().split(",") if t.strip()]

        self.create_repo_btn.setEnabled(False)

        def task(_log: Callable[[str], None]) -> RepoInfo:
            return GitHubClient(token=token).create_repository(
                name, description=desc, private=private, auto_init=False, topics=topics
            )

        def done(info: RepoInfo) -> None:
            self.create_repo_btn.setEnabled(True)
            self.cfg_mgr.add_saved_repo(
                SavedRepo(name=info.name, owner=info.owner, url=info.clone_url, notes=info.description)
            )
            self.cfg_mgr.config.selected_repo_url = info.clone_url
            self.cfg_mgr.save()
            self._refresh_saved_repos_widgets()
            self.repo_link_edit.setText(info.clone_url)
            self.radio_link.setChecked(True)
            self.link_status_lbl.setText(f"Created {info.full_name} on GitHub! Ready to push.")
            self._append_log(f"Created GitHub repository: {info.html_url}")

        def fail(err: str) -> None:
            self.create_repo_btn.setEnabled(True)
            self._append_log(f"Create repository failed: {err}")
            QMessageBox.critical(self, "Create Repository Failed", err)

        self._run_background(task, done, fail)

    def _start_upload(self, *, dry_run: bool) -> None:
        paths = self.get_selected_upload_paths()
        if not paths:
            QMessageBox.warning(self, "No Folders Selected", "Select at least one project or folder to upload.")
            return

        target_url = self._current_target_url()
        if not target_url or "OWNER/" in target_url:
            if self.target_stack.currentIndex() == 2:
                QMessageBox.warning(
                    self,
                    "Create or Authenticate First",
                    "Click 'Create Repo on GitHub' (with an API Key) or switch to 'GitHub Link' to enter a repository URL.",
                )
            else:
                QMessageBox.warning(self, "Target Link Required", "Enter or select a GitHub repository URL.")
            return

        rec = self._current_recommendation or recommend_repo_setup(
            paths, include_deb_files=self.chk_include_deb.isChecked()
        )
        token = "" if self.cfg.auth_mode == "system_git" else self.cfg_mgr.get_token()

        request = UploadRequest(
            selected_folders=paths,
            remote_url=target_url,
            repo_name=rec.repo_name,
            branch=self.branch_edit.text().strip() or "main",
            commit_message=self.commit_msg_edit.text().strip() or "first commit",
            mode=str(self.upload_mode_combo.currentData() or "auto"),
            create_readme=self.chk_readme.isChecked(),
            readme_content=rec.readme_content,
            apply_gitignore=self.chk_gitignore.isChecked(),
            gitignore_content=rec.gitignore_content,
            git_user_name=self.git_name_edit.text().strip(),
            git_user_email=self.git_email_edit.text().strip(),
            github_username=self.cfg.github_username,
            token=token,
            pull_if_remote_exists=self.chk_pull_rebase.isChecked() or self.chk_mirror_local.isChecked(),
            sync_mode="mirror" if self.chk_mirror_local.isChecked() else "preserve",
            dry_run=dry_run,
            exclude_env_files=self.chk_exclude_env.isChecked(),
            generate_env_guide=self.chk_exclude_env.isChecked(),
        )

        self.cfg.selected_repo_url = target_url
        self.cfg.include_deb_files = self.chk_include_deb.isChecked()
        self.cfg.auto_create_readme = self.chk_readme.isChecked()
        self.cfg.auto_apply_gitignore = self.chk_gitignore.isChecked()
        self.cfg.exclude_env_files = self.chk_exclude_env.isChecked()
        self.cfg.auto_upload_releases = self.chk_auto_releases.isChecked()
        self.cfg_mgr.save()

        self._cancel_event = threading.Event()
        self.upload_btn.setEnabled(False)
        self.dry_run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress_bar.setRange(0, 0)
        self._append_log("=" * 50)

        def task(emit: Callable[[str], None]) -> Any:
            result = execute_upload(request, log=emit, cancel_event=self._cancel_event)
            if result.success and not dry_run and token and self.chk_auto_releases.isChecked():
                try:
                    parsed = parse_github_link(target_url)
                    emit("Checking for new project .deb versions to publish as GitHub Releases...")
                    rel_summary = sync_new_version_releases(
                        GitHubClient(token=token),
                        parsed.owner,
                        parsed.repo,
                        paths,
                        target_branch=request.branch,
                        log=emit,
                    )
                    if rel_summary.created_releases or rel_summary.uploaded_assets:
                        result.message += f"\n{rel_summary.format_summary()}"
                except ValueError:
                    pass
            return result

        self._run_upload_task(task, branch=request.branch, dry_run=dry_run)

    def _on_publish_releases(self) -> None:
        paths = self.get_selected_upload_paths()
        if not paths:
            QMessageBox.warning(self, "No Folders Selected", "Select at least one project or folder to scan.")
            return
        token = self.cfg_mgr.get_token()
        if not token:
            QMessageBox.warning(
                self,
                "GITHUB_TOKEN Needed",
                "Set GITHUB_TOKEN in Env Manager or Auth & Settings before publishing GitHub Releases.",
            )
            return
        target_url = self._current_target_url()
        try:
            parsed = parse_github_link(target_url)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Target Link", str(exc))
            return

        branch = self.branch_edit.text().strip() or "main"
        self.sync_releases_btn.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self._append_log(f"Scanning {len(paths)} folder(s) for new .deb releases -> {parsed.full_name}...")

        def task(emit: Callable[[str], None]) -> Any:
            return sync_new_version_releases(
                GitHubClient(token=token),
                parsed.owner,
                parsed.repo,
                paths,
                target_branch=branch,
                log=emit,
            )

        def done(summary: Any) -> None:
            self.sync_releases_btn.setEnabled(True)
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            msg = summary.format_summary()
            self._append_log(msg)
            QMessageBox.information(self, "Releases Sync Complete", msg)

        def fail(err: str) -> None:
            self.sync_releases_btn.setEnabled(True)
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self._append_log(f"Releases sync failed: {err}")
            QMessageBox.critical(self, "Releases Sync Failed", err)

        self._run_background(task, done, fail)

    def _run_upload_task(
        self,
        task: Callable[[Callable[[str], None]], Any],
        *,
        branch: str,
        dry_run: bool = False,
    ) -> None:
        def done(result: Any) -> None:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self.upload_btn.setEnabled(True)
            self.dry_run_btn.setEnabled(True)
            self.cancel_btn.setEnabled(False)
            self._append_log(result.message)
            if not dry_run:
                target_url = self._current_target_url()
                try:
                    web_url = parse_github_link(target_url).web_url
                except ValueError:
                    web_url = ""
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Information)
                box.setWindowTitle("Upload Complete")
                box.setText(result.message)
                open_btn = None
                if web_url:
                    open_btn = box.addButton("Open on GitHub", QMessageBox.ButtonRole.ActionRole)
                box.addButton(QMessageBox.StandardButton.Ok)
                box.exec()
                if open_btn is not None and box.clickedButton() is open_btn:
                    QDesktopServices.openUrl(QUrl(web_url))

        def fail_exc(exc: Exception) -> None:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.upload_btn.setEnabled(True)
            self.dry_run_btn.setEnabled(True)
            self.cancel_btn.setEnabled(False)
            self._append_log(f"FAILED: {exc}")
            if isinstance(exc, EmailPrivacyError):
                noreply = self._resolve_or_fetch_noreply_email()
                if noreply:
                    reply = QMessageBox.question(
                        self,
                        "GitHub Email Privacy Protection (GH007)",
                        f"GitHub declined the push because the commit email ({exc.current_email or 'your email'}) "
                        f"is private on your GitHub account.\n\n"
                        f"Switch to your GitHub noreply email ({noreply}), amend the unpushed commit(s) in "
                        f"{exc.workspace_dir}, and retry the push now?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.Yes,
                    )
                    if reply == QMessageBox.StandardButton.Yes:
                        self._fix_email_and_retry(exc.workspace_dir, noreply, branch)
                        return
            elif isinstance(exc, RemoteRejectedError):
                box = QMessageBox(self)
                box.setIcon(QMessageBox.Icon.Question)
                box.setWindowTitle("Remote Branch Already Has Commits")
                box.setText(
                    f"GitHub rejected the push to '{exc.branch}' because the remote repository "
                    f"already contains commits not present in:\n{exc.workspace_dir}\n\n"
                    "Choose how to sync while keeping all remote commit history:"
                )
                mirror_btn = box.addButton(
                    "Match Local Folder (Apply Deletions)",
                    QMessageBox.ButtonRole.AcceptRole,
                )
                preserve_btn = box.addButton(
                    "Merge & Keep Remote-Only Files",
                    QMessageBox.ButtonRole.ActionRole,
                )
                box.addButton(QMessageBox.StandardButton.Cancel)
                box.setDefaultButton(mirror_btn)
                box.exec()
                clicked = box.clickedButton()
                if clicked is mirror_btn or clicked is preserve_btn:
                    chosen_mode = "mirror" if clicked is mirror_btn else "preserve"
                    self._sync_remote_and_retry(
                        exc.workspace_dir,
                        remote_url=exc.remote_url,
                        branch=exc.branch,
                        used_staging=exc.used_staging,
                        sync_mode=chosen_mode,
                        commit_message=self.commit_msg_edit.text().strip(),
                    )
                    return
            QMessageBox.critical(self, "Upload Failed", str(exc))

        self._run_background(task, done, on_fail_exc=fail_exc)

    def _sync_remote_and_retry(
        self,
        workspace: Path,
        *,
        remote_url: str,
        branch: str,
        used_staging: bool,
        sync_mode: str = "preserve",
        commit_message: str = "",
    ) -> None:
        token = "" if self.cfg.auth_mode == "system_git" else self.cfg_mgr.get_token()
        self._cancel_event = threading.Event()
        self.upload_btn.setEnabled(False)
        self.dry_run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress_bar.setRange(0, 0)
        self._append_log(
            f"Syncing {workspace} with origin/{branch} (mode={sync_mode}) and retrying push..."
        )

        def task(emit: Callable[[str], None]) -> Any:
            return sync_and_push_branch(
                workspace,
                remote_url=remote_url,
                branch=branch,
                github_username=self.cfg.github_username,
                token=token,
                used_staging=used_staging,
                sync_mode=sync_mode,
                commit_message=commit_message,
                log=emit,
                cancel_event=self._cancel_event,
            )

        self._run_upload_task(task, branch=branch, dry_run=False)

    def _preferred_noreply_email(self) -> str:
        if self.cfg.github_noreply_email:
            return self.cfg.github_noreply_email
        if self.cfg.github_user_id and self.cfg.github_username:
            return f"{self.cfg.github_user_id}+{self.cfg.github_username}@users.noreply.github.com"
        if self.cfg.github_username:
            return f"{self.cfg.github_username}@users.noreply.github.com"
        return ""

    def _resolve_or_fetch_noreply_email(self) -> str:
        if not self.cfg.github_user_id:
            token = self.cfg_mgr.get_token()
            if token:
                try:
                    user = GitHubClient(token=token, timeout=8.0).verify_token()
                    self.cfg.github_username = user.login
                    self.cfg.github_user_id = user.user_id
                    self.cfg.github_noreply_email = user.noreply_email
                    self.cfg_mgr.save()
                except Exception:
                    pass
        return self._preferred_noreply_email()

    def _on_use_noreply_email(self) -> None:
        cached = self._preferred_noreply_email()
        if cached and self.cfg.github_user_id:
            self.git_email_edit.setText(cached)
            self.cfg.git_user_email = cached
            self.cfg_mgr.save()
            self._append_log(f"Updated git user.email to GitHub noreply address: {cached}")
            return

        token = self.cfg_mgr.get_token()
        if not token:
            if cached:
                self.git_email_edit.setText(cached)
                self.cfg.git_user_email = cached
                self.cfg_mgr.save()
                self._append_log(f"Updated git user.email to GitHub noreply address: {cached}")
                return
            QMessageBox.information(
                self,
                "Verify Token First",
                "Verify your GitHub API Key or login first so your GitHub noreply email can be detected.",
            )
            return

        self.use_noreply_btn.setEnabled(False)

        def task(_log: Callable[[str], None]) -> Any:
            return GitHubClient(token=token, timeout=8.0).verify_token()

        def done(user: Any) -> None:
            self.use_noreply_btn.setEnabled(True)
            self.cfg.github_username = user.login
            self.cfg.github_user_id = user.user_id
            self.cfg.github_noreply_email = user.noreply_email
            noreply = self._preferred_noreply_email()
            if noreply:
                self.git_email_edit.setText(noreply)
                self.cfg.git_user_email = noreply
                self._append_log(f"Updated git user.email to GitHub noreply address: {noreply}")
            self.cfg_mgr.save()

        def fail(err: str) -> None:
            self.use_noreply_btn.setEnabled(True)
            if cached:
                self.git_email_edit.setText(cached)
                self.cfg.git_user_email = cached
                self.cfg_mgr.save()
                self._append_log(f"Could not refresh noreply email ({err}); used cached {cached}")
            else:
                QMessageBox.warning(self, "Lookup Failed", f"Could not fetch GitHub noreply email: {err}")

        self._run_background(task, done, fail)

    def _fix_email_and_retry(self, workspace: Path, noreply: str, branch: str) -> None:
        self.git_email_edit.setText(noreply)
        self.cfg.git_user_email = noreply
        self.cfg_mgr.save()
        author_name = self.git_name_edit.text().strip() or self.cfg.github_username or "Linux User"
        self.upload_btn.setEnabled(False)
        self.dry_run_btn.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self._append_log(f"Amending unpushed commit(s) to use {noreply}...")

        def amend_task(emit: Callable[[str], None]) -> int:
            return amend_unpushed_commits_author(
                workspace,
                name=author_name,
                email=noreply,
                branch=branch,
                log=emit,
            )

        def amend_done(count: int) -> None:
            self.upload_btn.setEnabled(True)
            self.dry_run_btn.setEnabled(True)
            self.progress_bar.setRange(0, 100)
            self._append_log(f"Amended {count} unpushed commit(s). Retrying push...")
            self._start_upload(dry_run=False)

        def amend_fail(err: str) -> None:
            self.upload_btn.setEnabled(True)
            self.dry_run_btn.setEnabled(True)
            self.progress_bar.setRange(0, 100)
            self._append_log(f"Failed to amend commit author: {err}")
            QMessageBox.critical(self, "Amend Failed", err)

        self._run_background(amend_task, amend_done, amend_fail)

    def _on_cancel_upload(self) -> None:
        if self._cancel_event:
            self._cancel_event.set()
            self._append_log("Cancelling active git process...")

    def _on_verify_save_token(self) -> None:
        token = self.token_edit.text().strip()
        if not token:
            QMessageBox.warning(self, "Token Empty", "Paste a GitHub Personal Access Token first.")
            return
        self.verify_save_token_btn.setEnabled(False)

        def task(_log: Callable[[str], None]) -> Any:
            return GitHubClient(token=token).verify_token()

        def done(user: Any) -> None:
            self.verify_save_token_btn.setEnabled(True)
            where = self.cfg_mgr.set_token(token)
            self.cfg.auth_mode = "pat"
            self.cfg.github_username = user.login
            self.cfg.github_user_id = getattr(user, "user_id", 0)
            self.cfg.github_noreply_email = getattr(user, "noreply_email", "")
            if not self.git_name_edit.text().strip():
                self.git_name_edit.setText(user.name or user.login)
                self.cfg.git_user_name = self.git_name_edit.text().strip()
            safe_email = getattr(user, "noreply_email", "") or user.email
            if not self.git_email_edit.text().strip() and safe_email:
                self.git_email_edit.setText(safe_email)
                self.cfg.git_user_email = safe_email
            self.cfg_mgr.save()
            self._update_auth_badge()
            self.token_storage_lbl.setText(f"Token verified for @{user.login} and stored in {where}.")
            self._append_log(f"Authenticated as @{user.login} (scopes: {', '.join(user.scopes) or 'fine-grained'})")

        def fail(err: str) -> None:
            self.verify_save_token_btn.setEnabled(True)
            QMessageBox.critical(self, "Token Verification Failed", err)

        self._run_background(task, done, fail)

    def _on_clear_token(self) -> None:
        self.cfg_mgr.set_token("")
        self.cfg.github_username = ""
        self.cfg.github_user_id = 0
        self.cfg.github_noreply_email = ""
        self.cfg_mgr.save()
        remaining_tok, remaining_src = self.cfg_mgr.resolve_token()
        self.token_edit.setText(remaining_tok)
        self._update_auth_badge()
        if remaining_tok:
            self.token_storage_lbl.setText(
                f"Local token cleared; still using {remaining_src}."
            )
        else:
            self.token_storage_lbl.setText("Saved token cleared.")

    def _on_start_oauth_device_flow(self) -> None:
        client_id = self.oauth_client_edit.text().strip()
        if not client_id:
            QMessageBox.information(
                self,
                "OAuth Client ID Needed",
                "Enter a GitHub OAuth App Client ID to use Device Flow login, or use a Personal Access Token above.",
            )
            return
        if self._oauth_stop_event:
            self._oauth_stop_event.set()
        self.cfg.oauth_client_id = client_id
        self.cfg_mgr.save()
        self.oauth_login_btn.setEnabled(False)
        self.oauth_status_lbl.setText("Requesting device code from GitHub...")
        stop_event = threading.Event()
        self._oauth_stop_event = stop_event

        def request_code(_emit: Callable[[str], None]) -> Any:
            return GitHubClient().request_device_code(client_id)

        def on_code(challenge: Any) -> None:
            self.oauth_status_lbl.setText(
                f"Enter code <b>{challenge.user_code}</b> at {challenge.verification_uri} (waiting for approval...)"
            )
            self._append_log(f"OAuth Device Code: {challenge.user_code} -> {challenge.verification_uri}")
            QDesktopServices.openUrl(QUrl(challenge.verification_uri))
            self._poll_oauth_device_code(client_id, challenge, stop_event)

        self._run_background(request_code, on_code, self._on_oauth_fail)

    def _poll_oauth_device_code(
        self,
        client_id: str,
        challenge: Any,
        stop_event: threading.Event,
    ) -> None:
        def poll_task(_emit: Callable[[str], None]) -> Any:
            import time

            client = GitHubClient()
            interval = max(challenge.interval, 5)
            deadline = time.monotonic() + challenge.expires_in
            while time.monotonic() < deadline:
                if stop_event.wait(interval):
                    raise GitHubApiError("OAuth login cancelled.")
                status, token, new_interval = client.poll_device_token(client_id, challenge.device_code)
                if status == "authorized" and token:
                    user = GitHubClient(token=token).verify_token()
                    return (token, user)
                if status == "slow_down" and new_interval > 0:
                    interval = new_interval
            raise GitHubApiError("Device code expired before authorization completed.")

        def done(payload: tuple[str, Any]) -> None:
            token, user = payload
            self.oauth_login_btn.setEnabled(True)
            self.cfg_mgr.set_token(token)
            self.cfg.auth_mode = "oauth"
            self.cfg.github_username = user.login
            self.cfg.github_user_id = getattr(user, "user_id", 0)
            self.cfg.github_noreply_email = getattr(user, "noreply_email", "")
            safe_email = getattr(user, "noreply_email", "") or user.email
            if not self.git_email_edit.text().strip() and safe_email:
                self.git_email_edit.setText(safe_email)
                self.cfg.git_user_email = safe_email
            self.cfg_mgr.save()
            self.token_edit.setText(token)
            self._update_auth_badge()
            self.oauth_status_lbl.setText(f"Logged in as @{user.login}!")

        self._run_background(poll_task, done, self._on_oauth_fail)

    def _on_oauth_fail(self, err: str) -> None:
        self.oauth_login_btn.setEnabled(True)
        self.oauth_status_lbl.setText(f"OAuth failed: {err}")

    def _on_save_settings(self) -> None:
        self.cfg.git_user_name = self.git_name_edit.text().strip()
        self.cfg.git_user_email = self.git_email_edit.text().strip()
        self.cfg.default_folder = self.default_dir_edit.text().strip() or DEFAULT_PROJECTS_DIR
        self.cfg.default_branch = self.branch_edit.text().strip() or "main"
        self.cfg.oauth_client_id = self.oauth_client_edit.text().strip()
        if self.use_system_git_chk.isChecked():
            self.cfg.auth_mode = "system_git"
        elif self.cfg.auth_mode == "system_git":
            self.cfg.auth_mode = "pat"
        self.cfg_mgr.save()
        self._refresh_source_list()
        self._update_auth_badge()
        self._append_log("Saved settings.")

    def _on_use_saved_table_repo(self) -> None:
        row = self.saved_repos_table.currentRow()
        item = self.saved_repos_table.item(row, 2) if row >= 0 else None
        if item is None:
            return
        url = item.text()
        self.repo_link_edit.setText(url)
        self.radio_link.setChecked(True)
        self.tabs.setCurrentIndex(0)

    def _on_open_saved_table_repo(self) -> None:
        row = self.saved_repos_table.currentRow()
        item = self.saved_repos_table.item(row, 2) if row >= 0 else None
        if item is None:
            return
        url = item.text()
        try:
            web_url = parse_github_link(url).web_url
        except ValueError:
            web_url = url
        QDesktopServices.openUrl(QUrl(web_url))

    def _on_delete_saved_table_repo(self) -> None:
        row = self.saved_repos_table.currentRow()
        item = self.saved_repos_table.item(row, 2) if row >= 0 else None
        if item is None:
            return
        url = item.text()
        if self.cfg_mgr.remove_saved_repo(url):
            self._refresh_saved_repos_widgets()

    def _on_use_acct_table_repo(self) -> None:
        row = self.acct_repos_table.currentRow()
        if row < 0 or row >= len(self._account_repos):
            return
        repo = self._account_repos[row]
        self.repo_link_edit.setText(repo.clone_url)
        self.branch_edit.setText(repo.default_branch)
        self.radio_link.setChecked(True)
        self.tabs.setCurrentIndex(0)

    def _on_open_acct_table_repo(self) -> None:
        row = self.acct_repos_table.currentRow()
        if row < 0 or row >= len(self._account_repos):
            return
        QDesktopServices.openUrl(QUrl(self._account_repos[row].html_url))

    def _append_log(self, msg: str) -> None:
        self.log_console.appendPlainText(msg)


def run_gui() -> int:
    """Launch the PyQt6 desktop application."""
    app = QApplication.instance() or QApplication([])
    app.setApplicationName(__app_name__)
    win = MainWindow()
    win.show()
    rc = app.exec()
    for thread, _worker in list(win._threads):
        if thread.isRunning():
            thread.quit()
            thread.wait(3000)
    return rc
