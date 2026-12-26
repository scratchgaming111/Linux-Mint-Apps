"""Unit tests for clip-vault encrypted store."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from clip_vault.store import ClipVaultStore, VaultLockedError, is_sensitive_text


class ClipVaultTests(unittest.TestCase):
    def test_sensitive_detection(self) -> None:
        self.assertTrue(is_sensitive_text("sk-1234567890abcdefghijklmno"))
        self.assertTrue(is_sensitive_text("ghp_1234567890abcdefghijklmnop"))
        self.assertTrue(is_sensitive_text("password = supersecretvalue"))
        self.assertFalse(is_sensitive_text("just a normal shopping list"))

    def test_encrypt_dedup_pin_and_snippets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = ClipVaultStore(data_dir=Path(td))
            id1 = store.add_text("hello world", tags="greeting")
            id2 = store.add_text("hello world")
            self.assertEqual(id1, id2)

            # Verify plaintext does not appear in SQLite file on disk
            raw_db = store.db_path.read_bytes()
            self.assertNotIn(b"hello world", raw_db)

            secret_id = store.add_text("sk-abcdefghijklmnopqrstuvwxyz")
            clips = store.list_clips()
            self.assertEqual(len(clips), 2)
            secret_entry = [c for c in clips if c.id == secret_id][0]
            self.assertTrue(secret_entry.sensitive)
            self.assertIsNotNone(secret_entry.expires_at)

            store.set_pinned(id1, True)
            removed = store.clear_unpinned()
            self.assertEqual(removed, 1)
            self.assertEqual(len(store.list_clips()), 1)

            sid = store.save_snippet("SSH Template", "ssh user@host", category="Dev", trigger="ssh")
            snips = store.list_snippets("ssh")
            self.assertEqual(len(snips), 1)
            self.assertEqual(snips[0].id, sid)
            self.assertNotIn(b"ssh user@host", store.db_path.read_bytes())
            store.close()

    def test_master_password_lock_unlock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = ClipVaultStore(data_dir=Path(td))
            store.add_text("top secret note")
            store.set_master_password("correct-horse-battery")
            self.assertTrue(store.is_password_protected)
            self.assertFalse(store.key_path.exists())

            store.lock()
            with self.assertRaises(VaultLockedError):
                store.list_clips()
            self.assertFalse(store.unlock("wrong-password"))
            self.assertTrue(store.unlock("correct-horse-battery"))
            self.assertEqual(store.list_clips()[0].text, "top secret note")

            # Revert back to keyfile mode
            store.set_master_password("")
            self.assertFalse(store.is_password_protected)
            self.assertTrue(store.key_path.exists())
            store.close()


if __name__ == "__main__":
    unittest.main()
