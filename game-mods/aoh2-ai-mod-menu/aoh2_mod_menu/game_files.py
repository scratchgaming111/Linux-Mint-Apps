"""Safe inspector and backup-protected editor for Age of History II game data files."""
from __future__ import annotations

import datetime
import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

def find_default_game_dir() -> Path:
    candidates = [
        Path.home() / ".steam/steam/steamapps/common/AoCII",
        Path.home() / ".local/share/Steam/steamapps/common/AoCII",
        Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/AoCII",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


DEFAULT_GAME_DIR = find_default_game_dir()
BACKUP_ROOT = Path.home() / ".local/share/aoh2-ai-mod-menu/backups"


class GameFilesManager:
    def __init__(self, game_dir: Path = DEFAULT_GAME_DIR, backup_dir: Path = BACKUP_ROOT):
        self.game_dir = Path(game_dir).resolve()
        self.backup_dir = Path(backup_dir)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def resolve_safe_path(self, rel_path: str) -> Path:
        candidate = (self.game_dir / rel_path.lstrip("/")).resolve()
        if self.game_dir not in candidate.parents and candidate != self.game_dir:
            raise ValueError(f"Path escapes game directory: {rel_path}")
        return candidate

    def list_editable_files(self) -> List[str]:
        """List human-readable JSON/config files inside AoCII/game, AoCII/map, and root."""
        results: List[str] = []
        root_candidates = ["config.ini"]
        for name in root_candidates:
            if (self.game_dir / name).is_file():
                results.append(name)

        game_sub = self.game_dir / "game"
        if game_sub.is_dir():
            for top_json in sorted(game_sub.glob("*.json")):
                results.append(str(top_json.relative_to(self.game_dir)))
            for sub in ("terrain_types", "religions", "alliance_names"):
                sub_dir = game_sub / sub
                if sub_dir.is_dir():
                    for p in sorted(sub_dir.iterdir()):
                        if p.is_file() and p.name != "Age_of_Civilizations":
                            results.append(str(p.relative_to(self.game_dir)))

        map_dir = self.game_dir / "map"
        if map_dir.is_dir():
            for p in sorted(map_dir.glob("*.json")):
                results.append(str(p.relative_to(self.game_dir)))
            for scen_info in sorted(map_dir.glob("*/scenarios/*/*.json")):
                results.append(str(scen_info.relative_to(self.game_dir)))

        return results

    def read_file(self, rel_path: str, max_chars: int = 24000) -> Dict[str, Any]:
        p = self.resolve_safe_path(rel_path)
        if not p.is_file():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        text = p.read_text(encoding="utf-8", errors="replace")
        truncated = len(text) > max_chars
        return {
            "ok": True,
            "path": rel_path,
            "size": len(text),
            "truncated": truncated,
            "content": text[:max_chars],
        }

    def backup_file(self, rel_path: str) -> Path:
        src = self.resolve_safe_path(rel_path)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe_name = rel_path.replace("/", "__")
        dst = self.backup_dir / f"{ts}__{safe_name}"
        if src.exists():
            shutil.copy2(src, dst)
            meta = {"rel_path": rel_path, "created": ts, "existed": True}
        else:
            dst.write_text("", encoding="utf-8")
            meta = {"rel_path": rel_path, "created": ts, "existed": False}
        (self.backup_dir / f"{dst.name}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        return dst

    def write_file_full(self, rel_path: str, content: str, validate_json: bool = True) -> Dict[str, Any]:
        p = self.resolve_safe_path(rel_path)
        if validate_json and p.suffix.lower() == ".json":
            try:
                json.loads(content)
            except json.JSONDecodeError as exc:
                return {
                    "ok": False,
                    "error": f"Invalid JSON in {rel_path} (line {exc.lineno}, col {exc.colno}): {exc.msg}",
                }
        p.parent.mkdir(parents=True, exist_ok=True)
        backup_path = self.backup_file(rel_path)
        p.write_text(content, encoding="utf-8")
        return {"ok": True, "path": rel_path, "backup": str(backup_path)}

    def edit_file_replace(self, rel_path: str, find_text: str, replace_text: str) -> Dict[str, Any]:
        p = self.resolve_safe_path(rel_path)
        if not p.is_file():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        original = p.read_text(encoding="utf-8", errors="replace")
        if find_text not in original:
            return {"ok": False, "error": f"Target text not found in {rel_path}"}
        count = original.count(find_text)
        if count > 1:
            return {
                "ok": False,
                "error": f"Target text matched {count} times in {rel_path}; provide more surrounding context.",
            }
        updated = original.replace(find_text, replace_text, 1)
        if p.suffix.lower() == ".json":
            try:
                json.loads(updated)
            except json.JSONDecodeError as exc:
                return {
                    "ok": False,
                    "error": f"Edit would produce invalid JSON in {rel_path} (line {exc.lineno}, col {exc.colno}): {exc.msg}",
                }
        backup_path = self.backup_file(rel_path)
        p.write_text(updated, encoding="utf-8")
        return {
            "ok": True,
            "path": rel_path,
            "backup": str(backup_path),
        }

    def list_backups(self, limit: int = 40) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for meta_file in sorted(self.backup_dir.glob("*.meta.json"), reverse=True):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                backup_file = self.backup_dir / meta_file.name[: -len(".meta.json")]
                if backup_file.exists():
                    meta["backup_path"] = str(backup_file)
                    meta["backup_name"] = backup_file.name
                    items.append(meta)
            except Exception:
                continue
            if len(items) >= limit:
                break
        return items

    def restore_backup(self, backup_path: str) -> Dict[str, Any]:
        bp = Path(backup_path)
        meta_path = Path(f"{backup_path}.meta.json")
        if not bp.exists() or not meta_path.exists():
            return {"ok": False, "error": "Backup file or metadata not found"}
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        dst = self.resolve_safe_path(meta["rel_path"])
        if meta.get("existed", True):
            shutil.copy2(bp, dst)
        elif dst.exists():
            dst.unlink()
        return {"ok": True, "restored": meta["rel_path"]}

    def set_windowed_mode(self, width: int = 1600, height: int = 900, fullscreen: bool = False) -> Dict[str, Any]:
        cfg = self.read_config_ini()
        cfg["WIDTH"] = str(int(width))
        cfg["HEIGHT"] = str(int(height))
        cfg["FULLSCREEN"] = "true" if fullscreen else "false"
        cfg.setdefault("ANTIALIASING", "2")
        cfg.setdefault("VSYNC", "true")
        content = "\n".join(f"{k}={v}" for k, v in cfg.items()) + "\n"
        return self.write_file_full("config.ini", content, validate_json=False)

    def read_config_ini(self) -> Dict[str, str]:
        p = self.game_dir / "config.ini"
        out: Dict[str, str] = {}
        if not p.is_file():
            return out
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                out[k.strip().upper()] = v.strip()
        return out
