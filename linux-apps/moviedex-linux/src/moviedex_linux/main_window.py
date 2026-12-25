"""Main PyQt6 application window for MovieDex Linux (TokyoNight-Sapphire dark theme, zero localhost)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtGui import QCloseEvent
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__
from .config import default_videos_dir, load_tmdb_api_key, resolve_tmdb_api_key
from .db import Database
from .detail_dialog import DetailDialog
from .image_cache import ImageCache
from .library import find_sidecar_subtitle, format_size, parse_media_filename, scan_folder
from .mpv_player import is_libmpv_available
from .player_page import PlayerPage, fmt_time
from .theme import PALETTE
from .tmdb import DEMO_ITEMS, MOVIE_GENRES, TV_GENRES, TMDBClient
from .widgets import CarouselRow, EmptyStateWidget, HeroBannerWidget, PosterCard, Worker


class MainWindow(QMainWindow):
    """Native desktop MovieDex window with embedded libmpv2 playback and local SQLite storage."""

    def __init__(self, db: Database | None = None, initial_play: str = "") -> None:
        super().__init__()
        self.db = db or Database()
        self.image_cache = ImageCache()
        self._pool = QThreadPool.globalInstance()
        self._prev_page_index = 0
        self._movies_loaded = False
        self._tv_loaded = False

        api_key, self._key_source = resolve_tmdb_api_key(self.db.get_setting("tmdb_api_key", ""))
        region = self.db.get_setting("tmdb_region", "US")
        self.tmdb = TMDBClient(self.db, api_key=api_key, region=region)

        self.setWindowTitle(f"{APP_NAME} Linux")
        self.resize(1320, 840)
        self.setMinimumSize(960, 620)

        root = QWidget()
        root.setObjectName("RootSurface")
        self.setCentralWidget(root)
        main_h = QHBoxLayout(root)
        main_h.setContentsMargins(0, 0, 0, 0)
        main_h.setSpacing(0)

        # --- Sidebar ---
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(216)
        sb_v = QVBoxLayout(self.sidebar)
        sb_v.setContentsMargins(12, 18, 12, 14)
        sb_v.setSpacing(6)

        brand = QLabel(APP_NAME)
        brand.setObjectName("BrandTitle")
        brand.setContentsMargins(8, 0, 0, 0)
        sb_v.addWidget(brand)

        sub = QLabel(f"Linux Native · v{__version__}")
        sub.setObjectName("MutedText")
        sub.setContentsMargins(8, 0, 0, 10)
        sb_v.addWidget(sub)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []

        nav_items = [
            ("🎬  Movies", 0),
            ("📺  TV Shows", 1),
            ("🔍  Search", 2),
            ("🔖  My List", 3),
            ("🕘  History", 4),
            ("📁  Local Library", 5),
            ("🌐  Streams", 6),
            ("⚙   Settings", 7),
        ]
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self.show_page(i))
            self.nav_group.addButton(btn, idx)
            self.nav_buttons.append(btn)
            sb_v.addWidget(btn)

        sb_v.addStretch()

        mpv_ok = is_libmpv_available()
        engine_badge = QLabel("● libmpv2 · No Localhost" if mpv_ok else "● External Player Mode")
        engine_badge.setObjectName("BadgeOk" if mpv_ok else "BadgeWarn")
        engine_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sb_v.addWidget(engine_badge)

        main_h.addWidget(self.sidebar)

        # --- Right Area (TopBar + Stacked Pages) ---
        right_v = QVBoxLayout()
        right_v.setContentsMargins(0, 0, 0, 0)
        right_v.setSpacing(0)

        self.top_bar = QFrame()
        self.top_bar.setObjectName("TopBar")
        self.top_bar.setFixedHeight(58)
        tb = QHBoxLayout(self.top_bar)
        tb.setContentsMargins(20, 0, 20, 0)
        tb.setSpacing(12)

        self.top_title = QLabel("Movies")
        self.top_title.setStyleSheet(f"color: {PALETTE['text_heading']}; font-size: 17px; font-weight: 700;")
        tb.addWidget(self.top_title)
        tb.addStretch()

        self.quick_search = QLineEdit()
        self.quick_search.setPlaceholderText("Search movies, TV shows…")
        self.quick_search.setFixedWidth(260)
        self.quick_search.returnPressed.connect(self._on_quick_search)
        tb.addWidget(self.quick_search)

        open_btn = QPushButton("Open File…")
        open_btn.clicked.connect(self._open_local_file_dialog)
        tb.addWidget(open_btn)

        self.tmdb_badge = QLabel()
        self._refresh_tmdb_badge()
        tb.addWidget(self.tmdb_badge)
        right_v.addWidget(self.top_bar)

        self.stack = QStackedWidget()
        right_v.addWidget(self.stack, 1)
        main_h.addLayout(right_v, 1)

        # Build pages
        self.movies_page = self._build_catalog_page("movie")
        self.tv_page = self._build_catalog_page("tv")
        self.search_page = self._build_search_page()
        self.my_list_page = self._build_my_list_page()
        self.history_page = self._build_history_page()
        self.library_page = self._build_library_page()
        self.streams_page = self._build_streams_page()
        self.settings_page = self._build_settings_page()
        self.player_page = PlayerPage(self.db)
        self.player_page.back_requested.connect(self._leave_player)
        self.player_page.fullscreen_toggled.connect(self._set_player_fullscreen)

        for pg in (
            self.movies_page,
            self.tv_page,
            self.search_page,
            self.my_list_page,
            self.history_page,
            self.library_page,
            self.streams_page,
            self.settings_page,
            self.player_page,
        ):
            self.stack.addWidget(pg)

        self.nav_buttons[0].setChecked(True)
        self.show_page(0)

        if initial_play:
            self._play_path_or_url(initial_play)

    # ------------------------------------------------------------------
    # Navigation & Topbar Helpers
    # ------------------------------------------------------------------

    def _refresh_tmdb_badge(self) -> None:
        if self.tmdb.has_key:
            self.tmdb_badge.setText("TMDB Connected")
            self.tmdb_badge.setObjectName("BadgeOk")
        else:
            self.tmdb_badge.setText("Demo Mode (Set API Key)")
            self.tmdb_badge.setObjectName("BadgeWarn")
        self.tmdb_badge.style().unpolish(self.tmdb_badge)
        self.tmdb_badge.style().polish(self.tmdb_badge)

    def show_page(self, index: int) -> None:
        if self.stack.currentIndex() == 8 and index != 8:
            self.player_page.stop_and_save()
            self._set_player_fullscreen(False)

        self.sidebar.setVisible(True)
        self.top_bar.setVisible(True)
        titles = ["Movies", "TV Shows", "Search", "My List", "Watch History", "Local Library", "Streams", "Settings"]
        if 0 <= index < len(titles):
            self.top_title.setText(titles[index])
            self.nav_buttons[index].setChecked(True)
            self._prev_page_index = index
        self.stack.setCurrentIndex(index)

        if index == 0 and not self._movies_loaded:
            self._load_catalog("movie")
        elif index == 1 and not self._tv_loaded:
            self._load_catalog("tv")
        elif index == 3:
            self._refresh_my_list()
        elif index == 4:
            self._refresh_history()
        elif index == 5:
            self._refresh_library_table()
        elif index == 6:
            self._refresh_streams_table()
        elif index == 7:
            self._refresh_settings_stats()

    def _on_quick_search(self) -> None:
        q = self.quick_search.text().strip()
        if not q:
            return
        self.search_input.setText(q)
        self.show_page(2)
        self._run_search()

    def _set_player_fullscreen(self, fs: bool) -> None:
        if fs:
            self.sidebar.setVisible(False)
            self.top_bar.setVisible(False)
            self.player_page.top_bar.setVisible(False)
            self.showFullScreen()
        else:
            self.showNormal()
            self.player_page.top_bar.setVisible(True)
            if self.stack.currentIndex() != 8:
                self.sidebar.setVisible(True)
                self.top_bar.setVisible(True)

    def _leave_player(self) -> None:
        self._set_player_fullscreen(False)
        self.show_page(self._prev_page_index)

    def _open_local_file_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Video File",
            str(default_videos_dir()),
            "Videos (*.mp4 *.mkv *.webm *.avi *.mov *.m4v *.ts);;All Files (*)",
        )
        if path:
            self._play_path_or_url(path)

    def _play_path_or_url(self, src: str) -> None:
        is_url = src.startswith(("http://", "https://"))
        if is_url:
            self._start_playback(
                {
                    "source": src,
                    "title": src.split("/")[-1] or src,
                    "media_type": "stream",
                    "item_key": f"stream:{src}",
                }
            )
        else:
            p = Path(src).expanduser()
            meta = parse_media_filename(p)
            sub = find_sidecar_subtitle(p)
            if p.is_file():
                st = p.stat()
                self.db.upsert_local_file(
                    {
                        "file_path": str(p),
                        "title": meta["title"],
                        "year": meta["year"],
                        "media_type": meta["media_type"],
                        "season": meta["season"],
                        "episode": meta["episode"],
                        "size_bytes": st.st_size,
                        "mtime": st.st_mtime,
                        "subtitle_path": sub,
                    }
                )
            self._start_playback(
                {
                    "source": str(p),
                    "title": meta["title"],
                    "media_type": meta["media_type"],
                    "season": meta["season"],
                    "episode": meta["episode"],
                    "subtitle_path": sub,
                    "item_key": f"file:{p}",
                }
            )

    def _start_playback(self, payload: dict[str, Any]) -> None:
        self.sidebar.setVisible(False)
        self.top_bar.setVisible(False)
        self.stack.setCurrentIndex(8)
        self.player_page.play_media(
            source=str(payload["source"]),
            title=str(payload.get("title") or "Playing"),
            media_type=str(payload.get("media_type") or "file"),
            tmdb_id=payload.get("tmdb_id"),
            season=payload.get("season"),
            episode=payload.get("episode"),
            poster_url=str(payload.get("poster_url") or ""),
            subtitle_path=str(payload.get("subtitle_path") or ""),
            item_key=str(payload.get("item_key") or ""),
            force_restart=bool(payload.get("force_restart", False)),
        )

    def _open_detail(self, item: dict[str, Any]) -> None:
        dlg = DetailDialog(item, self.tmdb, self.db, self.image_cache, self)
        dlg.play_requested.connect(self._start_playback)
        dlg.open_item_requested.connect(self._open_detail)
        dlg.list_changed.connect(self._refresh_my_list)
        dlg.exec()

    # ------------------------------------------------------------------
    # Pages 0 & 1: Movies / TV Shows Catalog
    # ------------------------------------------------------------------

    def _build_catalog_page(self, media_type: str) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(20, 18, 20, 28)
        layout.setSpacing(14)

        banner = HeroBannerWidget(self.image_cache)
        banner.primary_clicked.connect(self._hero_primary_action)
        banner.info_clicked.connect(self._open_detail)
        layout.addWidget(banner)

        notice = QFrame()
        notice.setObjectName("Card")
        nl = QHBoxLayout(notice)
        nl.setContentsMargins(16, 12, 16, 12)
        n_txt = QLabel(
            "Running in <b>Demo Mode</b> with open-source sample films. "
            "Add a free TMDB API key in Settings to unlock live Trending, Popular, Genres, Trailers &amp; Where to Watch."
        )
        n_txt.setWordWrap(True)
        nl.addWidget(n_txt, 1)
        go_settings = QPushButton("Open Settings")
        go_settings.setObjectName("PrimaryButton")
        go_settings.clicked.connect(lambda: self.show_page(7))
        nl.addWidget(go_settings)
        layout.addWidget(notice)

        rows_box = QVBoxLayout()
        rows_box.setSpacing(12)
        layout.addLayout(rows_box)
        layout.addStretch()

        scroll.setWidget(inner)
        if media_type == "movie":
            self._movie_hero = banner
            self._movie_notice = notice
            self._movie_rows = rows_box
        else:
            self._tv_hero = banner
            self._tv_notice = notice
            self._tv_rows = rows_box
        return scroll

    def _hero_primary_action(self, item: dict[str, Any]) -> None:
        if item.get("is_demo") and item.get("demo_url"):
            self._start_playback(
                {
                    "source": item["demo_url"],
                    "title": item["title"],
                    "media_type": "movie",
                    "tmdb_id": int(item["id"]),
                    "item_key": f"demo:{item['id']}",
                }
            )
            return
        linked = self.db.get_linked_file(str(item["type"]), int(item["id"]))
        if linked:
            self._start_playback(
                {
                    "source": linked,
                    "title": item["title"],
                    "media_type": item["type"],
                    "tmdb_id": int(item["id"]),
                    "poster_url": item.get("poster", ""),
                    "subtitle_path": find_sidecar_subtitle(Path(linked)),
                    "item_key": f"file:{linked}",
                }
            )
            return
        self._open_detail(item)

    def _clear_layout(self, layout: QVBoxLayout | QGridLayout) -> None:
        while layout.count():
            child = layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
            elif child.layout():
                self._clear_layout(child.layout())  # type: ignore[arg-type]

    def _load_catalog(self, media_type: str) -> None:
        hero = self._movie_hero if media_type == "movie" else self._tv_hero
        notice = self._movie_notice if media_type == "movie" else self._tv_notice
        rows = self._movie_rows if media_type == "movie" else self._tv_rows
        self._clear_layout(rows)

        if not self.tmdb.has_key:
            notice.setVisible(True)
            if media_type == "movie":
                hero.set_items(DEMO_ITEMS)
                row = CarouselRow("Open-Source Sample Films (Ready to Play)", DEMO_ITEMS, self.image_cache)
                row.item_clicked.connect(self._open_detail)
                rows.addWidget(row)
                self._movies_loaded = True
            else:
                hero.set_items(DEMO_ITEMS[:2])
                empty = EmptyStateWidget(
                    "📺",
                    "TV Catalog Needs a Free TMDB API Key",
                    "Add a TMDB API key in Settings to browse trending series, seasons, episodes, trailers, and Where to Watch info.",
                    "Go to Settings",
                )
                empty.action_clicked.connect(lambda: self.show_page(7))
                rows.addWidget(empty)
                self._tv_loaded = True
            return

        notice.setVisible(False)
        loading = QLabel(f"Loading {'movies' if media_type == 'movie' else 'TV shows'} from TMDB…")
        loading.setObjectName("MutedText")
        rows.addWidget(loading)

        genres = MOVIE_GENRES if media_type == "movie" else TV_GENRES

        def _fetch_all() -> dict[str, Any]:
            result: dict[str, Any] = {
                "trending": self.tmdb.get_trending(media_type),
                "popular": self.tmdb.get_popular(media_type),
                "top_rated": self.tmdb.get_top_rated(media_type),
                "genres": [],
            }
            for gid, gname in genres:
                items = self.tmdb.get_by_genre(media_type, gid)
                if items:
                    result["genres"].append((gname, items))
            return result

        def _render(data: dict[str, Any]) -> None:
            self._clear_layout(rows)
            trending = data.get("trending") or []
            popular = data.get("popular") or []
            top_rated = data.get("top_rated") or []
            hero_items = trending[:6] or popular[:6]
            if hero_items:
                hero.set_items(hero_items)
            for label, items in [
                ("Trending Today", trending),
                ("Popular Now", popular),
                ("Top Rated", top_rated),
                *data.get("genres", []),
            ]:
                if items:
                    r = CarouselRow(label, items, self.image_cache)
                    r.item_clicked.connect(self._open_detail)
                    rows.addWidget(r)
            if media_type == "movie":
                self._movies_loaded = True
            else:
                self._tv_loaded = True

        def _fail(err: str) -> None:
            self._clear_layout(rows)
            empty = EmptyStateWidget("⚠️", "Could not load catalog", err, "Open Settings")
            empty.action_clicked.connect(lambda: self.show_page(7))
            rows.addWidget(empty)

        w = Worker(_fetch_all)
        w.signals.finished.connect(_render)
        w.signals.error.connect(_fail)
        self._pool.start(w)

    # ------------------------------------------------------------------
    # Page 2: Search
    # ------------------------------------------------------------------

    def _build_search_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        bar = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search by movie or TV show title…")
        self.search_input.returnPressed.connect(self._run_search)
        bar.addWidget(self.search_input, 1)

        self.search_filter = QComboBox()
        self.search_filter.addItem("All", "all")
        self.search_filter.addItem("Movies", "movie")
        self.search_filter.addItem("TV Shows", "tv")
        bar.addWidget(self.search_filter)

        search_btn = QPushButton("Search")
        search_btn.setObjectName("PrimaryButton")
        search_btn.clicked.connect(self._run_search)
        bar.addWidget(search_btn)
        layout.addLayout(bar)

        self.search_status = QLabel("Type a title above and press Enter.")
        self.search_status.setObjectName("MutedText")
        layout.addWidget(self.search_status)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        grid_host = QWidget()
        self.search_grid = QGridLayout(grid_host)
        self.search_grid.setSpacing(14)
        self.search_grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        scroll.setWidget(grid_host)
        layout.addWidget(scroll, 1)
        return page

    def _run_search(self) -> None:
        q = self.search_input.text().strip()
        if not q:
            return
        media_filter = str(self.search_filter.currentData())
        self.search_status.setText(f"Searching for “{q}”…")
        self._clear_layout(self.search_grid)

        w = Worker(self.tmdb.search_multi, q, media_filter)

        def _done(results: list[dict[str, Any]]) -> None:
            self._clear_layout(self.search_grid)
            self.search_status.setText(f"{len(results)} result(s) for “{q}”.")
            cols = max(3, (self.width() - 280) // (PosterCard.CARD_W + 18))
            for idx, item in enumerate(results):
                card = PosterCard(item, self.image_cache)
                card.clicked.connect(self._open_detail)
                self.search_grid.addWidget(card, idx // cols, idx % cols)

        w.signals.finished.connect(_done)
        w.signals.error.connect(lambda err: self.search_status.setText(f"Search failed: {err}"))
        self._pool.start(w)

    # ------------------------------------------------------------------
    # Page 3: My List
    # ------------------------------------------------------------------

    def _build_my_list_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        head = QHBoxLayout()
        lbl = QLabel("My Watchlist")
        lbl.setObjectName("PageHeading")
        head.addWidget(lbl)
        head.addStretch()
        self.list_count_lbl = QLabel("0 items")
        self.list_count_lbl.setObjectName("BadgeInfo")
        head.addWidget(self.list_count_lbl)
        layout.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        self.my_list_grid = QGridLayout(host)
        self.my_list_grid.setSpacing(14)
        self.my_list_grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        scroll.setWidget(host)
        layout.addWidget(scroll, 1)
        return page

    def _refresh_my_list(self) -> None:
        self._clear_layout(self.my_list_grid)
        items = self.db.get_my_list()
        self.list_count_lbl.setText(f"{len(items)} item{'s' if len(items) != 1 else ''}")
        if not items:
            empty = EmptyStateWidget(
                "🔖",
                "Your Watchlist is Empty",
                "Open any movie or TV show and click “+ Add to My List” to keep it saved locally in SQLite.",
                "Browse Movies",
            )
            empty.action_clicked.connect(lambda: self.show_page(0))
            self.my_list_grid.addWidget(empty, 0, 0)
            return
        cols = max(3, (self.width() - 280) // (PosterCard.CARD_W + 18))
        for idx, item in enumerate(items):
            card = PosterCard(item, self.image_cache)
            card.clicked.connect(self._open_detail)
            self.my_list_grid.addWidget(card, idx // cols, idx % cols)

    # ------------------------------------------------------------------
    # Page 4: Watch History
    # ------------------------------------------------------------------

    def _build_history_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        head = QHBoxLayout()
        lbl = QLabel("Watch History & Resume Progress")
        lbl.setObjectName("PageHeading")
        head.addWidget(lbl)
        head.addStretch()
        clear_btn = QPushButton("Clear History")
        clear_btn.setObjectName("DangerButton")
        clear_btn.clicked.connect(self._clear_history)
        head.addWidget(clear_btn)
        layout.addLayout(head)

        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels(["Title", "Type", "Progress", "Source", "Action"])
        self.history_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.history_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.history_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.history_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.history_table.setAlternatingRowColors(True)
        layout.addWidget(self.history_table, 1)
        return page

    def _refresh_history(self) -> None:
        rows = self.db.get_history()
        self.history_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.history_table.setItem(i, 0, QTableWidgetItem(str(r["title"])))
            self.history_table.setItem(i, 1, QTableWidgetItem(str(r["media_type"]).upper()))
            pos = float(r["position_sec"] or 0.0)
            dur = float(r["duration_sec"] or 0.0)
            pct = f" ({int(pos / dur * 100)}%)" if dur > 0 else ""
            prog = f"{fmt_time(pos)} / {fmt_time(dur)}{pct}" if dur > 0 else fmt_time(pos)
            self.history_table.setItem(i, 2, QTableWidgetItem(prog))
            self.history_table.setItem(i, 3, QTableWidgetItem(str(r["source_uri"])))

            btn = QPushButton("▶ Resume")
            btn.setObjectName("PrimaryButton")
            btn.setStyleSheet("padding: 4px 10px; font-size: 12px;")
            btn.clicked.connect(
                lambda _=False, rec=r: self._start_playback(
                    {
                        "source": rec["source_uri"],
                        "title": rec["title"],
                        "media_type": rec["media_type"],
                        "tmdb_id": rec.get("tmdb_id"),
                        "poster_url": rec.get("poster_url") or "",
                        "item_key": rec["item_key"],
                    }
                )
            )
            self.history_table.setCellWidget(i, 4, btn)

    def _clear_history(self) -> None:
        if QMessageBox.question(self, "Clear History", "Remove all watch history and resume positions?") == QMessageBox.StandardButton.Yes:
            self.db.clear_history()
            self._refresh_history()

    # ------------------------------------------------------------------
    # Page 5: Local Library
    # ------------------------------------------------------------------

    def _build_library_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        head = QHBoxLayout()
        lbl = QLabel("Local Media Library")
        lbl.setObjectName("PageHeading")
        head.addWidget(lbl)
        head.addStretch()

        scan_btn = QPushButton("📁  Scan Folder…")
        scan_btn.setObjectName("PrimaryButton")
        scan_btn.clicked.connect(self._scan_library_folder)
        head.addWidget(scan_btn)

        add_btn = QPushButton("+  Add File…")
        add_btn.clicked.connect(self._add_single_local_file)
        head.addWidget(add_btn)
        layout.addLayout(head)

        self.lib_filter = QLineEdit()
        self.lib_filter.setPlaceholderText("Filter local videos by title or filename…")
        self.lib_filter.textChanged.connect(self._refresh_library_table)
        layout.addWidget(self.lib_filter)

        self.lib_table = QTableWidget(0, 6)
        self.lib_table.setHorizontalHeaderLabels(["Title", "Info", "Subtitles", "Size", "Path", "Play"])
        self.lib_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.lib_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.lib_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.lib_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.lib_table.setAlternatingRowColors(True)
        layout.addWidget(self.lib_table, 1)
        return page

    def _scan_library_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder to Scan for Videos", str(default_videos_dir()))
        if not folder:
            return
        w = Worker(scan_folder, Path(folder))

        def _done(found: list[dict[str, Any]]) -> None:
            for entry in found:
                self.db.upsert_local_file(entry)
            self._refresh_library_table()
            QMessageBox.information(self, "Scan Complete", f"Indexed {len(found)} video file(s) from:\n{folder}")

        w.signals.finished.connect(_done)
        self._pool.start(w)

    def _add_single_local_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Add Video File",
            str(default_videos_dir()),
            "Videos (*.mp4 *.mkv *.webm *.avi *.mov *.m4v *.ts);;All Files (*)",
        )
        if not path:
            return
        p = Path(path)
        meta = parse_media_filename(p)
        st = p.stat()
        self.db.upsert_local_file(
            {
                "file_path": str(p),
                "title": meta["title"],
                "year": meta["year"],
                "media_type": meta["media_type"],
                "season": meta["season"],
                "episode": meta["episode"],
                "size_bytes": st.st_size,
                "mtime": st.st_mtime,
                "subtitle_path": find_sidecar_subtitle(p),
            }
        )
        self._refresh_library_table()

    def _refresh_library_table(self) -> None:
        term = self.lib_filter.text().strip().lower()
        entries = self.db.get_local_library()
        if term:
            entries = [e for e in entries if term in e["title"].lower() or term in e["file_path"].lower()]
        self.lib_table.setRowCount(len(entries))
        for i, e in enumerate(entries):
            self.lib_table.setItem(i, 0, QTableWidgetItem(str(e["title"])))
            if e.get("season") is not None and e.get("episode") is not None:
                info = f"S{int(e['season']):02d}E{int(e['episode']):02d}"
            else:
                info = str(e.get("year") or e.get("media_type", "movie").title())
            self.lib_table.setItem(i, 1, QTableWidgetItem(info))
            self.lib_table.setItem(i, 2, QTableWidgetItem("Matched" if e.get("subtitle_path") else "—"))
            self.lib_table.setItem(i, 3, QTableWidgetItem(format_size(int(e.get("size_bytes") or 0))))
            self.lib_table.setItem(i, 4, QTableWidgetItem(str(e["file_path"])))

            play_btn = QPushButton("▶ Play")
            play_btn.setObjectName("PrimaryButton")
            play_btn.setStyleSheet("padding: 4px 10px; font-size: 12px;")
            play_btn.clicked.connect(
                lambda _=False, rec=e: self._start_playback(
                    {
                        "source": rec["file_path"],
                        "title": rec["title"],
                        "media_type": rec.get("media_type") or "movie",
                        "tmdb_id": rec.get("tmdb_id"),
                        "season": rec.get("season"),
                        "episode": rec.get("episode"),
                        "subtitle_path": rec.get("subtitle_path") or find_sidecar_subtitle(Path(rec["file_path"])),
                        "poster_url": rec.get("poster_url") or "",
                        "item_key": f"file:{rec['file_path']}",
                    }
                )
            )
            self.lib_table.setCellWidget(i, 5, play_btn)

    # ------------------------------------------------------------------
    # Page 6: Custom Streams (User-supplied URLs)
    # ------------------------------------------------------------------

    def _build_streams_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        lbl = QLabel("Direct Streams & Self-Hosted URLs")
        lbl.setObjectName("PageHeading")
        layout.addWidget(lbl)

        quick_box = QGroupBox("Quick Play URL (HLS .m3u8, Direct Video, Self-Hosted LAN, or YouTube)")
        qf = QHBoxLayout(quick_box)
        self.quick_url_input = QLineEdit()
        self.quick_url_input.setPlaceholderText("https://example.com/stream.m3u8 or direct .mp4 URL…")
        self.quick_url_input.returnPressed.connect(self._quick_play_url)
        qf.addWidget(self.quick_url_input, 1)
        qp_btn = QPushButton("▶  Play Now")
        qp_btn.setObjectName("PrimaryButton")
        qp_btn.clicked.connect(self._quick_play_url)
        qf.addWidget(qp_btn)
        layout.addWidget(quick_box)

        add_box = QGroupBox("Save Stream Bookmark")
        af = QHBoxLayout(add_box)
        self.st_name = QLineEdit()
        self.st_name.setPlaceholderText("Name")
        self.st_cat = QLineEdit()
        self.st_cat.setPlaceholderText("Category (e.g. News, LAN)")
        self.st_url = QLineEdit()
        self.st_url.setPlaceholderText("Stream URL (https://…)")
        save_btn = QPushButton("+ Save")
        save_btn.clicked.connect(self._save_stream)
        af.addWidget(self.st_name, 1)
        af.addWidget(self.st_cat, 1)
        af.addWidget(self.st_url, 2)
        af.addWidget(save_btn)
        layout.addWidget(add_box)

        self.streams_table = QTableWidget(0, 5)
        self.streams_table.setHorizontalHeaderLabels(["Name", "Category", "URL", "Play", "Remove"])
        self.streams_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.streams_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.streams_table.setAlternatingRowColors(True)
        layout.addWidget(self.streams_table, 1)
        return page

    def _quick_play_url(self) -> None:
        url = self.quick_url_input.text().strip()
        if not url.startswith(("http://", "https://", "rtsp://", "rtmp://")):
            QMessageBox.warning(self, "Invalid URL", "Please enter a valid http://, https://, rtsp://, or rtmp:// stream URL.")
            return
        self._play_path_or_url(url)

    def _save_stream(self) -> None:
        name = self.st_name.text().strip()
        url = self.st_url.text().strip()
        if not name or not url:
            QMessageBox.warning(self, "Missing Fields", "Enter both a stream name and URL.")
            return
        self.db.add_stream(name, url, self.st_cat.text().strip() or "General")
        self.st_name.clear()
        self.st_url.clear()
        self._refresh_streams_table()

    def _refresh_streams_table(self) -> None:
        rows = self.db.get_streams()
        self.streams_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.streams_table.setItem(i, 0, QTableWidgetItem(str(r["name"])))
            self.streams_table.setItem(i, 1, QTableWidgetItem(str(r["category"])))
            self.streams_table.setItem(i, 2, QTableWidgetItem(str(r["url"])))

            pbtn = QPushButton("▶ Play")
            pbtn.setObjectName("PrimaryButton")
            pbtn.setStyleSheet("padding: 4px 10px; font-size: 12px;")
            pbtn.clicked.connect(
                lambda _=False, rec=r: self._start_playback(
                    {
                        "source": rec["url"],
                        "title": rec["name"],
                        "media_type": "stream",
                        "subtitle_path": rec.get("subtitle_url") or "",
                        "item_key": f"stream:{rec['id']}:{rec['url']}",
                    }
                )
            )
            self.streams_table.setCellWidget(i, 3, pbtn)

            dbtn = QPushButton("Delete")
            dbtn.setObjectName("DangerButton")
            dbtn.setStyleSheet("padding: 4px 10px; font-size: 12px;")
            dbtn.clicked.connect(lambda _=False, sid=int(r["id"]): (self.db.remove_stream(sid), self._refresh_streams_table()))
            self.streams_table.setCellWidget(i, 4, dbtn)

    # ------------------------------------------------------------------
    # Page 7: Settings
    # ------------------------------------------------------------------

    def _build_settings_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(20, 18, 20, 28)
        layout.setSpacing(14)

        lbl = QLabel("Settings & System Diagnostics")
        lbl.setObjectName("PageHeading")
        layout.addWidget(lbl)

        tmdb_box = QGroupBox("TMDB API Configuration (Direct HTTPS — No Proxy, No Localhost)")
        form = QFormLayout(tmdb_box)

        key_row = QHBoxLayout()
        self.key_input = QLineEdit(self.db.get_setting("tmdb_api_key", ""))
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setPlaceholderText("Paste your free TMDB v3 API key or v4 Read Access Token…")
        key_row.addWidget(self.key_input, 1)
        toggle_btn = QPushButton("Show")
        toggle_btn.setCheckable(True)
        toggle_btn.toggled.connect(
            lambda checked: (
                self.key_input.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password),
                toggle_btn.setText("Hide" if checked else "Show"),
            )
        )
        key_row.addWidget(toggle_btn)
        form.addRow("TMDB API Key:", key_row)

        self.region_combo = QComboBox()
        for code in ("US", "CA", "GB", "AU", "DE", "FR", "JP", "BR", "IN", "MX", "ES"):
            self.region_combo.addItem(code, code)
        cur_region = self.db.get_setting("tmdb_region", "US")
        idx = self.region_combo.findData(cur_region)
        if idx >= 0:
            self.region_combo.setCurrentIndex(idx)
        form.addRow("Watch Providers Region:", self.region_combo)

        btn_row = QHBoxLayout()
        save_key_btn = QPushButton("Save & Reload Catalog")
        save_key_btn.setObjectName("PrimaryButton")
        save_key_btn.clicked.connect(self._save_tmdb_settings)
        btn_row.addWidget(save_key_btn)

        test_btn = QPushButton("Test API Key")
        test_btn.clicked.connect(self._test_tmdb_key)
        btn_row.addWidget(test_btn)
        btn_row.addStretch()
        form.addRow("", btn_row)

        self.key_status_lbl = QLabel(
            f"Active key source: {self._key_source}. "
            "Supports Settings, TMDB_API_KEY env var, Env Manager global vault, or ~/.config/moviedex-linux/.env."
        )
        self.key_status_lbl.setObjectName("MutedText")
        self.key_status_lbl.setWordWrap(True)
        form.addRow("", self.key_status_lbl)
        layout.addWidget(tmdb_box)

        cache_box = QGroupBox("Local Storage & Cache (SQLite)")
        cl = QVBoxLayout(cache_box)
        self.stats_lbl = QLabel("")
        self.stats_lbl.setWordWrap(True)
        cl.addWidget(self.stats_lbl)

        cbtns = QHBoxLayout()
        clear_api_btn = QPushButton("Clear API Metadata Cache")
        clear_api_btn.clicked.connect(self._clear_api_cache)
        cbtns.addWidget(clear_api_btn)

        clear_img_btn = QPushButton("Clear Poster/Backdrop Cache")
        clear_img_btn.clicked.connect(self._clear_image_cache)
        cbtns.addWidget(clear_img_btn)
        cbtns.addStretch()
        cl.addLayout(cbtns)
        layout.addWidget(cache_box)

        diag_box = QGroupBox("Runtime Architecture")
        dl = QFormLayout(diag_box)
        dl.addRow("Localhost Server:", QLabel("None — 100% native desktop application"))
        dl.addRow("Embedded Player:", QLabel("libmpv2 (ctypes X11)" if is_libmpv_available() else "Not found (external fallback)"))
        dl.addRow("Trailer Resolver:", QLabel(shutil.which("yt-dlp") or "yt-dlp not found"))
        dl.addRow("Database Path:", QLabel(str(self.db.path)))
        dl.addRow("Version:", QLabel(__version__))
        layout.addWidget(diag_box)

        layout.addStretch()
        scroll.setWidget(inner)
        return scroll

    def _save_tmdb_settings(self) -> None:
        raw_key = self.key_input.text().strip()
        region = str(self.region_combo.currentData() or "US")
        self.db.set_setting("tmdb_api_key", raw_key)
        self.db.set_setting("tmdb_region", region)
        resolved, source = resolve_tmdb_api_key(raw_key)
        self._key_source = source
        self.tmdb = TMDBClient(self.db, api_key=resolved, region=region)
        self._refresh_tmdb_badge()
        self._movies_loaded = False
        self._tv_loaded = False
        self.key_status_lbl.setText(f"Saved! Active source: {source}. Reloading catalog…")
        self._load_catalog("movie")

    def _test_tmdb_key(self) -> None:
        candidate = load_tmdb_api_key(self.key_input.text().strip())
        region = str(self.region_combo.currentData() or "US")
        client = TMDBClient(self.db, api_key=candidate, region=region)
        self.key_status_lbl.setText("Testing connection to api.themoviedb.org…")
        w = Worker(client.test_key)

        def _done(res: tuple[bool, str]) -> None:
            ok, msg = res
            self.key_status_lbl.setText(("✅ " if ok else "❌ ") + msg)

        w.signals.finished.connect(_done)
        self._pool.start(w)

    def _refresh_settings_stats(self) -> None:
        s = self.db.stats()
        self.stats_lbl.setText(
            f"Watchlist: <b>{s['my_list']}</b>  ·  "
            f"History entries: <b>{s['history']}</b>  ·  "
            f"Local files indexed: <b>{s['local_files']}</b>  ·  "
            f"Saved streams: <b>{s['streams']}</b>  ·  "
            f"Cached TMDB responses: <b>{s['cache_entries']}</b>"
        )

    def _clear_api_cache(self) -> None:
        n = self.db.clear_cache()
        self._refresh_settings_stats()
        QMessageBox.information(self, "Cache Cleared", f"Removed {n} cached API entries.")

    def _clear_image_cache(self) -> None:
        n = self.image_cache.clear_disk()
        QMessageBox.information(self, "Image Cache Cleared", f"Removed {n} cached image file(s).")

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.player_page.shutdown()
        self.db.close()
        super().closeEvent(event)
