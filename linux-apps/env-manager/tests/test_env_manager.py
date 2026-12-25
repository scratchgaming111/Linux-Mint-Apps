"""Unit and offscreen GUI tests for Env Manager."""

from __future__ import annotations

import io
from contextlib import redirect_stdout
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from env_manager import cli
from env_manager.env_io import (
    ensure_gitignore_protects_env,
    mask_value,
    parse_env_text,
    render_env_example,
    render_env_text,
    render_shell_exports,
    scan_env_files,
)
from env_manager.store import EnvStore
from env_manager.testers import detect_provider, test_api_key


class TestEnvIO(unittest.TestCase):
    def test_parse_render_roundtrip_and_mask(self) -> None:
        raw = (
            "# Comment\n"
            "SIMPLE=abc123\n"
            'export QUOTED="hello world"\n'
            "SINGLE='a#b=c'\n"
            "TRAILING=val # inline note\n"
        )
        parsed = parse_env_text(raw)
        self.assertEqual(parsed["SIMPLE"], "abc123")
        self.assertEqual(parsed["QUOTED"], "hello world")
        self.assertEqual(parsed["SINGLE"], "a#b=c")
        self.assertEqual(parsed["TRAILING"], "val")

        rendered = render_env_text(parsed, header="Test Header")
        self.assertEqual(parse_env_text(rendered), parsed)

        ex = render_env_example(parsed)
        self.assertEqual(parse_env_text(ex)["SIMPLE"], "")
        self.assertIn("export QUOTED='hello world'", render_shell_exports(parsed))
        self.assertNotIn("secret12345", mask_value("my_super_secret12345"))
        self.assertTrue(mask_value("my_super_secret12345").endswith("2345"))

    def test_scan_and_gitignore_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = root / "stock-app"
            app.mkdir()
            (app / ".env.example").write_text("FINNHUB_API_KEY=\n", encoding="utf-8")
            (app / ".env").write_text("FINNHUB_API_KEY=real_val\n", encoding="utf-8")

            found = scan_env_files(root)
            self.assertEqual(len(found), 2)
            self.assertTrue(any(f.is_template for f in found))
            self.assertTrue(any(not f.is_template for f in found))

            self.assertTrue(ensure_gitignore_protects_env(app))
            gi = (app / ".gitignore").read_text(encoding="utf-8")
            self.assertIn(".env", gi)
            self.assertIn("!.env.example", gi)
            self.assertFalse(ensure_gitignore_protects_env(app))


class TestEnvStore(unittest.TestCase):
    def test_global_profile_inherit_override_symlink_and_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = EnvStore(
                config_dir=root / "cfg",
                generated_dir=root / "gen",
                allow_keyring=False,
            )
            store.set_key("FINNHUB_API_KEY", "global_finnhub_123")
            store.set_key("GITHUB_TOKEN", "ghp_global_token_999")
            self.assertEqual(stat.S_IMODE(os.stat(store.fallback_path).st_mode), 0o600)

            proj_dir = root / "my-proj"
            prof = store.ensure_profile("my-proj", project_dir=str(proj_dir), link_mode="symlink")
            prof.global_keys = ["FINNHUB_API_KEY"]
            store.save()
            store.set_key("CUSTOM_KEY", "local_only_456", profile="my-proj")

            resolved = store.resolve_env("my-proj")
            self.assertEqual(resolved, {"FINNHUB_API_KEY": "global_finnhub_123", "CUSTOM_KEY": "local_only_456"})

            # Sync symlink mode
            res = store.sync_profile("my-proj")
            self.assertIsNotNone(res.target_path)
            assert res.target_path is not None
            self.assertTrue(res.target_path.is_symlink())
            self.assertTrue(res.gitignore_updated)
            self.assertEqual(parse_env_text(res.target_path.read_text(encoding="utf-8"))["CUSTOM_KEY"], "local_only_456")

            # Override global key inside profile
            store.set_key("FINNHUB_API_KEY", "override_999", profile="my-proj")
            self.assertEqual(store.get_key("FINNHUB_API_KEY", profile="my-proj"), "override_999")
            self.assertEqual(store.get_key("FINNHUB_API_KEY"), "global_finnhub_123")

            # Write mode + export example
            prof.link_mode = "write"
            store.save()
            res_w = store.sync_profile("my-proj")
            assert res_w.target_path is not None
            self.assertFalse(res_w.target_path.is_symlink())
            self.assertEqual(stat.S_IMODE(os.stat(res_w.target_path).st_mode), 0o600)

            ex = store.export_example("my-proj")
            self.assertEqual(parse_env_text(ex.read_text(encoding="utf-8"))["FINNHUB_API_KEY"], "")

            # CLI run injects into child process
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.cmd_run(store, ["--", sys.executable, "-c", "import os; print(os.environ['CUSTOM_KEY'])"], profile="my-proj")
            self.assertEqual(rc, 0)


class TestApiTesters(unittest.TestCase):
    def test_detect_provider(self) -> None:
        self.assertEqual(detect_provider("FINNHUB_API_KEY"), "finnhub")
        self.assertEqual(detect_provider("TWELVE_DATA_API_KEY"), "twelvedata")
        self.assertEqual(detect_provider("GITHUB_TOKEN"), "github")
        self.assertEqual(detect_provider("OPENAI_API_KEY"), "openai")
        self.assertEqual(detect_provider("ANTHROPIC_API_KEY"), "anthropic")
        self.assertEqual(detect_provider("GEMINI_API_KEY"), "gemini")
        self.assertEqual(detect_provider("MY_RANDOM_VAR"), "format")

    def test_live_testers_mocked_and_redacted(self) -> None:
        session = MagicMock()
        r_ok = MagicMock(status_code=200, reason="OK")
        r_ok.json.return_value = {"login": "alice"}
        session.get.return_value = r_ok

        res = test_api_key("GITHUB_TOKEN", "ghp_secretValue12345", session=session)
        self.assertTrue(res.ok)
        self.assertIn("@alice", res.message)
        self.assertNotIn("ghp_secretValue12345", res.message)

        # Finnhub 200 soft error must fail & redact token
        r_soft = MagicMock(status_code=200, reason="OK")
        r_soft.json.return_value = {"error": "Invalid API key secretFh999"}
        session.get.return_value = r_soft
        res2 = test_api_key("FINNHUB_API_KEY", "secretFh999", session=session)
        self.assertFalse(res2.ok)
        self.assertNotIn("secretFh999", res2.message)

        # Empty key fails immediately
        self.assertFalse(test_api_key("OPENAI_API_KEY", "").ok)


class TestGuiOffscreen(unittest.TestCase):
    def test_gui_loads_pages_and_saves_key(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from env_manager.gui import MainWindow

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = EnvStore(config_dir=root / "cfg", generated_dir=root / "gen", allow_keyring=False)
            store.set_key("FINNHUB_API_KEY", "test_key_123456")
            store.ensure_profile("demo", project_dir=str(root / "demo"))

            win = MainWindow(store=store)
            win.switch_page("globals")
            self.assertEqual(win.globals_table.rowCount(), 1)
            self.assertNotIn("test_key_123456", win.globals_table.item(0, 1).text())
            win.switch_page("profiles")
            self.assertEqual(win.profile_list.count(), 1)
            win.switch_page("tester")
            self.assertGreaterEqual(win.test_saved_combo.count(), 2)
            win.switch_page("integrate")
            self.assertIn("env-manager run", win.integrate_text.toPlainText())
            win.close()
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
