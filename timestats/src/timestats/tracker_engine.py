"""Stateful session and open-interval tracking engine for TimeStats."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

from .browser_tracker import BrowserTabInfo, BrowserTracker
from .config import (
    DEFAULT_FLUSH_INTERVAL_SEC,
    DEFAULT_GAP_SPLIT_SEC,
    DEFAULT_IDLE_THRESHOLD_SEC,
    DEFAULT_POLL_INTERVAL_SEC,
    is_firefox_family_app,
)
from .db import CategoryRule, Database
from .x11_tracker import SystemActivitySnapshot


@dataclass
class ActiveFocusState:
    session_id: int
    start_ts: float
    last_ts: float
    active_sec: float
    idle_sec: float
    app_name: str
    app_display: str
    window_title: str
    is_browser: bool
    site_domain: str | None
    site_url: str | None
    page_title: str | None
    category: str
    was_idle: bool
    dirty: bool = False


class TrackerEngine:
    """Stateful session & open-interval engine (deterministic for testing)."""

    def __init__(
        self,
        db: Database,
        browser_tracker: BrowserTracker | None = None,
        *,
        pid: int | None = None,
        flush_interval_sec: float = DEFAULT_FLUSH_INTERVAL_SEC,
    ) -> None:
        self.db = db
        self.browser = browser_tracker or BrowserTracker()
        self.pid = pid or os.getpid()
        self.started_ts = time.time()
        self.flush_interval_sec = flush_interval_sec

        self.active_focus: ActiveFocusState | None = None
        self.open_app_ids: dict[str, int] = {}
        self.open_site_ids: dict[str, tuple[int, str | None, str | None, str]] = {}
        self.last_step_ts: float | None = None
        self.last_flush_ts: float = 0.0
        self.last_settings_ts: float = 0.0
        self.last_tab_poll_ts: float = 0.0
        self._last_input_ts: float | None = None
        self._prev_idle_sec: float = 0.0

        # Cached settings
        self.poll_interval_sec = DEFAULT_POLL_INTERVAL_SEC
        self.idle_threshold_sec = DEFAULT_IDLE_THRESHOLD_SEC
        self.gap_split_sec = DEFAULT_GAP_SPLIT_SEC
        self.deduct_idle_threshold = True
        self.tracking_paused = False
        self.track_open_windows = True
        self.track_browser_urls = True
        self.track_open_tabs = True
        self.ignored_apps: set[str] = set()
        self.ignored_domains: set[str] = set()
        self.rules: list[CategoryRule] = []
        self.reload_config(force=True)

    def reload_config(self, now_ts: float | None = None, force: bool = False) -> None:
        """Reload tracker settings and category rules from SQLite at most every 10s unless forced."""
        ts = now_ts if now_ts is not None else time.time()
        if not force and (ts - self.last_settings_ts) < 10.0:
            return
        self.last_settings_ts = ts
        s = self.db.get_settings()
        self.poll_interval_sec = max(0.5, float(s.get("poll_interval_sec", DEFAULT_POLL_INTERVAL_SEC)))
        self.idle_threshold_sec = max(10.0, float(s.get("idle_threshold_sec", DEFAULT_IDLE_THRESHOLD_SEC)))
        self.gap_split_sec = max(3.0, float(s.get("gap_split_sec", DEFAULT_GAP_SPLIT_SEC)))
        self.deduct_idle_threshold = s.get("deduct_idle_threshold", "true").lower() == "true"
        self.tracking_paused = s.get("tracking_paused", "false").lower() == "true"
        self.track_open_windows = s.get("track_open_windows", "true").lower() == "true"
        self.track_browser_urls = s.get("track_browser_urls", "true").lower() == "true"
        self.track_open_tabs = s.get("track_open_tabs", "true").lower() == "true"
        try:
            self.ignored_apps = {str(x).lower() for x in json.loads(s.get("ignored_apps", "[]"))}
        except Exception:
            self.ignored_apps = set()
        try:
            self.ignored_domains = {str(x).lower() for x in json.loads(s.get("ignored_domains", "[]"))}
        except Exception:
            self.ignored_domains = set()
        self.rules = self.db.get_category_rules()

    def _flush_active_focus(self, force: bool = False) -> None:
        af = self.active_focus
        if af is None:
            return
        if not force and not af.dirty:
            return
        self.db.update_focus_session(
            af.session_id,
            end_ts=af.last_ts,
            active_sec=af.active_sec,
            idle_sec=af.idle_sec,
            site_domain=af.site_domain,
            site_url=af.site_url,
            page_title=af.page_title,
            category=af.category,
        )
        af.dirty = False

    def _close_active_focus(self, end_ts: float) -> None:
        af = self.active_focus
        if af is None:
            return
        af.last_ts = max(af.last_ts, end_ts)
        self._flush_active_focus(force=True)
        self.active_focus = None

    def _close_open_apps(self, close_ts: float) -> None:
        for _, iv_id in list(self.open_app_ids.items()):
            self.db.touch_app_interval(iv_id, close_ts, 1, close=True)
        self.open_app_ids.clear()

    def _close_open_sites(self, close_ts: float) -> None:
        for _, (iv_id, _, _, _) in list(self.open_site_ids.items()):
            self.db.touch_site_interval(iv_id, close_ts, close=True)
        self.open_site_ids.clear()

    def _close_all_open_intervals(self, close_ts: float) -> None:
        self._close_open_apps(close_ts)
        self._close_open_sites(close_ts)

    def shutdown(self, now_ts: float | None = None) -> None:
        ts = now_ts if now_ts is not None else time.time()
        self._close_active_focus(ts)
        self._close_all_open_intervals(ts)
        self.db.update_heartbeat(
            pid=self.pid,
            started_ts=self.started_ts,
            last_beat_ts=ts,
            status="stopped",
        )

    def _sync_open_apps(self, now_ts: float, open_apps: dict[str, tuple[str, int]]) -> None:
        filtered = {
            app: info for app, info in open_apps.items() if app.lower() not in self.ignored_apps
        }
        for app in list(self.open_app_ids.keys()):
            if app not in filtered:
                iv_id = self.open_app_ids.pop(app)
                self.db.touch_app_interval(iv_id, now_ts, 0, close=True)
        touch_needed = (now_ts - self.last_flush_ts) >= self.flush_interval_sec
        for app, (display_name, win_count) in filtered.items():
            if app not in self.open_app_ids:
                cat = self.db.match_category(self.rules, app, None, "")
                iv_id = self.db.open_app_interval(
                    app_name=app,
                    app_display=display_name,
                    start_ts=now_ts,
                    max_windows=win_count,
                    category=cat,
                )
                self.open_app_ids[app] = iv_id
            elif touch_needed:
                self.db.touch_app_interval(self.open_app_ids[app], now_ts, win_count, close=False)

    def _sync_open_tabs(
        self, now_ts: float, tabs: list[BrowserTabInfo] | None
    ) -> None:
        if tabs is None:
            return
        by_domain: dict[str, BrowserTabInfo] = {}
        for t in tabs:
            if not t.domain or t.domain.lower() in self.ignored_domains:
                continue
            if t.domain.startswith("about:"):
                continue
            if t.domain not in by_domain or t.is_selected:
                by_domain[t.domain] = t

        for dom in list(self.open_site_ids.keys()):
            if dom not in by_domain:
                iv_id, _, _, _ = self.open_site_ids.pop(dom)
                self.db.touch_site_interval(iv_id, now_ts, close=True)

        touch_needed = (now_ts - self.last_flush_ts) >= self.flush_interval_sec
        for dom, tab in by_domain.items():
            if dom not in self.open_site_ids:
                iv_id = self.db.open_site_interval(
                    site_domain=dom,
                    site_url=tab.url,
                    page_title=tab.page_title,
                    browser=tab.browser,
                    start_ts=now_ts,
                )
                self.open_site_ids[dom] = (iv_id, tab.url, tab.page_title, tab.browser)
            elif touch_needed:
                iv_id = self.open_site_ids[dom][0]
                self.db.touch_site_interval(iv_id, now_ts, close=False)

    def _apply_idle_deduction(self, now_ts: float) -> float:
        """Deduct pre-threshold idle time from the preceding active session when transitioning to idle.

        Returns the split timestamp at which the idle period began.
        """
        af = self.active_focus
        if af is None or af.was_idle or not self.deduct_idle_threshold:
            return now_ts
        since_input = (
            max(0.0, now_ts - self._last_input_ts)
            if self._last_input_ts is not None
            else self.idle_threshold_sec
        )
        deduct = min(af.active_sec, self.idle_threshold_sec, since_input)
        if deduct <= 0.0:
            return now_ts
        af.active_sec = max(0.0, af.active_sec - deduct)
        af.idle_sec = min(max(0.0, af.last_ts - af.start_ts), af.idle_sec + deduct)
        af.dirty = True
        return max(af.start_ts, now_ts - deduct)

    def step(
        self,
        snap: SystemActivitySnapshot,
        open_tabs: list[BrowserTabInfo] | None = None,
    ) -> None:
        now_ts = snap.timestamp
        self.reload_config(now_ts)

        # Track last observed active-input timestamp for accurate idle deduction
        if self._last_input_ts is None or snap.idle_seconds < self._prev_idle_sec or snap.idle_seconds <= self.poll_interval_sec:
            self._last_input_ts = max(0.0, now_ts - min(snap.idle_seconds, self.poll_interval_sec))
        self._prev_idle_sec = snap.idle_seconds

        # Detect system suspend / clock jump
        if self.last_step_ts is not None:
            dt = now_ts - self.last_step_ts
            if dt > self.gap_split_sec:
                split_ts = self.last_step_ts + self.poll_interval_sec
                self._close_active_focus(split_ts)
                self._close_all_open_intervals(split_ts)
                dt = self.poll_interval_sec
            elif dt < 0:
                dt = self.poll_interval_sec
        else:
            dt = self.poll_interval_sec

        self.last_step_ts = now_ts

        # User-initiated tracking pause
        if self.tracking_paused:
            self._close_active_focus(now_ts)
            self._close_all_open_intervals(now_ts)
            self._maybe_heartbeat(now_ts, None, None, "Paused by user", status="paused")
            return

        # Open apps tracking (close immediately if disabled at runtime)
        if self.track_open_windows:
            self._sync_open_apps(now_ts, snap.open_apps)
        elif self.open_app_ids:
            self._close_open_apps(now_ts)

        # Open browser tabs tracking (close immediately if disabled at runtime)
        if self.track_open_tabs:
            if open_tabs is not None:
                self._sync_open_tabs(now_ts, open_tabs)
            elif (now_ts - self.last_tab_poll_ts) >= 5.0:
                self.last_tab_poll_ts = now_ts
                ff_open = any(is_firefox_family_app(a) for a in snap.open_apps)
                if ff_open:
                    self._sync_open_tabs(now_ts, self.browser.get_open_firefox_tabs())
                elif self.open_site_ids:
                    self._sync_open_tabs(now_ts, [])
        elif self.open_site_ids:
            self._close_open_sites(now_ts)

        # Pause active focus tracking while screen is locked
        if snap.is_locked:
            self._close_active_focus(now_ts)
            self._maybe_heartbeat(now_ts, None, None, "Screen locked", status="locked")
            return

        # Active window focus tracking
        aw = snap.active_window
        if aw is None or aw.app_name.lower() in self.ignored_apps:
            self._close_active_focus(now_ts)
            self._maybe_heartbeat(now_ts, None, None, None)
            return

        is_idle = snap.idle_seconds >= self.idle_threshold_sec
        site_domain: str | None = None
        site_url: str | None = None
        page_title: str | None = None

        if aw.is_browser and self.track_browser_urls:
            site_domain, site_url, page_title = self.browser.resolve_active_browser_page(
                aw.app_name, aw.window_title
            )
            if site_domain and site_domain.lower() in self.ignored_domains:
                self._close_active_focus(now_ts)
                self._maybe_heartbeat(now_ts, aw.app_display, None, "Ignored domain")
                return

        category = self.db.match_category(self.rules, aw.app_name, site_domain, aw.window_title)

        af = self.active_focus
        same_context = (
            af is not None
            and af.app_name == aw.app_name
            and af.window_title == aw.window_title
            and af.was_idle == is_idle
            and (
                af.site_domain == site_domain
                or (af.site_domain is None and site_domain is not None)
                or (af.site_domain is not None and site_domain is None)
            )
        )

        if same_context and af is not None:
            af.last_ts = now_ts
            if is_idle:
                af.idle_sec += dt
            else:
                af.active_sec += dt
            if site_domain and not af.site_domain:
                af.site_domain = site_domain
                af.category = category
            if site_url and not af.site_url:
                af.site_url = site_url
            if page_title and not af.page_title:
                af.page_title = page_title
            af.dirty = True
            if (now_ts - self.last_flush_ts) >= self.flush_interval_sec:
                self._flush_active_focus(force=False)
        else:
            split_start = now_ts
            if af is not None:
                if is_idle and not af.was_idle:
                    split_start = self._apply_idle_deduction(now_ts)
                self._close_active_focus(now_ts)
            if is_idle and split_start < now_ts:
                start_ts = split_start
                init_active = 0.0
                init_idle = now_ts - start_ts
            else:
                start_ts = max(0.0, now_ts - min(dt, self.poll_interval_sec))
                init_active = 0.0 if is_idle else (now_ts - start_ts)
                init_idle = (now_ts - start_ts) if is_idle else 0.0
            sid = self.db.insert_focus_session(
                start_ts=start_ts,
                end_ts=now_ts,
                active_sec=init_active,
                idle_sec=init_idle,
                app_name=aw.app_name,
                app_display=aw.app_display,
                window_title=aw.window_title,
                is_browser=aw.is_browser,
                site_domain=site_domain,
                site_url=site_url,
                page_title=page_title,
                category=category,
                was_idle=is_idle,
            )
            self.active_focus = ActiveFocusState(
                session_id=sid,
                start_ts=start_ts,
                last_ts=now_ts,
                active_sec=init_active,
                idle_sec=init_idle,
                app_name=aw.app_name,
                app_display=aw.app_display,
                window_title=aw.window_title,
                is_browser=aw.is_browser,
                site_domain=site_domain,
                site_url=site_url,
                page_title=page_title,
                category=category,
                was_idle=is_idle,
                dirty=False,
            )

        self._maybe_heartbeat(now_ts, aw.app_display, site_domain, aw.window_title)

    def _maybe_heartbeat(
        self,
        now_ts: float,
        app_display: str | None,
        site_domain: str | None,
        title: str | None,
        status: str = "running",
    ) -> None:
        if (now_ts - self.last_flush_ts) >= self.flush_interval_sec or self.last_flush_ts == 0.0:
            self.last_flush_ts = now_ts
            self.db.update_heartbeat(
                pid=self.pid,
                started_ts=self.started_ts,
                last_beat_ts=now_ts,
                status=status,
                current_app=app_display,
                current_domain=site_domain,
                current_title=title[:200] if title else None,
            )
