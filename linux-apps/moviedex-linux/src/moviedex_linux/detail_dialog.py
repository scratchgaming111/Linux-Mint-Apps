"""Movie & TV Show detail dialog with trailers, local file attach, Where to Watch, episodes, and recommendations."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import Qt, QThreadPool, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .db import Database
from .image_cache import ImageCache
from .library import find_sidecar_subtitle
from .theme import PALETTE
from .tmdb import TMDBClient
from .widgets import CarouselRow, Worker, _make_placeholder_pixmap


class _BackdropHeader(QWidget):
    def __init__(self, title: str, seed: int = 0) -> None:
        super().__init__()
        self._title = title
        self._seed = seed
        self._pix: QPixmap | None = None
        self.setFixedHeight(250)

    def set_pixmap(self, pix: QPixmap) -> None:
        self._pix = pix
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        if self._pix and not self._pix.isNull():
            scaled = self._pix.scaled(
                r.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            p.drawPixmap((r.width() - scaled.width()) // 2, (r.height() - scaled.height()) // 2, scaled)
        else:
            p.drawPixmap(0, 0, _make_placeholder_pixmap(self._title, r.width(), r.height(), self._seed))

        grad = QLinearGradient(0, r.height() * 0.2, 0, r.height())
        grad.setColorAt(0.0, QColor(22, 24, 34, 40))
        grad.setColorAt(1.0, QColor(22, 24, 34, 248))
        p.fillRect(r, grad)
        p.end()


class DetailDialog(QDialog):
    """Rich details modal for a movie or TV show."""

    play_requested = pyqtSignal(dict)
    open_item_requested = pyqtSignal(dict)
    list_changed = pyqtSignal()

    def __init__(
        self,
        item: dict[str, Any],
        tmdb: TMDBClient,
        db: Database,
        image_cache: ImageCache,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.item = dict(item)
        self.tmdb = tmdb
        self.db = db
        self.image_cache = image_cache
        self._pool = QThreadPool.globalInstance()
        self._trailer_url = str(item.get("demo_url") or "")
        self._is_demo = bool(item.get("is_demo"))

        self.setWindowTitle(str(item.get("title") or "Details"))
        self.resize(900, 700)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        body_widget = QWidget()
        body_widget.setStyleSheet(f"background-color: {PALETTE['bg_base']};")
        self.body_layout = QVBoxLayout(body_widget)
        self.body_layout.setContentsMargins(0, 0, 0, 24)
        self.body_layout.setSpacing(14)
        scroll.setWidget(body_widget)

        # Backdrop header
        self.header = _BackdropHeader(str(item.get("title") or ""), int(item.get("id") or 0))
        self.body_layout.addWidget(self.header)
        bd_url = str(item.get("backdrop") or "")
        if bd_url:
            pix = self.image_cache.get(bd_url)
            if pix is not None:
                self.header.set_pixmap(pix)
            else:
                self.image_cache.image_ready.connect(self._on_img_ready)

        # Content container
        self.content = QVBoxLayout()
        self.content.setContentsMargins(24, 0, 24, 0)
        self.content.setSpacing(12)
        self.body_layout.addLayout(self.content)

        # Title + meta
        self.title_lbl = QLabel(str(item.get("title") or "Untitled"))
        self.title_lbl.setStyleSheet(f"color: {PALETTE['text_heading']}; font-size: 26px; font-weight: 800;")
        self.title_lbl.setWordWrap(True)
        self.content.addWidget(self.title_lbl)

        self.meta_lbl = QLabel("")
        self.meta_lbl.setStyleSheet(f"color: {PALETTE['accent_cyan']}; font-weight: 600;")
        self.content.addWidget(self.meta_lbl)

        # Action bar
        actions = QHBoxLayout()
        actions.setSpacing(10)

        self.play_btn = QPushButton("▶  Play Sample" if self._is_demo else "▶  Watch Trailer")
        self.play_btn.setObjectName("PrimaryButton")
        self.play_btn.clicked.connect(self._play_primary)
        actions.addWidget(self.play_btn)

        self.local_btn = QPushButton("📁  Play Local File…")
        self.local_btn.clicked.connect(self._play_or_link_local)
        actions.addWidget(self.local_btn)

        self.list_btn = QPushButton()
        self._refresh_list_button()
        self.list_btn.clicked.connect(self._toggle_my_list)
        actions.addWidget(self.list_btn)

        actions.addStretch()
        self.content.addLayout(actions)

        # Overview
        self.desc_lbl = QLabel(str(item.get("description") or "No overview available."))
        self.desc_lbl.setWordWrap(True)
        self.desc_lbl.setStyleSheet(f"color: {PALETTE['text_primary']}; font-size: 13px; line-height: 1.5;")
        self.content.addWidget(self.desc_lbl)

        # Dynamic sections populated after full TMDB details fetch
        self.extra_box = QVBoxLayout()
        self.extra_box.setSpacing(14)
        self.content.addLayout(self.extra_box)

        self._update_meta_line()
        self._update_local_button()

        if self.tmdb.has_key and not self._is_demo:
            self._status_lbl = QLabel("Loading full details, trailers, cast & availability…")
            self._status_lbl.setObjectName("MutedText")
            self.extra_box.addWidget(self._status_lbl)
            worker = Worker(self.tmdb.get_details, str(item["type"]), int(item["id"]))
            worker.signals.finished.connect(self._on_details_loaded)
            worker.signals.error.connect(lambda err: self._status_lbl.setText(f"Could not load extra details: {err}"))
            self._pool.start(worker)
        elif self._is_demo:
            note = QLabel(
                "Open-source sample film ready for immediate playback via embedded libmpv2. "
                "Add a free TMDB API key in Settings to browse full movie & TV catalogs, trailers, cast, and watch providers."
            )
            note.setObjectName("BadgeInfo")
            note.setWordWrap(True)
            self.extra_box.addWidget(note)

    def _on_img_ready(self, url: str, pix: QPixmap) -> None:
        if url == str(self.item.get("backdrop") or ""):
            self.header.set_pixmap(pix)

    def _update_meta_line(self) -> None:
        parts = []
        parts.append("TV Series" if self.item.get("type") == "tv" else "Movie")
        year = str(self.item.get("release_date") or "")[:4]
        if year:
            parts.append(year)
        runtime = int(self.item.get("runtime") or 0)
        if runtime > 0:
            h, m = divmod(runtime, 60)
            parts.append(f"{h}h {m}m" if h else f"{m}m")
        rating = float(self.item.get("rating") or 0.0)
        if rating > 0:
            parts.append(f"★ {rating:.1f}/10")
        genres = self.item.get("genres") or []
        if genres:
            parts.append(", ".join(genres[:4]))
        self.meta_lbl.setText("   ·   ".join(parts))

    def _update_local_button(self) -> None:
        linked = self.db.get_linked_file(str(self.item["type"]), int(self.item["id"]))
        if linked:
            self.local_btn.setText("▶  Play Linked File")
            self.local_btn.setToolTip(linked)
        else:
            self.local_btn.setText("📁  Link & Play Local File…")

    def _refresh_list_button(self) -> None:
        saved = self.db.is_in_list(str(self.item["type"]), int(self.item["id"]))
        self.list_btn.setText("✓  In My List" if saved else "+  Add to My List")

    def _toggle_my_list(self) -> None:
        mt = str(self.item["type"])
        tid = int(self.item["id"])
        if self.db.is_in_list(mt, tid):
            self.db.remove_from_list(mt, tid)
        else:
            self.db.add_to_list(self.item)
        self._refresh_list_button()
        self.list_changed.emit()

    def _play_primary(self) -> None:
        if self._is_demo and self.item.get("demo_url"):
            self.play_requested.emit(
                {
                    "source": self.item["demo_url"],
                    "title": self.item["title"],
                    "media_type": "movie",
                    "tmdb_id": int(self.item["id"]),
                    "poster_url": self.item.get("poster", ""),
                    "item_key": f"demo:{self.item['id']}",
                }
            )
            self.accept()
            return

        if not self._trailer_url:
            QMessageBox.information(
                self,
                "No Trailer Found",
                "No official YouTube trailer is listed on TMDB for this title. "
                "You can attach a local video file using 'Link & Play Local File…'.",
            )
            return

        self.play_requested.emit(
            {
                "source": self._trailer_url,
                "title": f"{self.item['title']} — Trailer",
                "media_type": "trailer",
                "tmdb_id": int(self.item["id"]),
                "poster_url": self.item.get("poster", ""),
                "item_key": f"trailer:{self.item['type']}:{self.item['id']}",
                "force_restart": True,
            }
        )
        self.accept()

    def _play_or_link_local(self) -> None:
        mt = str(self.item["type"])
        tid = int(self.item["id"])
        linked = self.db.get_linked_file(mt, tid)
        if not linked:
            path, _ = QFileDialog.getOpenFileName(
                self,
                f"Select Local Video File for {self.item['title']}",
                "",
                "Videos (*.mp4 *.mkv *.webm *.avi *.mov *.m4v *.ts);;All Files (*)",
            )
            if not path:
                return
            self.db.link_local_file_to_tmdb(mt, tid, path, self.item["title"], self.item.get("poster", ""))
            linked = path
            self._update_local_button()

        from pathlib import Path

        sub = find_sidecar_subtitle(Path(linked))
        self.play_requested.emit(
            {
                "source": linked,
                "title": self.item["title"],
                "media_type": mt,
                "tmdb_id": tid,
                "poster_url": self.item.get("poster", ""),
                "subtitle_path": sub,
                "item_key": f"file:{linked}",
            }
        )
        self.accept()

    def _on_details_loaded(self, full: dict[str, Any]) -> None:
        self.item.update(full)
        self._update_meta_line()
        self.desc_lbl.setText(str(full.get("description") or "No overview available."))

        # Clear loading label
        while self.extra_box.count():
            child = self.extra_box.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        videos = full.get("videos") or []
        if videos:
            self._trailer_url = videos[0]["url"]
            self.play_btn.setText(f"▶  Play {videos[0]['type']}")
        else:
            self.play_btn.setText("No Trailer Listed")

        # Where to Watch card
        wp = full.get("watch_providers") or {}
        if wp:
            card = QFrame()
            card.setObjectName("Card")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(6)
            h = QLabel(f"Where to Watch ({self.tmdb.region})")
            h.setObjectName("SectionHeading")
            cl.addWidget(h)
            labels = {
                "flatrate": "Stream",
                "free": "Free",
                "ads": "Free w/ Ads",
                "rent": "Rent",
                "buy": "Buy",
            }
            for bucket, nice in labels.items():
                entries = wp.get(bucket) or []
                if not entries:
                    continue
                names = ", ".join(e["name"] for e in entries)
                row = QLabel(f"<b style='color:{PALETTE['accent_cyan']}'>{nice}:</b>  {names}")
                row.setWordWrap(True)
                cl.addWidget(row)
            self.extra_box.addWidget(card)

        # TV Seasons & Episodes browser
        seasons = [s for s in (full.get("seasons") or []) if s["season_number"] >= 0]
        if full.get("type") == "tv" and seasons:
            ep_card = QFrame()
            ep_card.setObjectName("Card")
            el = QVBoxLayout(ep_card)
            el.setContentsMargins(14, 12, 14, 12)
            el.setSpacing(8)
            top = QHBoxLayout()
            ep_heading = QLabel("Episodes")
            ep_heading.setObjectName("SectionHeading")
            top.addWidget(ep_heading)
            top.addStretch()
            season_combo = QComboBox()
            for s in seasons:
                season_combo.addItem(f"{s['name']} ({s['episode_count']} eps)", s["season_number"])
            top.addWidget(season_combo)
            el.addLayout(top)

            ep_list = QListWidget()
            ep_list.setMaximumHeight(210)
            el.addWidget(ep_list)

            def load_season() -> None:
                snum = int(season_combo.currentData())
                ep_list.clear()
                ep_list.addItem("Loading episodes…")
                w = Worker(self.tmdb.get_season_episodes, int(full["id"]), snum)

                def _fill(eps: list[dict[str, Any]]) -> None:
                    ep_list.clear()
                    for ep in eps:
                        r = f" · ★ {ep['rating']:.1f}" if ep["rating"] else ""
                        it = QListWidgetItem(f"E{ep['episode_number']:02d}  {ep['name']}{r}")
                        it.setToolTip(ep.get("overview") or "")
                        ep_list.addItem(it)

                w.signals.finished.connect(_fill)
                w.signals.error.connect(lambda err: (ep_list.clear(), ep_list.addItem(f"Error: {err}")))
                self._pool.start(w)

            season_combo.currentIndexChanged.connect(lambda _: load_season())
            load_season()
            self.extra_box.addWidget(ep_card)

        # Cast summary
        cast = full.get("cast") or []
        if cast:
            cast_card = QFrame()
            cast_card.setObjectName("Card")
            cl = QVBoxLayout(cast_card)
            cl.setContentsMargins(14, 12, 14, 12)
            ch = QLabel("Top Cast")
            ch.setObjectName("SectionHeading")
            cl.addWidget(ch)
            cast_txt = "  ·  ".join(
                f"<b>{c['name']}</b> ({c['character']})" if c.get("character") else f"<b>{c['name']}</b>"
                for c in cast[:8]
            )
            c_lbl = QLabel(cast_txt)
            c_lbl.setWordWrap(True)
            cl.addWidget(c_lbl)
            self.extra_box.addWidget(cast_card)

        # Recommendations carousel
        recs = full.get("recommendations") or []
        if recs:
            row = CarouselRow("More Like This", recs, self.image_cache)
            row.item_clicked.connect(self._open_rec)
            self.extra_box.addWidget(row)

    def _open_rec(self, rec_item: dict[str, Any]) -> None:
        self.open_item_requested.emit(rec_item)
        self.accept()
