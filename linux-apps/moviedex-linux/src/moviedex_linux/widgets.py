"""Reusable MovieDex UI widgets and background task helper."""

from __future__ import annotations

import traceback
from typing import Any, Callable

from PyQt6.QtCore import QObject, QRunnable, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .image_cache import ImageCache
from .theme import PALETTE


class _WorkerSignals(QObject):
    finished = pyqtSignal(object)
    error = pyqtSignal(str)


class Worker(QRunnable):
    """Run any blocking function on QThreadPool and emit result/error back on the UI thread."""

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = _WorkerSignals()

    def run(self) -> None:
        try:
            result = self.fn(*self.args, **self.kwargs)
            self.signals.finished.emit(result)
        except Exception as exc:
            self.signals.error.emit(f"{exc}")


def _make_placeholder_pixmap(title: str, width: int, height: int, seed: int = 0) -> QPixmap:
    """Create a rich TokyoNight gradient poster/backdrop placeholder when no remote art is set."""
    pix = QPixmap(width, height)
    pix.fill(QColor(PALETTE["bg_card"]))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    palettes = [
        ("#1a2442", "#2d1f47"),
        ("#162c3d", "#1d2645"),
        ("#2a1f3d", "#16263d"),
        ("#1b3130", "#1b2442"),
    ]
    c1, c2 = palettes[abs(seed) % len(palettes)]
    grad = QLinearGradient(0, 0, width, height)
    grad.setColorAt(0.0, QColor(c1))
    grad.setColorAt(1.0, QColor(c2))
    painter.fillRect(0, 0, width, height, grad)

    # Subtle diagonal sheen
    accent = QColor(PALETTE["accent_cyan"])
    accent.setAlpha(28)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(accent)
    painter.drawEllipse(int(width * 0.55), int(-height * 0.15), int(width * 0.9), int(height * 0.7))

    if width >= 300:
        f = painter.font()
        f.setPointSize(max(12, min(28, width // 36)))
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor(226, 232, 240, 45))
        painter.drawText(pix.rect().adjusted(28, 28, -28, -28), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, title[:28])
    else:
        f = painter.font()
        f.setPointSize(13)
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor(PALETTE["text_heading"]))
        painter.drawText(
            pix.rect().adjusted(14, 14, -14, -14),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            title,
        )
    painter.end()
    return pix


class PosterCard(QFrame):
    """Clickable poster card matching MovieDex's sleek card design."""

    clicked = pyqtSignal(dict)

    CARD_W = 166
    POSTER_H = 232

    def __init__(self, item: dict[str, Any], image_cache: ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.image_cache = image_cache
        self.setObjectName("PosterCard")
        self.setFixedSize(self.CARD_W, self.POSTER_H + 58)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 8)
        layout.setSpacing(6)

        self.poster_label = QLabel()
        self.poster_label.setFixedSize(self.CARD_W - 12, self.POSTER_H - 6)
        self.poster_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.poster_label.setStyleSheet("border-radius: 7px; background-color: #141722;")
        layout.addWidget(self.poster_label)

        title = str(item.get("title") or "Untitled")
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet(f"color: {PALETTE['text_heading']}; font-weight: 600; font-size: 12px;")
        self.title_label.setMaximumWidth(self.CARD_W - 16)
        elided = self.title_label.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, self.CARD_W - 18)
        self.title_label.setText(elided)
        self.title_label.setToolTip(title)
        layout.addWidget(self.title_label)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        year = str(item.get("release_date") or "")[:4]
        media_tag = "TV" if item.get("type") == "tv" else "Movie"
        meta_text = f"{year} · {media_tag}" if year else media_tag
        meta_lbl = QLabel(meta_text)
        meta_lbl.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 11px;")
        meta_row.addWidget(meta_lbl)
        meta_row.addStretch()

        rating = float(item.get("rating") or 0.0)
        if rating > 0:
            r_lbl = QLabel(f"★ {rating:.1f}")
            r_lbl.setStyleSheet(f"color: {PALETTE['warn_fg']}; font-size: 11px; font-weight: 700;")
            meta_row.addWidget(r_lbl)
        layout.addLayout(meta_row)

        self._poster_url = str(item.get("poster") or "")
        if self._poster_url:
            cached = self.image_cache.get(self._poster_url)
            if cached is not None:
                self._set_pixmap(cached)
            else:
                self._set_pixmap(
                    _make_placeholder_pixmap(title, self.CARD_W - 12, self.POSTER_H - 6, int(item.get("id") or 0))
                )
                self.image_cache.image_ready.connect(self._on_image_ready)
        else:
            self._set_pixmap(
                _make_placeholder_pixmap(title, self.CARD_W - 12, self.POSTER_H - 6, int(item.get("id") or 0))
            )

    def _on_image_ready(self, url: str, pix: QPixmap) -> None:
        if url == self._poster_url:
            self._set_pixmap(pix)

    def _set_pixmap(self, pix: QPixmap) -> None:
        w = self.poster_label.width()
        h = self.poster_label.height()
        if w <= 0 or h <= 0:
            return
        scaled = pix.scaled(
            QSize(w, h),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        # Center crop with rounded corners
        out = QPixmap(w, h)
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0, 0, w, h, 7, 7)
        painter.setClipPath(path)
        x = (w - scaled.width()) // 2
        y = (h - scaled.height()) // 2
        painter.drawPixmap(x, y, scaled)
        painter.end()
        self.poster_label.setPixmap(out)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.item)
        super().mouseReleaseEvent(event)


class CarouselRow(QWidget):
    """Horizontal scrollable poster row with section heading."""

    item_clicked = pyqtSignal(dict)

    def __init__(self, title: str, items: list[dict[str, Any]], image_cache: ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.image_cache = image_cache
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 8)
        layout.setSpacing(10)

        header = QHBoxLayout()
        lbl = QLabel(title)
        lbl.setObjectName("SectionHeading")
        header.addWidget(lbl)
        header.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedHeight(PosterCard.POSTER_H + 80)

        btn_prev = QPushButton("‹")
        btn_next = QPushButton("›")
        for b in (btn_prev, btn_next):
            b.setFixedSize(30, 26)
            b.setStyleSheet("padding: 0px; font-size: 16px; border-radius: 6px;")
        btn_prev.clicked.connect(lambda: scroll.horizontalScrollBar().setValue(scroll.horizontalScrollBar().value() - 540))
        btn_next.clicked.connect(lambda: scroll.horizontalScrollBar().setValue(scroll.horizontalScrollBar().value() + 540))
        header.addWidget(btn_prev)
        header.addWidget(btn_next)
        layout.addLayout(header)

        inner = QWidget()
        row = QHBoxLayout(inner)
        row.setContentsMargins(2, 2, 2, 6)
        row.setSpacing(12)
        for item in items:
            card = PosterCard(item, image_cache)
            card.clicked.connect(self.item_clicked.emit)
            row.addWidget(card)
        row.addStretch()
        scroll.setWidget(inner)
        layout.addWidget(scroll)


class HeroBannerWidget(QWidget):
    """Widescreen MovieDex-style hero banner with backdrop scrim, auto-rotation, and action buttons."""

    primary_clicked = pyqtSignal(dict)
    info_clicked = pyqtSignal(dict)

    def __init__(self, image_cache: ImageCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.image_cache = image_cache
        self._items: list[dict[str, Any]] = []
        self._index = 0
        self._backdrop_pix: QPixmap | None = None
        self.setMinimumHeight(330)
        self.setMaximumHeight(390)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.image_cache.image_ready.connect(self._on_image_ready)

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 22)
        root.setSpacing(10)
        root.addStretch()

        self.badge_label = QLabel("FEATURED")
        self.badge_label.setObjectName("BadgeInfo")
        self.badge_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        root.addWidget(self.badge_label)

        self.title_label = QLabel("Welcome to MovieDex Linux")
        self.title_label.setStyleSheet(
            f"color: {PALETTE['text_heading']}; font-size: 32px; font-weight: 800;"
        )
        self.title_label.setWordWrap(True)
        root.addWidget(self.title_label)

        self.meta_label = QLabel("")
        self.meta_label.setStyleSheet(f"color: {PALETTE['accent_cyan']}; font-size: 13px; font-weight: 600;")
        root.addWidget(self.meta_label)

        self.desc_label = QLabel("")
        self.desc_label.setStyleSheet(f"color: {PALETTE['text_primary']}; font-size: 13px;")
        self.desc_label.setWordWrap(True)
        self.desc_label.setMaximumWidth(640)
        self.desc_label.setMaximumHeight(64)
        root.addWidget(self.desc_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.play_btn = QPushButton("▶  Watch / Trailer")
        self.play_btn.setObjectName("PrimaryButton")
        self.play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.play_btn.clicked.connect(self._emit_primary)
        btn_row.addWidget(self.play_btn)

        self.info_btn = QPushButton("ⓘ  More Info")
        self.info_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.info_btn.setStyleSheet(
            "background-color: rgba(30, 34, 48, 220); color: #f8fafc; "
            "border: 1px solid #3b4461; padding: 9px 18px; border-radius: 8px; font-weight: 700;"
        )
        self.info_btn.clicked.connect(self._emit_info)
        btn_row.addWidget(self.info_btn)

        btn_row.addStretch()

        self.dots_layout = QHBoxLayout()
        self.dots_layout.setSpacing(6)
        btn_row.addLayout(self.dots_layout)
        root.addLayout(btn_row)

        self._timer = QTimer(self)
        self._timer.setInterval(9000)
        self._timer.timeout.connect(self._next_slide)

    def set_items(self, items: list[dict[str, Any]]) -> None:
        self._items = items[:6]
        self._index = 0
        self._rebuild_dots()
        if self._items:
            self._show_index(0)
            if len(self._items) > 1:
                self._timer.start()
        else:
            self._timer.stop()

    def _rebuild_dots(self) -> None:
        while self.dots_layout.count():
            child = self.dots_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        self._dot_buttons: list[QPushButton] = []
        for idx in range(len(self._items)):
            b = QPushButton()
            b.setFixedSize(18 if idx == 0 else 8, 8)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=idx: self._show_index(i))
            self._dot_buttons.append(b)
            self.dots_layout.addWidget(b)

    def _show_index(self, idx: int) -> None:
        if not self._items:
            return
        self._index = idx % len(self._items)
        item = self._items[self._index]
        self.title_label.setText(str(item.get("title") or "Untitled"))

        is_demo = bool(item.get("is_demo"))
        self.badge_label.setText("DEMO SAMPLE (OPEN SOURCE)" if is_demo else ("TV SERIES" if item.get("type") == "tv" else "FEATURED MOVIE"))
        self.play_btn.setText("▶  Play Sample" if is_demo else "▶  Watch / Trailer")

        parts = []
        year = str(item.get("release_date") or "")[:4]
        if year:
            parts.append(year)
        rating = float(item.get("rating") or 0.0)
        if rating > 0:
            parts.append(f"★ {rating:.1f}")
        if item.get("genres"):
            parts.append(" · ".join(item["genres"][:3]))
        self.meta_label.setText("   ".join(parts))

        desc = str(item.get("description") or "").strip()
        if len(desc) > 210:
            desc = desc[:207].rstrip() + "…"
        self.desc_label.setText(desc)

        for i, btn in enumerate(getattr(self, "_dot_buttons", [])):
            active = i == self._index
            btn.setFixedSize(22 if active else 8, 8)
            bg = PALETTE["accent_cyan"] if active else "#47516e"
            btn.setStyleSheet(f"background-color: {bg}; border: none; border-radius: 4px; padding: 0;")

        url = str(item.get("backdrop") or "")
        if url:
            pix = self.image_cache.get(url)
            self._backdrop_pix = pix
        else:
            self._backdrop_pix = None
        self.update()

    def _next_slide(self) -> None:
        if len(self._items) > 1 and self.isVisible():
            self._show_index(self._index + 1)

    def _on_image_ready(self, url: str, pix: QPixmap) -> None:
        if self._items and str(self._items[self._index].get("backdrop") or "") == url:
            self._backdrop_pix = pix
            self.update()

    def _emit_primary(self) -> None:
        if self._items:
            self.primary_clicked.emit(self._items[self._index])

    def _emit_info(self) -> None:
        if self._items:
            self.info_clicked.emit(self._items[self._index])

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()

        clip = QPainterPath()
        clip.addRoundedRect(0, 0, rect.width(), rect.height(), 14, 14)
        painter.setClipPath(clip)

        if self._backdrop_pix and not self._backdrop_pix.isNull():
            scaled = self._backdrop_pix.scaled(
                rect.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (rect.width() - scaled.width()) // 2
            y = (rect.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        else:
            title = self._items[self._index]["title"] if self._items else "MovieDex"
            seed = int(self._items[self._index].get("id") or 0) if self._items else 0
            ph = _make_placeholder_pixmap(title, rect.width(), rect.height(), seed)
            painter.drawPixmap(0, 0, ph)

        # Left-to-right gradient scrim for crisp text readability
        lr = QLinearGradient(0, 0, rect.width() * 0.85, 0)
        lr.setColorAt(0.0, QColor(18, 20, 28, 240))
        lr.setColorAt(0.55, QColor(18, 20, 28, 175))
        lr.setColorAt(1.0, QColor(18, 20, 28, 45))
        painter.fillRect(rect, lr)

        # Bottom gradient scrim
        tb = QLinearGradient(0, rect.height() * 0.45, 0, rect.height())
        tb.setColorAt(0.0, QColor(22, 24, 34, 0))
        tb.setColorAt(1.0, QColor(22, 24, 34, 240))
        painter.fillRect(rect, tb)

        # Subtle border
        painter.setClipping(False)
        painter.setPen(QColor(PALETTE["border_card"]))
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 14, 14)
        painter.end()


class EmptyStateWidget(QFrame):
    """Centered empty-state card with optional action button."""

    action_clicked = pyqtSignal()

    def __init__(
        self,
        icon_text: str,
        heading: str,
        body: str,
        action_label: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 36, 32, 36)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_lbl = QLabel(icon_text)
        icon_lbl.setStyleSheet("font-size: 36px;")
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(icon_lbl)

        h = QLabel(heading)
        h.setObjectName("SectionHeading")
        h.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(h)

        b = QLabel(body)
        b.setObjectName("MutedText")
        b.setAlignment(Qt.AlignmentFlag.AlignCenter)
        b.setWordWrap(True)
        b.setMaximumWidth(520)
        layout.addWidget(b)

        if action_label:
            btn = QPushButton(action_label)
            btn.setObjectName("PrimaryButton")
            btn.clicked.connect(self.action_clicked.emit)
            btn_wrap = QHBoxLayout()
            btn_wrap.addStretch()
            btn_wrap.addWidget(btn)
            btn_wrap.addStretch()
            layout.addSpacing(6)
            layout.addLayout(btn_wrap)
