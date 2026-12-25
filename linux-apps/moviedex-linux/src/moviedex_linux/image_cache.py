"""Thread-safe disk + memory image cache for posters, backdrops, and logos."""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

import requests
from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal
from PyQt6.QtGui import QPixmap

from .config import image_cache_dir


def _url_to_cache_path(url: str, cache_root: Path | None = None) -> Path:
    root = cache_root or image_cache_dir()
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
    suffix = ".png" if url.lower().split("?")[0].endswith(".png") else ".jpg"
    return root / f"{digest}{suffix}"


class _ImageSignals(QObject):
    loaded = pyqtSignal(str, bytes)


class _ImageFetchTask(QRunnable):
    def __init__(self, url: str, path: Path) -> None:
        super().__init__()
        self.url = url
        self.path = path
        self.signals = _ImageSignals()

    def run(self) -> None:
        try:
            if self.path.is_file() and self.path.stat().st_size > 0:
                self.signals.loaded.emit(self.url, self.path.read_bytes())
                return
            resp = requests.get(
                self.url,
                timeout=12,
                headers={"User-Agent": "MovieDex-Linux/1.0"},
            )
            if resp.status_code == 200 and resp.content:
                tmp = self.path.with_suffix(self.path.suffix + ".tmp")
                tmp.write_bytes(resp.content)
                tmp.replace(self.path)
                self.signals.loaded.emit(self.url, resp.content)
        except Exception:
            pass


class ImageCache(QObject):
    """Asynchronous image loader backed by in-memory QPixmap cache and XDG disk cache."""

    image_ready = pyqtSignal(str, QPixmap)

    def __init__(self, max_mem_items: int = 250) -> None:
        super().__init__()
        self._mem: dict[str, QPixmap] = {}
        self._max_mem = max_mem_items
        self._inflight: set[str] = set()
        self._lock = threading.Lock()
        self._pool = QThreadPool.globalInstance()
        self._root = image_cache_dir()

    def get(self, url: str) -> QPixmap | None:
        if not url:
            return None
        if url in self._mem:
            return self._mem[url]
        path = _url_to_cache_path(url, self._root)
        if path.is_file() and path.stat().st_size > 0:
            pix = QPixmap()
            if pix.loadFromData(path.read_bytes()):
                self._store_mem(url, pix)
                return pix
        self._schedule(url, path)
        return None

    def prefetch(self, url: str) -> None:
        if not url or url in self._mem:
            return
        path = _url_to_cache_path(url, self._root)
        if not path.is_file():
            self._schedule(url, path)

    def _schedule(self, url: str, path: Path) -> None:
        with self._lock:
            if url in self._inflight:
                return
            self._inflight.add(url)
        task = _ImageFetchTask(url, path)
        task.signals.loaded.connect(self._on_bytes_loaded)
        self._pool.start(task)

    def _on_bytes_loaded(self, url: str, data: bytes) -> None:
        with self._lock:
            self._inflight.discard(url)
        if not data:
            return
        pix = QPixmap()
        if pix.loadFromData(data):
            self._store_mem(url, pix)
            self.image_ready.emit(url, pix)

    def _store_mem(self, url: str, pix: QPixmap) -> None:
        if len(self._mem) >= self._max_mem:
            first_key = next(iter(self._mem))
            self._mem.pop(first_key, None)
        self._mem[url] = pix

    def clear_disk(self) -> int:
        count = 0
        self._mem.clear()
        for f in self._root.iterdir():
            if f.is_file():
                try:
                    f.unlink()
                    count += 1
                except OSError:
                    pass
        return count
