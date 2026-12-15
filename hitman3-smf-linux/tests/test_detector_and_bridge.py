from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from hitman3_smf.detector import (  # noqa: E402
    MIN_CHUNK_BYTES,
    REQUIRED_BASE_CHUNKS,
    inspect_hitman3_dir,
    parse_vdf,
    scan_all_installations,
)
from hitman3_smf.smf_bridge import provision_smf_workspace  # noqa: E402


def _make_fake_hitman3(
    root: Path,
    *,
    num_chunks: int = 30,
    include_exe: bool = True,
    include_launcher: bool = True,
    include_thumbs: bool = True,
    include_pkgdef: bool = True,
) -> Path:
    retail = root / "Retail"
    runtime = root / "Runtime"
    retail.mkdir(parents=True, exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)

    if include_launcher:
        (root / "Launcher.exe").write_bytes(b"MZ" + b"\x00" * 2048)
    if include_exe:
        (retail / "HITMAN3.exe").write_bytes(b"MZ" + b"\x00" * (MIN_CHUNK_BYTES + 1024))
    if include_thumbs:
        (retail / "thumbs.dat").write_bytes(b"\x00" * 1532)
    if include_pkgdef:
        (runtime / "packagedefinition.txt").write_bytes(b"\x00" * 4096)

    for idx in range(num_chunks):
        chunk = runtime / f"chunk{idx}.rpkg"
        with chunk.open("wb") as fh:
            fh.seek(MIN_CHUNK_BYTES)
            fh.write(b"\x00")

    return root


class DetectorTests(unittest.TestCase):
    def test_parse_vdf_libraryfolders_and_appmanifest(self) -> None:
        vdf = """
        "libraryfolders"
        {
            "0"
            {
                "path"      "/home/user/.steam/steam"
                "label"     ""
            }
            "1"
            {
                "path"      "/mnt/games/SteamLibrary"
            }
        }
        """
        parsed = parse_vdf(vdf)
        self.assertEqual(parsed["libraryfolders"]["0"]["path"], "/home/user/.steam/steam")
        self.assertEqual(parsed["libraryfolders"]["1"]["path"], "/mnt/games/SteamLibrary")

    def test_full_install_detected_as_full(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = _make_fake_hitman3(Path(tmp) / "HITMAN 3", num_chunks=len(REQUIRED_BASE_CHUNKS))
            manifest = {"AppState": {"StateFlags": "4", "BytesToDownload": "100", "BytesDownloaded": "100"}}
            inst = inspect_hitman3_dir(game_dir, source="steam", app_manifest=manifest)
            self.assertTrue(inst.is_full_install)
            self.assertEqual(inst.present_chunks, 30)
            self.assertEqual(inst.missing_reasons, [])

    def test_starter_pack_rejected_as_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # Starter pack only has chunk0 and chunk1
            game_dir = _make_fake_hitman3(Path(tmp) / "HITMAN 3", num_chunks=2)
            inst = inspect_hitman3_dir(game_dir, source="steam")
            self.assertFalse(inst.is_full_install)
            self.assertEqual(inst.present_chunks, 2)
            self.assertTrue(any("Incomplete Runtime chunks" in r for r in inst.missing_reasons))

    def test_incomplete_steam_download_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = _make_fake_hitman3(Path(tmp) / "HITMAN 3", num_chunks=30)
            manifest = {"AppState": {"StateFlags": "1026", "BytesToDownload": "1000", "BytesDownloaded": "500"}}
            inst = inspect_hitman3_dir(game_dir, source="steam", app_manifest=manifest)
            self.assertFalse(inst.is_full_install)
            self.assertTrue(any("StateFlags" in r for r in inst.missing_reasons))

    def test_scan_custom_library_vdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            steam_root = fake_home / ".steam" / "steam"
            extra_lib = Path(tmp) / "ExternalSteam"
            (steam_root / "steamapps").mkdir(parents=True)
            (extra_lib / "steamapps" / "common").mkdir(parents=True)
            (steam_root / "steamapps" / "libraryfolders.vdf").write_text(
                f'"libraryfolders"\n{{\n  "0" {{ "path" "{steam_root}" }}\n  "1" {{ "path" "{extra_lib}" }}\n}}\n',
                encoding="utf-8",
            )
            (extra_lib / "steamapps" / "appmanifest_1659040.acf").write_text(
                '"AppState"\n{\n  "StateFlags" "4"\n  "installdir" "HITMAN 3"\n}\n',
                encoding="utf-8",
            )
            _make_fake_hitman3(extra_lib / "steamapps" / "common" / "HITMAN 3", num_chunks=30)

            installs = scan_all_installations(home=fake_home)
            self.assertEqual(len(installs), 1)
            self.assertTrue(installs[0].is_full_install)
            self.assertEqual(installs[0].source, "steam")

    def test_provision_smf_workspace_normalizes_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = _make_fake_hitman3(Path(tmp) / "HITMAN 3", num_chunks=30)
            smf_dir = game_dir / "Simple Mod Framework"
            smf_dir.mkdir()
            # Pre-seed Windows-style config.json to verify migration
            (smf_dir / "config.json").write_text(
                json.dumps({"runtimePath": "..\\Runtime", "retailPath": "..\\Retail", "loadOrder": []}),
                encoding="utf-8",
            )
            inst = inspect_hitman3_dir(game_dir, source="custom")
            provisioned = provision_smf_workspace(inst)
            cfg = json.loads((provisioned / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["runtimePath"], "../Runtime")
            self.assertEqual(cfg["retailPath"], "../Retail")
            self.assertTrue((provisioned / "Mods").is_dir())
            self.assertTrue((provisioned / "compiled").is_symlink())
            self.assertTrue((provisioned / "Third-Party").is_symlink())


if __name__ == "__main__":
    unittest.main()
