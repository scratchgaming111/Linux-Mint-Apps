"""Preloaded AI Modding Agent for Age of History II powered by `agy` CLI."""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .bridge_client import BridgeClient
from .game_files import GameFilesManager

AVAILABLE_MODELS = [
    ("gemini-4-hydrogen-medium", "Gemini 4 Hydrogen (Medium - Balanced)"),
    ("gemini-4-hydrogen-low", "Gemini 4 Hydrogen (Low - Fastest)"),
    ("gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High - Deepest)"),
]

STRATEGY_PRESETS = [
    ("", "Custom / No preset"),
    (
        "Balanced growth: keep healthy treasury, high happiness, steady technology, cores, and strong defenses while managing wars wisely.",
        "Balanced Growth",
    ),
    (
        "Peaceful economic superpower: maximize development, economy, farms, workshops, libraries, research, and friendly diplomacy; sign white peace in unnecessary wars.",
        "Peaceful Economy",
    ),
    (
        "World conquest: maximize army garrisons, military golden age, armoury/fort/supply infrastructure, high move points, and keep aggression high against rivals.",
        "World Conquest",
    ),
    (
        "Tech rush: prioritize science golden age, maximum research spending, libraries, development, and high technology gains while avoiding costly wars.",
        "Tech Rush",
    ),
    (
        "Defensive fortress: fortify borders, boost stability and happiness to 100%, eliminate revolt risk, clear loans, and keep relations positive with major powers.",
        "Defensive Fortress",
    ),
]

SYSTEM_INSTRUCTIONS = """You are the preloaded Single-Player AI Mod Assistant built into Age of History II.
The user pressed Ins (Fn+Del) inside their single-player game and asked you to inspect or modify game data.

You MUST respond with ONLY ONE valid JSON object (no extra prose outside JSON).
Choose one of three response modes:

1) Inspect more live data or disk files first (max 2 inspect rounds before answering/acting):
{
  "mode": "inspect",
  "thought": "brief reason",
  "queries": [
    {"type": "live_civ", "q": "France"},
    {"type": "live_civs", "q": "", "limit": 30},
    {"type": "live_province", "q": "Paris"},
    {"type": "live_provinces", "q": "", "civId": 12, "limit": 40},
    {"type": "live_ideologies"},
    {"type": "live_alliances"},
    {"type": "list_game_files"},
    {"type": "read_game_file", "path": "game/Governments.json"}
  ]
}

2) Answer a question without modifying anything:
{
  "mode": "answer",
  "summary": "Clear, helpful answer based strictly on the observed live game data or files."
}

3) Execute one or more changes to the live running game and/or game data files:
{
  "mode": "execute",
  "summary": "Short human-friendly description of what was changed.",
  "toast": "Short <=55 char in-game toast message",
  "actions": [ ... ]
}

Supported action objects inside "actions":
LIVE IN-GAME ACTIONS (when live bridge is connected & inCampaign=true):
- {"type": "set_money", "civ": "player", "amount": 50000}
- {"type": "add_money", "civ": "player", "amount": 10000}
- {"type": "set_move_points", "civ": "player", "amount": 50}
- {"type": "add_move_points", "civ": "player", "amount": 20}
- {"type": "set_diplomacy_points", "civ": "player", "amount": 50}
- {"type": "add_diplomacy_points", "civ": "player", "amount": 20}
- {"type": "set_technology", "civ": "player", "level": 1.25}
- {"type": "add_technology", "civ": "player", "amount": 0.25}
- {"type": "set_civ_stats", "civ": "player", "taxationLevel": 0.15, "warWeariness": 0.0, "research": 0.3, "investments": 0.3, "goods": 0.3, "capitalProvinceId": 123, "goldenAgeScience": 20, "goldenAgeMilitary": 20, "goldenAgeProsperity": 20, "clearLoans": true}
- {"type": "set_ideology", "civ": "player", "ideology": "Monarchy"}
- {"type": "set_province", "province": "active", "population": 250000, "economy": 50000, "army": 10000, "armyDelta": 5000, "development": 1.5, "happiness": 1.0, "revolutionaryRisk": 0.0, "owner": "player", "addCore": true, "farm": 3, "workshop": 3, "library": 3, "armoury": 3, "fort": 3, "port": 1, "watchTower": 2, "supply": 2}
  (Any subset of fields may be passed! "province" can be "active", a province ID, or a province name.)
- {"type": "bulk_civ_provinces", "civ": "player", "happiness": 1.0, "revolutionaryRisk": 0.0, "development": 1.5, "developmentMin": 1.0, "economyAdd": 5000, "economyMul": 1.5, "populationMul": 1.2, "armyAdd": 1000, "addCore": true, "farm": 3, "workshop": 3, "library": 3, "armoury": 3, "fort": 2, "watchTower": 2, "supply": 2}
- {"type": "diplomacy", "op": "declare_war"|"white_peace"|"white_peace_all"|"white_peace_return"|"set_relation"|"set_truce"|"set_non_aggression"|"set_defensive_pact"|"set_military_access"|"set_vassal"|"free_vassal"|"annex_civ", "civA": "player", "civB": "France", "value": 100}
- {"type": "set_auto_reject_peace", "enabled": true}
  (Automatically declines all incoming peace treaty offers so the player never has to press Decline or Accept.)
- {"type": "set_game_rules", "sandboxMode": true, "fogOfWar": 0, "spectatorMode": false, "gameSpeed": 1.0, "aiAggressiveness": 1.0, "colonization": true}
  (fogOfWar: 0=Off, 1=Classic, 2=Discovery)
- {"type": "set_rts_state", "paused": false, "speed": 3}
  (Controls real-time pause/unpause and speed 1-5)
- {"type": "select_province", "province": "Berlin"}
- {"type": "command", "cmd": "noliberity"}

DISK GAME DATA FILE ACTIONS (always available; automatic backup is made before edits):
- {"type": "edit_game_file", "path": "game/Governments.json", "find_text": "...", "replace_text": "..."}
  (Note: edit_game_file requires an exact unique find_text snippet from read_game_file. Disk JSON edits take effect on next game start/reload.)

Guidelines:
- Prefer LIVE IN-GAME ACTIONS when the user asks to change things in their current campaign.
- If the user asks about a civ/province not in the initial snapshot, use "inspect" first instead of guessing IDs.
- Keep "civ": "player" unless the user specifies another civilization by name or ID.
- Use "province": "active" when the user says "this province", "selected province", or "here".
- Return ONLY raw JSON.
"""


@dataclass
class AgentTurnResult:
    ok: bool
    summary: str
    inspected: List[str] = field(default_factory=list)
    executed_actions: List[Dict[str, Any]] = field(default_factory=list)
    undo_bundle: Optional[Dict[str, Any]] = None
    error: str = ""


def extract_json_object(raw: str) -> Dict[str, Any]:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


class AoH2AIAgent:
    def __init__(self, bridge: BridgeClient, files: GameFilesManager, model: str = "gemini-4-hydrogen-medium"):
        self.bridge = bridge
        self.files = files
        self.model = model
        self.history: List[Dict[str, str]] = []
        self.undo_stack: List[Dict[str, Any]] = []

    def _call_agy(self, prompt: str) -> str:
        cmd = [
            "agy",
            "--model",
            self.model,
            "--disable-slash-commands",
            "--output-format",
            "text",
            "-p",
            prompt,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=75)
        except FileNotFoundError:
            raise RuntimeError("`agy` CLI was not found on PATH.")
        except subprocess.TimeoutExpired:
            raise RuntimeError("`agy` CLI timed out after 75s.")
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"agy CLI failed (exit {proc.returncode}): {err}")
        return proc.stdout.strip()

    def _run_inspect_queries(self, queries: List[Dict[str, Any]]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for idx, q in enumerate(queries[:8]):
            typ = str(q.get("type", ""))
            key = f"q{idx}_{typ}"
            if typ == "live_civ":
                out[key] = self.bridge.inspect("civ", q=str(q.get("q", "")), item_id=q.get("id"))
            elif typ == "live_civs":
                out[key] = self.bridge.inspect("civs", q=str(q.get("q", "")), limit=int(q.get("limit", 30)))
            elif typ == "live_province":
                out[key] = self.bridge.inspect("province", q=str(q.get("q", "")), item_id=q.get("id"))
            elif typ == "live_provinces":
                out[key] = self.bridge.inspect(
                    "provinces",
                    q=str(q.get("q", "")),
                    civ_id=q.get("civId"),
                    limit=int(q.get("limit", 30)),
                )
            elif typ == "live_ideologies":
                out[key] = self.bridge.inspect("ideologies")
            elif typ == "live_alliances":
                out[key] = self.bridge.inspect("alliances")
            elif typ == "list_game_files":
                out[key] = {"ok": True, "files": self.files.list_editable_files()}
            elif typ == "read_game_file":
                out[key] = self.files.read_file(str(q.get("path", "")))
            else:
                out[key] = {"ok": False, "error": f"Unknown inspect type: {typ}"}
        return out

    def _build_undo_bundle(self, status_before: Dict[str, Any], actions: List[Dict[str, Any]], live_results: List[Dict[str, Any]], file_backups: List[str]) -> Dict[str, Any]:
        reverse_actions: List[Dict[str, Any]] = []
        player = status_before.get("player") or {}
        p_civ_id = player.get("civId")

        for act, res in zip(actions, live_results):
            if not res.get("ok"):
                continue
            t = act.get("type")
            if t in ("set_money", "add_money") and "before" in res:
                reverse_actions.append({"type": "set_money", "civId": res["civId"], "amount": res["before"]})
            elif t in ("set_move_points", "add_move_points") and "before" in res:
                reverse_actions.append({"type": "set_move_points", "civId": res["civId"], "amount": res["before"]})
            elif t in ("set_diplomacy_points", "add_diplomacy_points") and "before" in res:
                reverse_actions.append({"type": "set_diplomacy_points", "civId": res["civId"], "amount": res["before"]})
            elif t in ("set_technology", "add_technology") and "before" in res:
                reverse_actions.append({"type": "set_technology", "civId": res["civId"], "level": res["before"]})
            elif t == "set_province" and isinstance(res.get("before"), dict):
                b = res["before"]
                bld = b.get("buildings") or {}
                reverse_actions.append(
                    {
                        "type": "set_province",
                        "provinceId": b["provinceId"],
                        "ownerCivId": b["ownerCivId"],
                        "population": b["population"],
                        "economy": b["economy"],
                        "army": b["army"],
                        "development": b["development"],
                        "happiness": b["happiness"],
                        "revolutionaryRisk": b["revolutionaryRisk"],
                        **bld,
                    }
                )
            elif t == "bulk_civ_provinces" and isinstance(res.get("beforeProvinces"), list):
                for b in res["beforeProvinces"]:
                    if not isinstance(b, dict):
                        continue
                    bld = b.get("buildings") or {}
                    reverse_actions.append(
                        {
                            "type": "set_province",
                            "provinceId": b["provinceId"],
                            "ownerCivId": b["ownerCivId"],
                            "population": b["population"],
                            "economy": b["economy"],
                            "army": b["army"],
                            "development": b["development"],
                            "happiness": b["happiness"],
                            "revolutionaryRisk": b["revolutionaryRisk"],
                            **bld,
                        }
                    )
            elif t == "diplomacy":
                op = res.get("op")
                if op == "set_relation" and "beforeRelationAB" in res:
                    reverse_actions.append(
                        {
                            "type": "diplomacy",
                            "op": "set_relation",
                            "civA": res["civA"],
                            "civB": res["civB"],
                            "value": res["beforeRelationAB"],
                        }
                    )
                elif op == "set_vassal" and "beforePuppetOf" in res:
                    prev_lord = res["beforePuppetOf"]
                    if prev_lord == res["civB"]:
                        reverse_actions.append({"type": "diplomacy", "op": "free_vassal", "civA": res["civA"], "civB": res["civB"]})
                    else:
                        reverse_actions.append({"type": "diplomacy", "op": "set_vassal", "civA": prev_lord, "civB": res["civB"]})
                elif op == "free_vassal" and "beforePuppetOf" in res and res["beforePuppetOf"] != res["civB"]:
                    reverse_actions.append(
                        {"type": "diplomacy", "op": "set_vassal", "civA": res["beforePuppetOf"], "civB": res["civB"]}
                    )
                elif op == "annex_civ" and isinstance(res.get("annexedProvinceIds"), list):
                    for pid in res["annexedProvinceIds"]:
                        reverse_actions.append({"type": "set_province", "provinceId": pid, "ownerCivId": res["civB"]})
            elif t == "set_ideology" and "before" in res:
                reverse_actions.append({"type": "set_ideology", "civId": res["civId"], "ideologyId": res["before"]})
            elif t == "set_civ_stats" and p_civ_id is not None and res.get("civId") == p_civ_id:
                sp = player.get("spendings") or {}
                ga = player.get("goldenAges") or {}
                reverse_actions.append(
                    {
                        "type": "set_civ_stats",
                        "civId": p_civ_id,
                        "taxationLevel": player.get("taxationLevel"),
                        "warWeariness": player.get("warWeariness"),
                        "research": sp.get("research"),
                        "investments": sp.get("investments"),
                        "goods": sp.get("goods"),
                        "goldenAgeScience": ga.get("science"),
                        "goldenAgeMilitary": ga.get("military"),
                        "goldenAgeProsperity": ga.get("prosperity"),
                    }
                )
            elif t == "set_rts_state" and "beforePaused" in res:
                reverse_actions.append(
                    {
                        "type": "set_rts_state",
                        "paused": res["beforePaused"],
                        "speed": res.get("beforeSpeed", 1),
                    }
                )
            elif t == "set_game_rules":
                reverse_actions.append(
                    {
                        "type": "set_game_rules",
                        "sandboxMode": status_before.get("sandboxMode"),
                        "fogOfWar": status_before.get("fogOfWar"),
                        "spectatorMode": status_before.get("spectatorMode"),
                        "gameSpeed": status_before.get("gameSpeed"),
                        "aiAggressiveness": status_before.get("aiAggressiveness"),
                    }
                )

        return {"live_actions": reverse_actions, "file_backups": file_backups}

    def record_manual_actions(
        self,
        status_before: Dict[str, Any],
        actions: List[Dict[str, Any]],
        live_results: List[Dict[str, Any]],
    ) -> bool:
        bundle = self._build_undo_bundle(status_before, actions, live_results, [])
        if bundle["live_actions"]:
            self.undo_stack.append(bundle)
            if len(self.undo_stack) > 40:
                self.undo_stack = self.undo_stack[-40:]
            return True
        return False

    def undo_last(self) -> Dict[str, Any]:
        if not self.undo_stack:
            return {"ok": False, "error": "Nothing to undo yet."}
        bundle = self.undo_stack.pop()
        restored_parts: List[str] = []
        if bundle.get("live_actions"):
            res = self.bridge.run_actions(bundle["live_actions"], toast="[AI Mod] Reverted last change")
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error", "Failed to revert live actions")}
            restored_parts.append(f"reverted {len(bundle['live_actions'])} live change(s)")
        for bp in bundle.get("file_backups", []):
            r = self.files.restore_backup(bp)
            if r.get("ok"):
                restored_parts.append(f"restored {r['restored']}")
        if not restored_parts:
            return {"ok": False, "error": "Last action had no reversible snapshot."}
        return {"ok": True, "summary": "; ".join(restored_parts)}

    def _run_prompt_loop(
        self,
        user_request: str,
        status_before: Dict[str, Any],
        initial_inspect_context: Optional[Dict[str, Any]] = None,
        initial_inspected_labels: Optional[List[str]] = None,
        on_progress: Optional[Callable[[str], None]] = None,
        history_label: Optional[str] = None,
    ) -> AgentTurnResult:
        inspected_labels: List[str] = list(initial_inspected_labels or [])
        inspect_context: Dict[str, Any] = dict(initial_inspect_context or {})
        recent_hist = self.history[-6:]

        for step in range(3):
            if on_progress:
                on_progress("Thinking with preloaded AI..." if step == 0 else f"Analyzing inspected game data (step {step + 1})...")

            prompt_obj = {
                "live_game_status": status_before,
                "recent_conversation": recent_hist,
                "inspected_data": inspect_context if inspect_context else None,
                "user_request": user_request,
            }
            full_prompt = (
                f"{SYSTEM_INSTRUCTIONS}\n\n"
                f"CURRENT CONTEXT (JSON):\n{json.dumps(prompt_obj, ensure_ascii=False)}"
            )
            raw_reply = self._call_agy(full_prompt)
            try:
                parsed = extract_json_object(raw_reply)
            except Exception as exc:
                if on_progress:
                    on_progress("Repairing AI JSON response...")
                repair_prompt = (
                    "Your previous output was NOT valid raw JSON.\n"
                    f"Parse error: {exc}\n"
                    "Convert the intent below into ONLY one valid JSON object matching the schema "
                    "(mode: 'inspect' | 'answer' | 'execute'), with no markdown or extra text:\n\n"
                    f"{raw_reply[:2500]}"
                )
                try:
                    raw_retry = self._call_agy(repair_prompt)
                    parsed = extract_json_object(raw_retry)
                except Exception as exc2:
                    return AgentTurnResult(
                        ok=False,
                        summary="",
                        inspected=inspected_labels,
                        error=f"AI returned invalid JSON: {exc2}\nRaw output: {raw_reply[:500]}",
                    )

            mode = parsed.get("mode", "")
            if mode == "inspect":
                queries = parsed.get("queries") or []
                if not queries or step == 2:
                    return AgentTurnResult(
                        ok=False,
                        summary="",
                        inspected=inspected_labels,
                        error="AI could not resolve enough data within inspect limit.",
                    )
                for q in queries:
                    inspected_labels.append(f"{q.get('type')}: {q.get('q') or q.get('path') or q.get('id') or ''}".strip(": "))
                if on_progress:
                    on_progress(f"Inspecting {', '.join(inspected_labels[-3:])}...")
                new_data = self._run_inspect_queries(queries)
                inspect_context.update(new_data)
                continue

            hist_user = history_label or user_request
            if mode == "answer":
                summary = str(parsed.get("summary", "Done."))
                self.history.append({"user": hist_user, "assistant": summary})
                self.history = self.history[-20:]
                return AgentTurnResult(ok=True, summary=summary, inspected=inspected_labels)

            if mode == "execute":
                actions = parsed.get("actions") or []
                summary = str(parsed.get("summary", "Applied changes."))
                toast = str(parsed.get("toast", "[AI Mod] Applied changes"))[:60]

                live_actions = [a for a in actions if a.get("type") != "edit_game_file"]
                disk_actions = [a for a in actions if a.get("type") == "edit_game_file"]

                live_results: List[Dict[str, Any]] = []
                file_backups: List[str] = []
                errors: List[str] = []

                if live_actions:
                    if on_progress:
                        on_progress(f"Applying {len(live_actions)} live game change(s)...")
                    resp = self.bridge.run_actions(live_actions, toast=toast)
                    if not resp.get("ok"):
                        errors.append(str(resp.get("error", "Bridge action failed")))
                    else:
                        live_results = resp.get("results") or []
                        for r in live_results:
                            if not r.get("ok"):
                                errors.append(f"{r.get('type')}: {r.get('error')}")

                for da in disk_actions:
                    if on_progress:
                        on_progress(f"Editing {da.get('path')}...")
                    fres = self.files.edit_file_replace(
                        str(da.get("path", "")),
                        str(da.get("find_text", "")),
                        str(da.get("replace_text", "")),
                    )
                    if fres.get("ok"):
                        file_backups.append(fres["backup"])
                    else:
                        errors.append(str(fres.get("error", "File edit failed")))

                bundle = self._build_undo_bundle(status_before, live_actions, live_results, file_backups)
                if bundle["live_actions"] or bundle["file_backups"]:
                    self.undo_stack.append(bundle)

                self.history.append({"user": hist_user, "assistant": summary})
                self.history = self.history[-20:]
                return AgentTurnResult(
                    ok=(len(errors) == 0),
                    summary=summary,
                    inspected=inspected_labels,
                    executed_actions=actions,
                    undo_bundle=bundle if (bundle["live_actions"] or bundle["file_backups"]) else None,
                    error="; ".join(errors),
                )

            return AgentTurnResult(
                ok=False,
                summary="",
                inspected=inspected_labels,
                error=f"Unknown AI response mode: {mode!r}",
            )

        return AgentTurnResult(ok=False, summary="", inspected=inspected_labels, error="Exceeded inspect steps.")

    def run_task(
        self,
        user_request: str,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> AgentTurnResult:
        status_before = self.bridge.get_status()
        return self._run_prompt_loop(user_request=user_request, status_before=status_before, on_progress=on_progress)

    def run_auto_everything(
        self,
        is_round_start: bool = True,
        directive: str = "",
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> AgentTurnResult:
        """Let AI autonomously inspect the active round and execute full mod-menu management."""
        if on_progress:
            on_progress("Gathering live round data for AI...")
        status_before = self.bridge.get_status()
        if not status_before.get("connected") or not status_before.get("inCampaign"):
            return AgentTurnResult(ok=False, summary="", error="Campaign has not started yet.")

        inspect_ctx: Dict[str, Any] = {}
        inspected_labels: List[str] = []
        player = status_before.get("player") or {}
        p_civ_id = player.get("civId")
        if p_civ_id is not None:
            inspect_ctx["pre_player_civ"] = self.bridge.inspect("civ", item_id=int(p_civ_id))
            inspected_labels.append(f"live_civ: {player.get('name', p_civ_id)}")
        inspect_ctx["pre_alliances"] = self.bridge.inspect("alliances")
        inspected_labels.append("live_alliances")
        inspect_ctx["pre_ideologies"] = self.bridge.inspect("ideologies")
        inspected_labels.append("live_ideologies")

        phase = "ROUND START" if is_round_start else f"TURN {status_before.get('turn', '?')}"
        extra_goal = f"\nUser strategy preference: {directive.strip()}" if directive.strip() else ""
        if is_round_start:
            auto_prompt = (
                f"[AUTO MODE - {phase}] The round just started and the user clicked 'Let AI Do Everything Within the Mod Menu'. "
                "You have full permission to manage ALL mod-menu systems for the player's civilization in one decisive pass: "
                "1) Treasury, movement points, diplomacy points, technology, golden ages, taxation/spending balance, clear loans/war weariness; "
                "2) Empire-wide province optimization (happiness=1.0, revolutionaryRisk=0.0, addCore=true, strong development, economy, army garrison, and buildings like farm/workshop/library/armoury/fort/supply); "
                "3) Strategic diplomacy (check active wars/rivals in live_game_status and pre_alliances; stabilize borders, boost relations with useful partners, or handle ongoing wars); "
                "4) Keep spectatorMode unchanged unless the user's strategy preference asks for it."
                f"{extra_goal}\n"
                "Respond directly with mode='execute' using the pre-fetched data (avoid extra inspect rounds unless essential)."
            )
        else:
            auto_prompt = (
                f"[AUTO MODE - {phase}] New turn started under 'AI Do Everything Within the Mod Menu'. "
                "Review the player's current treasury, move/diplomacy points, tech, war weariness, province happiness/armies/buildings, and active wars. "
                "Execute any needed mod-menu actions to keep the player's empire thriving and handle active wars/diplomacy this turn "
                "(or return mode='answer' with a brief status summary if everything is already optimal)."
                f"{extra_goal}"
            )

        return self._run_prompt_loop(
            user_request=auto_prompt,
            status_before=status_before,
            initial_inspect_context=inspect_ctx,
            initial_inspected_labels=inspected_labels,
            on_progress=on_progress,
            history_label=f"[Auto {phase}]",
        )
