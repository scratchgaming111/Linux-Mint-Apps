"""AI-powered song recommendation and picker backed by Antigravity CLI, Ollama, or API."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import AppConfig, find_agy_binary, sample_library_tracks

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_NUMBERED_LINE_RE = re.compile(r"^\s*(?:\d+[\.\)]\s*|[-*•]\s*)")
_COUNT_INPUT_RE = re.compile(r"^([+-]?\d+)(?:\s+songs?)?$", re.IGNORECASE)

MAX_AI_SONG_COUNT = 100


def parse_ai_song_count(
    raw_value: str, max_count: int = MAX_AI_SONG_COUNT
) -> Tuple[Optional[int], str]:
    """Parse user song-count input ('Auto', '', or 1..max_count).

    Returns (count_or_none, error_message).
    """
    text = (raw_value or "").strip()
    if not text or text.lower() == "auto":
        return (None, "")

    match = _COUNT_INPUT_RE.match(text)
    if match:
        try:
            count = int(match.group(1))
        except ValueError:
            count = -1
        if 1 <= count <= max_count:
            return (count, "")

    return (
        None,
        f"Enter 'Auto' or a whole number of songs between 1 and {max_count}.",
    )


@dataclass
class AIPick:
    """Single song recommendation returned by the AI picker."""

    artist: str
    title: str
    reason: str = ""
    query: str = ""

    def __post_init__(self) -> None:
        self.artist = self.artist.strip()
        self.title = self.title.strip()
        self.reason = self.reason.strip()
        if not self.query.strip():
            if self.artist and self.title:
                self.query = f"{self.artist} - {self.title}"
            else:
                self.query = self.title or self.artist


@dataclass
class AIPickResult:
    """Result from asking the AI system to pick songs."""

    picks: List[AIPick] = field(default_factory=list)
    backend_used: str = ""
    model_used: str = ""
    raw_text: str = ""
    error_message: str = ""


def _is_ollama_reachable(base_url: str, timeout: float = 1.0) -> bool:
    url = base_url.rstrip("/") + "/api/tags"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def _resolve_openai_key(cfg: AppConfig) -> str:
    return (
        cfg.ai_api_key.strip()
        or os.environ.get("OPENAI_API_KEY", "").strip()
        or os.environ.get("GEMINI_API_KEY", "").strip()
    )


def detect_ai_backend(cfg: AppConfig) -> Tuple[str, str]:
    """Detect which AI backend will be used and return (backend_key, description)."""
    mode = cfg.ai_backend or "auto"
    agy_bin = find_agy_binary()
    api_key = _resolve_openai_key(cfg)

    if mode == "agy":
        if agy_bin:
            return ("agy", f"Antigravity CLI ({agy_bin})")
        return ("none", "Antigravity CLI (`agy`) executable not found.")

    if mode == "ollama":
        return ("ollama", f"Ollama ({cfg.ai_base_url})")

    if mode == "openai":
        if api_key:
            return ("openai", f"API ({cfg.ai_base_url or 'https://api.openai.com/v1'})")
        return ("none", "No API key configured (set in AI Settings or OPENAI_API_KEY).")

    # auto mode: prefer local Antigravity `agy` CLI, then running Ollama, then API key
    if agy_bin:
        return ("agy", f"Antigravity CLI ({agy_bin})")
    if _is_ollama_reachable(cfg.ai_base_url):
        return ("ollama", f"Ollama ({cfg.ai_base_url})")
    if api_key:
        return ("openai", f"API ({cfg.ai_base_url})")
    return ("none", "No AI backend detected (install `agy`, start Ollama, or set API key).")


def build_ai_song_prompt(
    user_request: str,
    count: Optional[int] = None,
    avoid_tracks: Optional[List[str]] = None,
    match_tracks: Optional[List[str]] = None,
) -> str:
    """Construct a structured prompt asking the AI to pick real Spotify-searchable songs."""
    if count is not None and count > 0:
        count_instruction = f"Pick exactly {count} song(s)."
    else:
        count_instruction = (
            "If the user asks for a single song ('a song', 'one song', 'pick something'), "
            "pick 1 song; if they specify a number, match it; otherwise pick 1 to 5 songs."
        )

    lines = [
        "You are a knowledgeable music DJ helping pick real songs to download via spotDL/Spotify.",
        f"User request: {user_request.strip()}",
        count_instruction,
        "Choose real, well-indexed songs on Spotify (exact official artist and track title, no remixes unless requested).",
    ]

    if match_tracks:
        sample = ", ".join(match_tracks[:20])
        lines.append(f"Listener's existing library taste examples: {sample}")
    if avoid_tracks:
        avoid_sample = ", ".join(avoid_tracks[:30])
        lines.append(f"Do NOT pick any of these songs already in their library: {avoid_sample}")

    lines.extend(
        [
            "Return ONLY valid JSON (no markdown fences, no commentary) as an array of objects:",
            '[{"artist": "Artist Name", "title": "Exact Song Title", "reason": "Short 1-sentence reason"}]',
        ]
    )
    return "\n".join(lines)


def _extract_text_from_envelope(raw_text: str) -> str:
    stripped = raw_text.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                for key in ("result", "response", "text", "content", "output"):
                    val = obj.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
                choices = obj.get("choices")
                if isinstance(choices, list) and choices:
                    msg = choices[0].get("message") if isinstance(choices[0], dict) else None
                    if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                        return msg["content"].strip()
        except json.JSONDecodeError:
            pass
    return stripped


def _parse_json_candidates(text: str) -> Optional[List[Any]]:
    candidates = [text]
    for match in _FENCE_RE.finditer(text):
        candidates.insert(0, match.group(1).strip())

    # Also extract substring between first '[' and last ']'
    start = text.find("[")
    end = text.rfind("]")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])

    for cand in candidates:
        try:
            parsed = json.loads(cand)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            for key in ("songs", "tracks", "picks", "recommendations", "items"):
                val = parsed.get(key)
                if isinstance(val, list):
                    return val
            if parsed.get("title") or parsed.get("song"):
                return [parsed]
    return None


def parse_ai_picks_response(raw_text: str, count_limit: int = 50) -> List[AIPick]:
    """Parse AI output (JSON array, wrapped JSON, or 'Artist - Title' lines) into AIPick items."""
    text = _extract_text_from_envelope(raw_text)
    picks: List[AIPick] = []
    seen = set()

    json_items = _parse_json_candidates(text)
    if json_items is not None:
        for item in json_items:
            if isinstance(item, dict):
                artist = str(item.get("artist") or item.get("artists") or "").strip()
                title = str(item.get("title") or item.get("song") or item.get("name") or "").strip()
                reason = str(item.get("reason") or item.get("why") or item.get("note") or "").strip()
                query = str(item.get("query") or "").strip()
                if not title and " - " in query:
                    artist, title = [p.strip() for p in query.split(" - ", 1)]
                if title or artist or query:
                    pick = AIPick(artist=artist, title=title, reason=reason, query=query)
                    key = pick.query.lower()
                    if key and key not in seen:
                        seen.add(key)
                        picks.append(pick)
            elif isinstance(item, str) and item.strip():
                line = item.strip()
                if " - " in line:
                    a, t = [p.strip() for p in line.split(" - ", 1)]
                    pick = AIPick(artist=a, title=t)
                else:
                    pick = AIPick(artist="", title=line, query=line)
                key = pick.query.lower()
                if key and key not in seen:
                    seen.add(key)
                    picks.append(pick)
            if len(picks) >= count_limit:
                return picks
        if picks:
            return picks

    # Fallback plain-line parser ("1. Artist - Title — reason")
    for raw_line in text.splitlines():
        line = _NUMBERED_LINE_RE.sub("", raw_line).strip()
        if not line or line.startswith(("{", "}", "[", "]", "```")):
            continue
        reason = ""
        for sep in (" — ", " -- ", " | "):
            if sep in line:
                line, reason = [p.strip() for p in line.split(sep, 1)]
                break
        if " - " in line:
            artist, title = [p.strip().strip('"\'') for p in line.split(" - ", 1)]
            if artist and title:
                pick = AIPick(artist=artist, title=title, reason=reason)
                key = pick.query.lower()
                if key not in seen:
                    seen.add(key)
                    picks.append(pick)
        if len(picks) >= count_limit:
            break
    return picks


def _run_agy_prompt(
    prompt: str,
    cfg: AppConfig,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[str, str, str]:
    agy_bin = find_agy_binary()
    if agy_bin is None:
        return ("", "", "Antigravity CLI (`agy`) was not found.")

    model = cfg.ai_model.strip() or "gemini-4-hydrogen-low"
    cmd = [
        str(agy_bin),
        "-p",
        prompt,
        "--output-format",
        "text",
        "--disable-slash-commands",
        "--effort",
        "low",
        "--print-timeout",
        "90s",
        "--model",
        model,
    ]
    if on_status:
        on_status(f"Asking Antigravity AI ({model}) to pick songs...")

    with tempfile.TemporaryDirectory(prefix="spotdl_ai_") as tmp_dir:
        try:
            proc = subprocess.run(
                cmd,
                cwd=tmp_dir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=105,
            )
        except subprocess.TimeoutExpired:
            return ("", model, "Antigravity AI timed out while picking songs.")
        except OSError as exc:
            return ("", model, f"Failed to run agy: {exc}")

    if proc.returncode != 0 and not proc.stdout.strip():
        err = proc.stderr.strip() or f"agy exited with code {proc.returncode}"
        return ("", model, err)

    return (proc.stdout.strip(), model, "")


def _run_ollama_prompt(
    prompt: str,
    cfg: AppConfig,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[str, str, str]:
    base = (cfg.ai_base_url or "http://127.0.0.1:11434").rstrip("/")
    model = cfg.ai_model.strip() or "llama3.2"
    if on_status:
        on_status(f"Asking local Ollama ({model}) to pick songs...")

    payload = json.dumps(
        {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        data = json.loads(body)
        return (str(data.get("response") or ""), model, "")
    except urllib.error.URLError as exc:
        return ("", model, f"Ollama request failed ({base}): {exc.reason}")
    except Exception as exc:
        return ("", model, f"Ollama error: {exc}")


def _run_openai_prompt(
    prompt: str,
    cfg: AppConfig,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[str, str, str]:
    api_key = _resolve_openai_key(cfg)
    if not api_key:
        return ("", "", "No API key provided for OpenAI-compatible AI backend.")

    base = cfg.ai_base_url.strip().rstrip("/")
    if not base or base.startswith("http://127.0.0.1:11434"):
        base = "https://api.openai.com/v1"
    model = cfg.ai_model.strip() or "gpt-4o-mini"
    if on_status:
        on_status(f"Asking AI API ({model}) to pick songs...")

    payload = json.dumps(
        {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.7,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        return (body, model, "")
    except urllib.error.URLError as exc:
        return ("", model, f"AI API request failed: {exc}")
    except Exception as exc:
        return ("", model, f"AI API error: {exc}")


def ask_ai_for_songs(
    user_request: str,
    cfg: AppConfig,
    count: Optional[int] = None,
    library_tracks: Optional[List[str]] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> AIPickResult:
    """Ask the configured AI backend to recommend songs for the user's request."""
    clean_req = user_request.strip()
    if not clean_req:
        return AIPickResult(error_message="Enter a request or mood for the AI to pick songs.")

    if count is not None and (count < 1 or count > MAX_AI_SONG_COUNT):
        return AIPickResult(
            error_message=f"Song count must be between 1 and {MAX_AI_SONG_COUNT}."
        )

    backend, detail = detect_ai_backend(cfg)
    if backend == "none":
        return AIPickResult(error_message=detail)

    sampled = (
        library_tracks
        if library_tracks is not None
        else (
            sample_library_tracks(cfg.destination_dir, limit=35)
            if (cfg.ai_avoid_existing or cfg.ai_match_library)
            else []
        )
    )
    avoid = sampled if cfg.ai_avoid_existing else []
    match = sampled if cfg.ai_match_library else []

    prompt = build_ai_song_prompt(
        clean_req,
        count=count,
        avoid_tracks=avoid,
        match_tracks=match,
    )

    if backend == "agy":
        raw_text, model_used, err = _run_agy_prompt(prompt, cfg, on_status=on_status)
    elif backend == "ollama":
        raw_text, model_used, err = _run_ollama_prompt(prompt, cfg, on_status=on_status)
    elif backend == "openai":
        raw_text, model_used, err = _run_openai_prompt(prompt, cfg, on_status=on_status)
    else:
        return AIPickResult(error_message=f"Unsupported AI backend: {backend}")

    if err:
        return AIPickResult(
            backend_used=backend,
            model_used=model_used,
            raw_text=raw_text,
            error_message=err,
        )

    picks = parse_ai_picks_response(
        raw_text, count_limit=max(1, count) if count is not None else 50
    )
    if not picks:
        return AIPickResult(
            backend_used=backend,
            model_used=model_used,
            raw_text=raw_text,
            error_message="AI responded, but no song recommendations could be parsed.",
        )

    return AIPickResult(
        picks=picks,
        backend_used=backend,
        model_used=model_used,
        raw_text=raw_text,
    )
