"""Path discovery, backup-protected file manager, and HOI4 data reader."""
from __future__ import annotations

import datetime
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def find_default_game_dir() -> Path:
    candidates = [
        Path.home() / ".local/share/Steam/steamapps/common/Hearts of Iron IV",
        Path.home() / ".steam/steam/steamapps/common/Hearts of Iron IV",
        Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common/Hearts of Iron IV",
    ]
    for c in candidates:
        if c.is_dir():
            return c
    return candidates[0]


def find_default_data_dir() -> Path:
    candidates = [
        Path.home() / ".local/share/Paradox Interactive/Hearts of Iron IV",
        Path.home() / "Documents/Paradox Interactive/Hearts of Iron IV",
        Path.home() / ".var/app/com.valvesoftware.Steam/.local/share/Paradox Interactive/Hearts of Iron IV",
    ]
    for c in candidates:
        if c.is_dir():
            return c
    return candidates[0]


DEFAULT_GAME_DIR = find_default_game_dir()
DEFAULT_DATA_DIR = find_default_data_dir()
BACKUP_ROOT = Path.home() / ".local/share/hoi4-ai-mod-menu/backups"
COMPANION_MOD_ID = "hoi4_ai_mod_menu"


class HOI4FilesManager:
    def __init__(
        self,
        game_dir: Path = DEFAULT_GAME_DIR,
        data_dir: Path = DEFAULT_DATA_DIR,
        backup_dir: Path = BACKUP_ROOT,
    ):
        self.game_dir = Path(game_dir).resolve()
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir = Path(backup_dir)
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    @property
    def mod_root(self) -> Path:
        return self.data_dir / "mod"

    @property
    def companion_mod_dir(self) -> Path:
        return self.mod_root / COMPANION_MOD_ID

    @property
    def companion_mod_descriptor(self) -> Path:
        return self.mod_root / f"{COMPANION_MOD_ID}.mod"

    @property
    def run_script_path(self) -> Path:
        return self.data_dir / "ai_mod_run.txt"

    @property
    def dlc_load_path(self) -> Path:
        return self.data_dir / "dlc_load.json"

    @property
    def settings_path(self) -> Path:
        return self.data_dir / "settings.txt"

    def resolve_safe_path(self, rel_path: str) -> Path:
        """Resolve a path under data_dir (prefix 'data:') or game_dir (prefix 'game:' or default)."""
        raw = rel_path.strip()
        if raw.startswith("data:"):
            base = self.data_dir.resolve()
            sub = raw[len("data:"):].lstrip("/")
        elif raw.startswith("game:"):
            base = self.game_dir.resolve()
            sub = raw[len("game:"):].lstrip("/")
        else:
            base = self.data_dir.resolve()
            sub = raw.lstrip("/")
            if not (base / sub).exists() and (self.game_dir.resolve() / sub).exists():
                base = self.game_dir.resolve()
        candidate = (base / sub).resolve()
        if base not in candidate.parents and candidate != base:
            raise ValueError(f"Path escapes HOI4 directory: {rel_path}")
        return candidate

    def get_game_version(self) -> str:
        ls = self.game_dir / "launcher-settings.json"
        if not ls.is_file():
            return "unknown"
        try:
            data = json.loads(ls.read_text(encoding="utf-8", errors="replace"))
            return str(data.get("version") or data.get("rawVersion") or "unknown")
        except Exception:
            return "unknown"

    def get_raw_version_wildcard(self) -> str:
        ls = self.game_dir / "launcher-settings.json"
        if not ls.is_file():
            return "1.20.*"
        try:
            data = json.loads(ls.read_text(encoding="utf-8", errors="replace"))
            raw = str(data.get("rawVersion") or "1.20.0")
            parts = raw.split(".")
            if len(parts) >= 2:
                return f"{parts[0]}.{parts[1]}.*"
            return f"{raw}.*"
        except Exception:
            return "1.20.*"

    def list_country_tags(self) -> List[Tuple[str, str]]:
        """Return list of (TAG, Country Name) sorted with major nations first."""
        majors = ["GER", "USA", "SOV", "ENG", "FRA", "ITA", "JAP", "CHI", "POL", "CAN", "RAJ", "AST", "TUR", "BRA", "MEX", "SPR", "SWE", "HUN", "ROM", "FIN"]
        tags_file = self.game_dir / "common/country_tags/00_countries.txt"
        entries: Dict[str, str] = {}
        if tags_file.is_file():
            text = tags_file.read_text(encoding="utf-8", errors="replace")
            for m in re.finditer(r"^\s*([A-Z0-9]{3})\s*=\s*\"countries/([^\"]+)\.txt\"", text, flags=re.M):
                tag, name = m.group(1), m.group(2)
                entries[tag] = name
        result: List[Tuple[str, str]] = []
        for t in majors:
            if t in entries:
                result.append((t, entries[t]))
        for t in sorted(entries.keys()):
            if t not in majors:
                result.append((t, entries[t]))
        return result

    def read_country_history(self, tag: str) -> Dict[str, Any]:
        """Inspect a country's 1936 history file for AI recommendations."""
        tag = tag.strip().upper()
        hist_dir = self.game_dir / "history/countries"
        if not hist_dir.is_dir():
            return {"ok": False, "error": "history/countries directory not found"}
        matches = list(hist_dir.glob(f"{tag} - *.txt"))
        if not matches:
            matches = list(hist_dir.glob(f"{tag}*.txt"))
        if not matches:
            return {"ok": False, "error": f"No history file found for tag {tag}"}
        p = matches[0]
        txt = p.read_text(encoding="utf-8", errors="replace")
        cap_m = re.search(r"^\s*capital\s*=\s*(\d+)", txt, flags=re.M)
        res_m = re.search(r"^\s*set_research_slots\s*=\s*(\d+)", txt, flags=re.M)
        stab_m = re.search(r"^\s*set_stability\s*=\s*([0-9.]+)", txt, flags=re.M)
        ws_m = re.search(r"^\s*set_war_support\s*=\s*([0-9.]+)", txt, flags=re.M)
        ideo_m = re.search(r"ruling_party\s*=\s*([a-z_]+)", txt)
        return {
            "ok": True,
            "tag": tag,
            "file": p.name,
            "capital_state": int(cap_m.group(1)) if cap_m else None,
            "research_slots": int(res_m.group(1)) if res_m else 3,
            "stability": float(stab_m.group(1)) if stab_m else None,
            "war_support": float(ws_m.group(1)) if ws_m else None,
            "ruling_party": ideo_m.group(1) if ideo_m else None,
            "snippet": txt[:1800],
        }

    def list_editable_files(self) -> List[str]:
        items: List[str] = []
        if self.run_script_path.is_file():
            items.append("data:ai_mod_run.txt")
        if self.dlc_load_path.is_file():
            items.append("data:dlc_load.json")
        if self.settings_path.is_file():
            items.append("data:settings.txt")
        if self.companion_mod_descriptor.is_file():
            items.append(f"data:mod/{COMPANION_MOD_ID}.mod")
        if self.companion_mod_dir.is_dir():
            for p in sorted(self.companion_mod_dir.rglob("*")):
                if p.is_file() and p.suffix in (".txt", ".yml", ".mod"):
                    rel = p.relative_to(self.data_dir)
                    items.append(f"data:{rel.as_posix()}")
        return items

    def list_game_docs(self) -> List[str]:
        docs: List[str] = []
        doc_dir = self.game_dir / "documentation"
        if doc_dir.is_dir():
            for p in sorted(doc_dir.glob("*.md")):
                docs.append(f"game:documentation/{p.name}")
        return docs

    def list_saves(self, limit: int = 10) -> List[Dict[str, Any]]:
        save_dir = self.data_dir / "save games"
        if not save_dir.is_dir():
            return []
        files = sorted(save_dir.glob("*.hoi4"), key=lambda x: x.stat().st_mtime, reverse=True)
        out = []
        for f in files[:limit]:
            st = f.stat()
            out.append({
                "name": f.name,
                "size_mb": round(st.st_size / (1024 * 1024), 2),
                "modified": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
            })
        return out

    def read_file(self, rel_path: str, max_chars: int = 32000) -> Dict[str, Any]:
        try:
            p = self.resolve_safe_path(rel_path)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if not p.is_file():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        text = p.read_text(encoding="utf-8-sig", errors="replace")
        return {
            "ok": True,
            "path": rel_path,
            "size": len(text),
            "truncated": len(text) > max_chars,
            "content": text[:max_chars],
        }

    def backup_file(self, rel_path: str) -> Path:
        src = self.resolve_safe_path(rel_path)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe_name = rel_path.replace(":", "__").replace("/", "__")
        dst = self.backup_dir / f"{ts}__{safe_name}"
        if src.exists():
            shutil.copy2(src, dst)
            meta = {"rel_path": rel_path, "created": ts, "existed": True}
        else:
            dst.write_text("", encoding="utf-8")
            meta = {"rel_path": rel_path, "created": ts, "existed": False}
        (self.backup_dir / f"{dst.name}.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        return dst

    def edit_file_replace(self, rel_path: str, find_text: str, replace_text: str) -> Dict[str, Any]:
        try:
            p = self.resolve_safe_path(rel_path)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        if not p.is_file():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        original = p.read_text(encoding="utf-8", errors="replace")
        if find_text not in original:
            return {"ok": False, "error": f"Target text not found in {rel_path}"}
        count = original.count(find_text)
        if count > 1:
            return {"ok": False, "error": f"Target text matched {count} times in {rel_path}; be more specific."}
        bp = self.backup_file(rel_path)
        p.write_text(original.replace(find_text, replace_text, 1), encoding="utf-8")
        return {"ok": True, "path": rel_path, "backup": str(bp)}

    def write_file_full(self, rel_path: str, content: str, utf8_bom: bool = False) -> Dict[str, Any]:
        try:
            p = self.resolve_safe_path(rel_path)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        p.parent.mkdir(parents=True, exist_ok=True)
        bp = self.backup_file(rel_path)
        enc = "utf-8-sig" if utf8_bom else "utf-8"
        p.write_text(content, encoding=enc)
        return {"ok": True, "path": rel_path, "backup": str(bp)}

    def list_backups(self, limit: int = 40) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for meta_file in sorted(self.backup_dir.glob("*.meta.json"), reverse=True):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                bf = self.backup_dir / meta_file.name[: -len(".meta.json")]
                if bf.exists():
                    meta["backup_path"] = str(bf)
                    meta["backup_name"] = bf.name
                    items.append(meta)
            except Exception:
                continue
            if len(items) >= limit:
                break
        return items

    def restore_backup(self, backup_path: str) -> Dict[str, Any]:
        bp = Path(backup_path)
        mp = Path(f"{backup_path}.meta.json")
        if not bp.exists() or not mp.exists():
            return {"ok": False, "error": "Backup file or metadata not found"}
        meta = json.loads(mp.read_text(encoding="utf-8"))
        dst = self.resolve_safe_path(meta["rel_path"])
        if meta.get("existed", True):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bp, dst)
        elif dst.exists():
            dst.unlink()
        return {"ok": True, "restored": meta["rel_path"]}

    def set_borderless_windowed(self, borderless: bool = True) -> Dict[str, Any]:
        """Update settings.txt so HOI4 runs in borderless windowed mode (best for Ins overlay)."""
        if not self.settings_path.is_file():
            return {
                "ok": False,
                "error": (
                    "HOI4 settings.txt does not exist yet.\n"
                    "Launch HOI4 once to generate it, then click this button again "
                    "(or set Display Mode to Borderless in HOI4 Video Options)."
                ),
            }
        text = self.settings_path.read_text(encoding="utf-8", errors="replace")
        bp = self.backup_file("data:settings.txt")
        if borderless:
            text = re.sub(r"fullScreen\s*=\s*\w+", "fullScreen=no", text)
            text = re.sub(r"borderless\s*=\s*\w+", "borderless=yes", text)
            if "fullScreen=" not in text:
                text += "\nfullScreen=no\n"
            if "borderless=" not in text:
                text += "\nborderless=yes\n"
        else:
            text = re.sub(r"fullScreen\s*=\s*\w+", "fullScreen=yes", text)
            text = re.sub(r"borderless\s*=\s*\w+", "borderless=no", text)
        self.settings_path.write_text(text, encoding="utf-8")
        return {"ok": True, "backup": str(bp), "borderless": borderless}
