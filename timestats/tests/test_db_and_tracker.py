"""Integration tests for Database, TrackerEngine, Exporters, and PyQt6 UI."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from timestats.browser_tracker import BrowserTabInfo, BrowserTracker
from timestats.config import migrate_legacy_db_if_needed
from timestats.daemon import TrackerEngine
from timestats.db import Database
from timestats.exporters import (
    export_json_bundle,
    export_open_intervals_csv,
    export_r_analysis_bundle,
    export_sessions_csv,
)
from timestats.x11_tracker import SystemActivitySnapshot, WindowSnapshot


class _StubBrowserTracker(BrowserTracker):
    def resolve_active_browser_page(self, app_name: str, window_title: str):
        if "YouTube" in window_title:
            return "youtube.com", "https://www.youtube.com/watch?v=abc", "StatQuest"
        if "arXiv" in window_title:
            return "arxiv.org", "https://arxiv.org/abs/1234", "arXiv Paper"
        return None, None, window_title


class TestDbAndTracker(unittest.TestCase):
    def test_engine_sessions_open_intervals_idle_and_sleep_gap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "test.db")
            engine = TrackerEngine(db=db, browser_tracker=_StubBrowserTracker(), flush_interval_sec=1.0)

            t0 = 1_765_400_000.0
            ff_win = WindowSnapshot(10, "firefox", "Firefox", "StatQuest - YouTube — Mozilla Firefox", 101, True)
            code_win = WindowSnapshot(20, "code", "VS Code", "model.R - VS Code", 102, False)
            open_both = {"firefox": ("Firefox", 1), "code": ("VS Code", 1)}
            tabs = [BrowserTabInfo("firefox", "https://www.youtube.com/watch?v=abc", "youtube.com", "StatQuest", True)]

            # 1. Focus Firefox for 3 ticks (0, +1, +2)
            for dt in (0.0, 1.0, 2.0):
                engine.step(SystemActivitySnapshot(t0 + dt, 0.0, ff_win, open_both), open_tabs=tabs)

            # 2. Switch focus to VS Code while Firefox stays open in background
            for dt in (3.0, 4.0, 5.0):
                engine.step(SystemActivitySnapshot(t0 + dt, 0.0, code_win, open_both), open_tabs=tabs)

            # 3. Idle tick on VS Code (idle_seconds = 150 >= 120)
            engine.step(SystemActivitySnapshot(t0 + 6.0, 150.0, code_win, open_both), open_tabs=tabs)

            # 4. Simulate laptop sleep gap (+500s) -> must NOT count 500s as active usage
            engine.step(SystemActivitySnapshot(t0 + 506.0, 0.0, code_win, {"code": ("VS Code", 1)}), open_tabs=[])
            engine.shutdown(t0 + 507.0)

            active_sessions = db.query_focus_sessions(exclude_idle=True)
            all_sessions = db.query_focus_sessions(exclude_idle=False)
            self.assertGreaterEqual(len(active_sessions), 3)
            self.assertGreater(len(all_sessions), len(active_sessions))

            # Total active duration should be ~7s, nowhere near 500s
            total_active = sum(float(s["active_sec"]) for s in active_sessions)
            self.assertLess(total_active, 20.0)
            self.assertGreater(total_active, 4.0)

            ff_sess = [s for s in active_sessions if s["app_name"] == "firefox"]
            self.assertEqual(len(ff_sess), 1)
            self.assertEqual(ff_sess[0]["site_domain"], "youtube.com")
            self.assertEqual(ff_sess[0]["category"], "Media & Video")

            open_ivs = db.query_app_open_intervals()
            ff_open = [iv for iv in open_ivs if iv["app_name"] == "firefox"]
            self.assertEqual(len(ff_open), 1)
            # Firefox stayed open during VS Code ticks too (t0 -> t0+7s)
            self.assertGreaterEqual(float(ff_open[0]["duration_sec"]), 6.0)

            site_ivs = db.query_site_open_intervals()
            self.assertEqual(len(site_ivs), 1)
            self.assertEqual(site_ivs[0]["site_domain"], "youtube.com")

            # Test Exports
            out_dir = Path(td) / "exports"
            csv_p = export_sessions_csv(active_sessions, out_dir / "sessions.csv")
            open_p = export_open_intervals_csv(open_ivs, out_dir / "open.csv")
            json_p = export_json_bundle(active_sessions, open_ivs, site_ivs, out_dir / "bundle.json")
            r_s, r_o, r_script = export_r_analysis_bundle(active_sessions, open_ivs, out_dir / "r_bundle")
            self.assertTrue(csv_p.exists() and csv_p.stat().st_size > 50)
            self.assertTrue(open_p.exists() and open_p.stat().st_size > 50)
            self.assertTrue(json_p.exists() and json_p.stat().st_size > 50)
            self.assertTrue(r_s.exists() and r_o.exists() and r_script.exists())

    def test_recategorize_all(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "cat.db")
            db.insert_focus_session(
                start_ts=1000.0,
                end_ts=1060.0,
                active_sec=60.0,
                idle_sec=0.0,
                app_name="firefox",
                app_display="Firefox",
                window_title="Unknown Portal",
                is_browser=True,
                site_domain="myuni.edu",
                site_url="https://myuni.edu",
                page_title="Portal",
                category="Other",
            )
            db.add_category_rule(1, "domain", "myuni.edu", "Academic & Stats")
            updated = db.recategorize_all()
            self.assertEqual(updated, 1)
            sess = db.query_focus_sessions()
            self.assertEqual(sess[0]["category"], "Academic & Stats")

    def test_qt_main_window_offscreen(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "ui.db")
            now = 1_765_400_000.0
            for i in range(6):
                db.insert_focus_session(
                    start_ts=now + i * 120,
                    end_ts=now + i * 120 + 90,
                    active_sec=90.0,
                    idle_sec=0.0,
                    app_name="firefox" if i % 2 == 0 else "code",
                    app_display="Firefox" if i % 2 == 0 else "VS Code",
                    window_title="Stats Page" if i % 2 == 0 else "analysis.R",
                    is_browser=(i % 2 == 0),
                    site_domain="arxiv.org" if i % 2 == 0 else None,
                    site_url="https://arxiv.org/abs/1" if i % 2 == 0 else None,
                    page_title="Stats Page" if i % 2 == 0 else None,
                    category="Academic & Stats" if i % 2 == 0 else "Coding & Dev",
                )
            db.set_setting("autorun_desired", "false")

            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            from PyQt6.QtWidgets import QApplication
            from timestats.ui.main_window import MainWindow

            app = QApplication.instance() or QApplication([])
            win = MainWindow(db=db)
            win.range_combo.setCurrentIndex(4)  # All Time
            win.refresh_all()
            self.assertEqual(win.stack.count(), 8)
            for idx in range(win.stack.count()):
                win._switch_tab(idx)
                win.stack.widget(idx).repaint()
            # Exercise WebsitesTab selection preservation across refresh
            win._switch_tab(6)
            self.assertGreater(win.websites_tab.domain_table.rowCount(), 0)
            win.websites_tab.domain_table.selectRow(0)
            sel_before = win.websites_tab._selected_domain()
            win.refresh_all()
            self.assertEqual(win.websites_tab._selected_domain(), sel_before)
            # Yesterday should be detected as static historical range
            win.range_combo.setCurrentIndex(1)
            self.assertTrue(win._is_static_historical_range())
            # Exercise all 4 dedicated graph sub-tabs in GraphsTab
            for sub_idx in range(win.graphs_tab.graph_tabs.count()):
                win.graphs_tab.graph_tabs.setCurrentIndex(sub_idx)
                win.graphs_tab.graph_tabs.currentWidget().repaint()
            win.close()
            app.processEvents()

    def test_legacy_chronostat_db_migration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            old_xdg = os.environ.get("XDG_DATA_HOME")
            os.environ["XDG_DATA_HOME"] = td
            try:
                legacy_path = Path(td) / "chronostat" / "chronostat.db"
                legacy_db = Database(legacy_path)
                legacy_db.insert_focus_session(
                    start_ts=1000.0,
                    end_ts=1120.0,
                    active_sec=120.0,
                    idle_sec=0.0,
                    app_name="rstudio",
                    app_display="RStudio",
                    window_title="hw1.R",
                    is_browser=False,
                    site_domain=None,
                    site_url=None,
                    page_title=None,
                    category="Academic & Stats",
                )
                target_path = Path(td) / "timestats" / "timestats.db"
                migrate_legacy_db_if_needed(target_path)
                self.assertTrue(target_path.exists())
                migrated = Database(target_path)
                sessions = migrated.query_focus_sessions()
                self.assertEqual(len(sessions), 1)
                self.assertEqual(sessions[0]["app_name"], "rstudio")
            finally:
                if old_xdg is not None:
                    os.environ["XDG_DATA_HOME"] = old_xdg
                else:
                    os.environ.pop("XDG_DATA_HOME", None)

    def test_open_interval_filters_goals_and_maintenance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "filt.db")
            iv_ff = db.open_app_interval(
                app_name="firefox", app_display="Firefox", start_ts=100.0, max_windows=1, category="Research & Docs"
            )
            db.touch_app_interval(iv_ff, 200.0, 1, close=True)
            iv_code = db.open_app_interval(
                app_name="code", app_display="VS Code", start_ts=100.0, max_windows=1, category="Coding & Dev"
            )
            db.touch_app_interval(iv_code, 220.0, 1, close=True)

            s_yt = db.open_site_interval(
                site_domain="youtube.com", site_url="https://youtube.com", page_title="YouTube", browser="firefox", start_ts=100.0
            )
            db.touch_site_interval(s_yt, 160.0, close=True)
            s_gh = db.open_site_interval(
                site_domain="github.com", site_url="https://github.com", page_title="GitHub", browser="firefox", start_ts=100.0
            )
            db.touch_site_interval(s_gh, 190.0, close=True)

            # Scope & category filters on app_open_intervals
            self.assertEqual(len(db.query_app_open_intervals(only_browsers=True)), 1)
            self.assertEqual(db.query_app_open_intervals(only_browsers=False)[0]["app_name"], "code")
            self.assertEqual(db.query_app_open_intervals(category_filter="Coding & Dev")[0]["app_name"], "code")

            # Scope & category filters on site_open_intervals
            self.assertEqual(db.query_site_open_intervals(only_browsers=False), [])
            yt_only = db.query_site_open_intervals(category_filter="Media & Video")
            self.assertEqual(len(yt_only), 1)
            self.assertEqual(yt_only[0]["site_domain"], "youtube.com")

            # Goals CRUD
            db.set_category_goal("Coding & Dev", "min", 90.0)
            db.set_category_goal("Media & Video", "max", 20.0)
            goals = db.get_category_goals()
            self.assertEqual(len(goals), 2)
            db.delete_category_goal("Media & Video")
            self.assertEqual(len(db.get_category_goals()), 1)

            # Maintenance: integrity, backup, purge ignored, vacuum
            ok, _ = db.check_integrity()
            self.assertTrue(ok)
            bak = db.backup_to(Path(td) / "backup.db")
            self.assertTrue(bak.exists())
            db.add_ignored_item("domain", "youtube.com")
            purged = db.purge_ignored()
            self.assertEqual(purged["site_open_intervals"], 1)
            before, after = db.vacuum()
            self.assertGreater(before, 0)
            self.assertGreater(after, 0)

    def test_idle_deduction_runtime_disable_and_lock_pause(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "deduct.db")
            db.set_setting("idle_threshold_sec", "120.0")
            db.set_setting("deduct_idle_threshold", "true")
            engine = TrackerEngine(db=db, browser_tracker=_StubBrowserTracker(), flush_interval_sec=1.0)

            t0 = 1_765_410_000.0
            win = WindowSnapshot(1, "waterfox", "Waterfox", "arXiv Paper — Waterfox", 201, True)
            open_apps = {"waterfox": ("Waterfox", 1)}
            tabs = [BrowserTabInfo("waterfox", "https://arxiv.org/abs/1234", "arxiv.org", "arXiv Paper", True)]

            # Active for 180s (t0 .. t0+179), then idle climbs from 0..120 over t0+180..t0+300
            for sec in range(0, 180, 1):
                engine.step(SystemActivitySnapshot(t0 + sec, 0.0, win, open_apps), open_tabs=tabs)
            for idle_s in range(1, 121):
                engine.step(SystemActivitySnapshot(t0 + 179 + idle_s, float(idle_s), win, open_apps), open_tabs=tabs)

            # Screen lock pauses active focus tracking
            engine.step(SystemActivitySnapshot(t0 + 305.0, 0.0, win, open_apps, is_locked=True), open_tabs=tabs)
            self.assertIsNone(engine.active_focus)

            # Disabling track_open_windows & track_open_tabs at runtime closes open intervals immediately
            db.set_setting("track_open_windows", "false")
            db.set_setting("track_open_tabs", "false")
            engine.reload_config(t0 + 320.0, force=True)
            engine.step(SystemActivitySnapshot(t0 + 321.0, 0.0, win, open_apps, is_locked=False))
            self.assertEqual(engine.open_app_ids, {})
            self.assertEqual(engine.open_site_ids, {})
            engine.shutdown(t0 + 322.0)

            active_sess = db.query_focus_sessions(exclude_idle=True)
            # First session had 299s total wall, 120s deducted at idle threshold -> ~180s active
            self.assertGreaterEqual(len(active_sess), 1)
            first_active = float(active_sess[0]["active_sec"])
            self.assertGreaterEqual(first_active, 175.0)
            self.assertLessEqual(first_active, 185.0)

            app_ivs = db.query_app_open_intervals()
            self.assertTrue(all(iv["is_open"] == 0 for iv in app_ivs))
            site_ivs = db.query_site_open_intervals()
            self.assertTrue(all(iv["is_open"] == 0 for iv in site_ivs))


if __name__ == "__main__":
    unittest.main()
