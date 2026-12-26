"""Preloaded Gemini AI Modding Agent for Hearts of Iron IV powered by `agy` CLI."""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .console_bridge import HOI4ConsoleBridge
from .mod_generator import CompanionModManager
from .paths import HOI4FilesManager

AVAILABLE_MODELS = [
    ("gemini-4-hydrogen-medium", "Gemini 4 Hydrogen (Medium - Balanced)"),
    ("gemini-4-hydrogen-low", "Gemini 4 Hydrogen (Low - Fastest)"),
    ("gemini-4-hydrogen-high", "Gemini 4 Hydrogen (High - Deepest)"),
]

SYSTEM_INSTRUCTIONS = """You are the preloaded Single-Player Gemini AI Mod Assistant built into Hearts of Iron IV (v1.20.x).
The user pressed Ins (Fn+Del) inside their single-player game and asked you to recommend, inspect, or execute HOI4 mod menu actions.

You MUST respond with ONLY ONE valid JSON object (no extra prose outside JSON).
Choose one of three response modes:

1) Inspect game files / country history / docs first (max 2 inspect rounds before answering/acting):
{
  "mode": "inspect",
  "thought": "brief reason",
  "queries": [
    {"type": "country_history", "tag": "GER"},
    {"type": "list_editable_files"},
    {"type": "read_file", "path": "data:mod/hoi4_ai_mod_menu/common/ideas/hoi4_ai_mod_ideas.txt"},
    {"type": "search_doc", "doc": "console_commands_documentation.md", "query": "annex"},
    {"type": "list_saves"}
  ]
}

2) Answer a question or give a strategic recommendation without modifying the game:
{
  "mode": "answer",
  "summary": "Clear, helpful answer based strictly on the observed HOI4 data/docs."
}

3) Execute one or more HOI4 console commands, companion-mod scripted effects, and/or backup-protected file edits:
{
  "mode": "execute",
  "summary": "Clear explanation of what was recommended and applied (include key numbers like armies/factories/tech/balance).",
  "commands": [
    "research all",
    "sp_unlock_all",
    "sp_research_all",
    "add_cic_bank 50000",
    "pp 2000",
    "manpower 5000000",
    "xp 500",
    "cp 500",
    "fuel 500000",
    "st 100",
    "ws 100",
    "effect GER ai_mod_super_start_pack"
  ],
  "file_edits": []
}

Optional item inside "file_edits":
{"path": "data:mod/hoi4_ai_mod_menu/common/ideas/hoi4_ai_mod_ideas.txt", "find_text": "...", "replace_text": "..."}

Available Companion Mod Scripted Effects (callable via `eval_effect <name> = yes` for the player's current country, OR `effect <TAG> <name>` for a specific tag):
- ai_mod_research_all (unlocks all standard technologies)
- ai_mod_add_weapons_mega (massive stockpile: 100k infantry_3, 25k support/arty/mot, 20k mech, tanks, planes, convoys, trains)
- ai_mod_add_money_balance (+2000 PP, +50k CIC bank, +5M manpower, +500 XP/CP, +500k fuel, 25 nukes, 100% stab/WS, Super Economy spirit)
- ai_mod_build_factories_capital (+15 slots, 5 Civ, 5 Mil, 2 Refineries, Infra 5, AA 3, Radar 2, Airbase 5, Dockyards if coastal)
- ai_mod_build_factories_empire (EVERY owned controlled state: +10 slots, 4 Civ, 4 Mil, Infra 5, AA 2, Dockyards if coastal)
- ai_mod_add_resources_capital (+200-250 Steel, Oil, Aluminium, Rubber, Tungsten, Chromium, Coal in capital)
- ai_mod_core_all_owned (cores all owned states)
- ai_mod_spawn_infantry_army (10 fully equipped Elite Infantry divisions in capital)
- ai_mod_spawn_tank_army (6 Armored Spearhead medium-tank divisions in capital)
- ai_mod_spawn_motorized_army (8 Fast Motorized divisions in capital)
- ai_mod_spawn_elite_army_group (24 total divisions: 10 Inf + 6 Tank + 8 Mot)
- ai_mod_super_start_pack (ALL of the above + all 4 super spirits!)

Available Companion Mod National Spirits (via `add_ideas <id>` / `remove_ideas <id>`):
- ai_mod_super_economy (-80% consumer goods, +300% factory/dockyard output, +500% construction, +200% resources, +5 PP/day)
- ai_mod_super_military (+150% attack/defense, +100% org/morale/conscription, +50% speed, -75% supply use, -80% attrition)
- ai_mod_super_research (+500% research speed, -50% training time, +3 PP/day)
- ai_mod_infinite_fuel (+500% max fuel, +1000% fuel gain, -50% supply use)

Key Verified HOI4 v1.20 Console Commands:
- research all | sp_unlock_all | sp_research_all | research_fast | research_on_icon_click
- ale <amount> (add_latest_equipment) | ae <amount> <equipment_id> (e.g., infantry_equipment_3, support_equipment_1, artillery_equipment_3, anti_air_equipment_3, anti_tank_equipment_3, motorized_equipment_1, mechanized_equipment_3, medium_tank_equipment_3, modern_tank_equipment_1, fighter_equipment_3, CAS_equipment_3, nav_bomber_equipment_3, tac_bomber_equipment_3, strat_bomber_equipment_3, convoy_1, train_equipment_3)
- add_cic_bank <amount> (aliases: stonks, cic, bank — adds Civilian Industry Capacity / money bank!)
- pp <amount> | manpower <amount> | xp <amount> | cp <amount> | fuel <amount> | st <amount> | ws <amount> | nukes <amount>
- instantconstruction (ic) | instanttraining (it) | Focus.AutoComplete | Focus.IgnorePrerequisites | Decision.NoChecks
- allowdiplo (nocb) | ai_accept (yesman) | Agency.Instant | sp_instant
- annex <TAG> | puppet <TAG> | whitepeace <TAG1> <TAG2> | tag <TAG> | add_opinion <TAG>
- eval_effect <clausewitz_effect> (NOTE: keep single-line without newlines when placing in ai_mod_run.txt!)
- set_ruling_party <democratic|communism|fascism|neutrality> (or via eval_effect set_politics = { ruling_party = ... })

IMPORTANT RULES:
- Every command in "commands" MUST be a single line (no embedded newlines inside any command string) because HOI4 `run` reads line-by-line.
- For "add armies" / "add factories" / "weapons" / "money balance", prefer the tested companion-mod scripted effects (`eval_effect ai_mod_... = yes`) when companion_mod.installed is true, and pair with console commands like `research all`, `add_cic_bank`, `pp`, `manpower`, `xp`, `ale`!
- NOTE: `spawn` console command is NOT available in release builds of HOI4 — always use `ai_mod_spawn_*` scripted effects or `eval_effect create_unit = { ... }` instead!
- Return ONLY raw JSON.
"""


@dataclass
class AgentTurnResult:
    ok: bool
    summary: str
    inspected: List[str] = field(default_factory=list)
    commands: List[str] = field(default_factory=list)
    file_backups: List[str] = field(default_factory=list)
    sent_to_game: bool = False
    bridge_message: str = ""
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


class HOI4AIAgent:
    def __init__(
        self,
        bridge: HOI4ConsoleBridge,
        files: HOI4FilesManager,
        mod_mgr: CompanionModManager,
        model: str = "gemini-4-hydrogen-medium",
    ):
        self.bridge = bridge
        self.files = files
        self.mod_mgr = mod_mgr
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
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        except FileNotFoundError:
            raise RuntimeError("`agy` CLI was not found on PATH.")
        except subprocess.TimeoutExpired:
            raise RuntimeError("`agy` CLI timed out after 90s.")
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"agy CLI failed (exit {proc.returncode}): {err}")
        return proc.stdout.strip()

    def _search_doc(self, doc_name: str, query: str) -> Dict[str, Any]:
        doc_path = self.files.game_dir / "documentation" / doc_name
        if not doc_path.is_file():
            return {"ok": False, "error": f"Doc not found: {doc_name}"}
        text = doc_path.read_text(encoding="utf-8", errors="replace")
        ql = query.lower()
        hits: List[str] = []
        for m in re.finditer(r"^## ([^\n]+)\n(.*?)(?=\n## |\Z)", text, flags=re.M | re.S):
            title, body = m.group(1), m.group(2)
            if ql in title.lower() or ql in body.lower()[:250]:
                hits.append(f"## {title}\n{body.strip()[:300]}")
            if len(hits) >= 8:
                break
        return {"ok": True, "doc": doc_name, "query": query, "hits": hits}

    def _run_inspect_queries(self, queries: List[Dict[str, Any]]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for idx, q in enumerate(queries[:6]):
            typ = str(q.get("type", ""))
            key = f"q{idx}_{typ}"
            if typ == "country_history":
                out[key] = self.files.read_country_history(str(q.get("tag", "")))
            elif typ == "list_editable_files":
                out[key] = {"ok": True, "files": self.files.list_editable_files()}
            elif typ == "read_file":
                out[key] = self.files.read_file(str(q.get("path", "")), max_chars=12000)
            elif typ == "search_doc":
                out[key] = self._search_doc(str(q.get("doc", "console_commands_documentation.md")), str(q.get("query", "")))
            elif typ == "list_saves":
                out[key] = {"ok": True, "saves": self.files.list_saves()}
            else:
                out[key] = {"ok": False, "error": f"Unknown inspect type: {typ}"}
        return out

    def undo_last(self) -> Dict[str, Any]:
        if not self.undo_stack:
            return {"ok": False, "error": "Nothing to undo yet."}
        bundle = self.undo_stack.pop()
        parts: List[str] = []
        for bp in bundle.get("file_backups", []):
            r = self.files.restore_backup(bp)
            if r.get("ok"):
                parts.append(f"restored {r['restored']}")
        if bundle.get("prev_run_script") is not None:
            self.files.run_script_path.write_text(bundle["prev_run_script"], encoding="utf-8")
            parts.append("restored previous ai_mod_run.txt")
        if bundle.get("reverse_commands"):
            res = self.bridge.execute_commands(bundle["reverse_commands"], auto_send=False, label="Undo")
            if res.get("ok"):
                parts.append(f"prepared {len(bundle['reverse_commands'])} reverse command(s) in ai_mod_run.txt")
        if not parts:
            return {"ok": False, "error": "Last action had no reversible snapshot."}
        return {"ok": True, "summary": "; ".join(parts)}

    def _run_prompt_loop(
        self,
        user_request: str,
        target_tag: str = "",
        auto_send: bool = True,
        hide_cb: Optional[Callable[[], None]] = None,
        initial_context: Optional[Dict[str, Any]] = None,
        initial_labels: Optional[List[str]] = None,
        on_progress: Optional[Callable[[str], None]] = None,
        history_label: Optional[str] = None,
    ) -> AgentTurnResult:
        inspected_labels: List[str] = list(initial_labels or [])
        inspect_context: Dict[str, Any] = dict(initial_context or {})
        mod_st = self.mod_mgr.status()
        recent_hist = self.history[-6:]

        env_status = {
            "game_running": self.bridge.is_game_running(),
            "game_version": mod_st["game_version"],
            "selected_country_tag": target_tag.upper() if target_tag else None,
            "companion_mod": {"installed": mod_st["installed"], "enabled": mod_st["enabled"]},
            "last_commands": self.bridge.last_commands[-15:],
        }

        for step in range(3):
            if on_progress:
                on_progress("Thinking with Gemini AI..." if step == 0 else f"Analyzing HOI4 data (step {step + 1})...")

            prompt_obj = {
                "hoi4_status": env_status,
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
                return AgentTurnResult(
                    ok=False,
                    summary="",
                    inspected=inspected_labels,
                    error=f"AI returned invalid JSON: {exc}\nRaw output: {raw_reply[:500]}",
                )

            mode = str(parsed.get("mode", ""))
            if mode == "inspect":
                queries = parsed.get("queries") or []
                if not queries or step == 2:
                    return AgentTurnResult(
                        ok=False,
                        summary="",
                        inspected=inspected_labels,
                        error="AI could not resolve enough HOI4 data within inspect limit.",
                    )
                for q in queries:
                    label = f"{q.get('type')}: {q.get('tag') or q.get('query') or q.get('path') or ''}".strip(": ")
                    inspected_labels.append(label)
                if on_progress:
                    on_progress(f"Inspecting {', '.join(inspected_labels[-3:])}...")
                inspect_context.update(self._run_inspect_queries(queries))
                continue

            hist_user = history_label or user_request
            if mode == "answer":
                summary = str(parsed.get("summary", "Done."))
                self.history.append({"user": hist_user, "assistant": summary})
                self.history = self.history[-20:]
                return AgentTurnResult(ok=True, summary=summary, inspected=inspected_labels)

            if mode == "execute":
                raw_cmds = parsed.get("commands") or []
                commands = [str(c).replace("\n", " ").strip() for c in raw_cmds if str(c).strip()]
                file_edits = parsed.get("file_edits") or []
                summary = str(parsed.get("summary", "Applied HOI4 mod commands."))

                prev_run_script: Optional[str] = None
                if self.files.run_script_path.is_file():
                    prev_run_script = self.files.run_script_path.read_text(encoding="utf-8", errors="replace")

                file_backups: List[str] = []
                errors: List[str] = []
                for fe in file_edits:
                    if on_progress:
                        on_progress(f"Editing {fe.get('path')}...")
                    fres = self.files.edit_file_replace(
                        str(fe.get("path", "")),
                        str(fe.get("find_text", "")),
                        str(fe.get("replace_text", "")),
                    )
                    if fres.get("ok"):
                        file_backups.append(fres["backup"])
                    else:
                        errors.append(str(fres.get("error", "File edit failed")))

                sent = False
                bridge_msg = ""
                if commands:
                    if on_progress:
                        on_progress(f"Writing {len(commands)} command(s) & sending to HOI4...")
                    b_res = self.bridge.execute_commands(
                        commands,
                        auto_send=auto_send,
                        label=summary[:60],
                        hide_cb=hide_cb,
                    )
                    sent = bool(b_res.get("sent"))
                    bridge_msg = str(b_res.get("message", ""))
                    if not b_res.get("ok"):
                        errors.append(str(b_res.get("error", "Console bridge failed")))

                # Build reverse commands for ideas added (nice convenience!)
                reverse_cmds: List[str] = []
                for c in commands:
                    m = re.match(r"^add_ideas\s+([a-zA-Z0-9_]+)$", c)
                    if m:
                        reverse_cmds.append(f"remove_ideas {m.group(1)}")

                if file_backups or prev_run_script is not None or reverse_cmds:
                    self.undo_stack.append({
                        "file_backups": file_backups,
                        "prev_run_script": prev_run_script,
                        "reverse_commands": reverse_cmds,
                    })

                self.history.append({"user": hist_user, "assistant": summary})
                self.history = self.history[-20:]
                return AgentTurnResult(
                    ok=(len(errors) == 0),
                    summary=summary,
                    inspected=inspected_labels,
                    commands=commands,
                    file_backups=file_backups,
                    sent_to_game=sent,
                    bridge_message=bridge_msg,
                    error="; ".join(errors),
                )

            return AgentTurnResult(
                ok=False,
                summary="",
                inspected=inspected_labels,
                error=f"Unknown AI response mode: {mode!r}",
            )

        return AgentTurnResult(ok=False, summary="", inspected=inspected_labels, error="Exceeded inspect limit.")

    def run_task(
        self,
        user_request: str,
        target_tag: str = "",
        auto_send: bool = True,
        hide_cb: Optional[Callable[[], None]] = None,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> AgentTurnResult:
        return self._run_prompt_loop(
            user_request=user_request,
            target_tag=target_tag,
            auto_send=auto_send,
            hide_cb=hide_cb,
            on_progress=on_progress,
        )

    def run_recommend_and_apply(
        self,
        target_tag: str = "",
        directive: str = "",
        auto_send: bool = True,
        hide_cb: Optional[Callable[[], None]] = None,
        on_progress: Optional[Callable[[str], None]] = None,
    ) -> AgentTurnResult:
        """One-click AI Super Setup: inspect country history, recommend optimal package, and apply it."""
        ctx: Dict[str, Any] = {}
        labels: List[str] = []
        tag = target_tag.strip().upper()
        if tag:
            if on_progress:
                on_progress(f"Reading {tag} history for AI recommendations...")
            ctx["country_history"] = self.files.read_country_history(tag)
            labels.append(f"country_history: {tag}")

        extra = f"\nUser strategy preference: {directive.strip()}" if directive.strip() else ""
        prompt = (
            f"[AUTO RECOMMEND & APPLY] The user clicked 'One-Click AI Super Setup'. "
            f"Target country: {tag or 'currently played country'}. "
            "Recommend and immediately execute the BEST complete HOI4 setup covering: "
            "1) Research all tech + special projects; "
            "2) Mega weapons/equipment stockpile (infantry, arty, support, tanks, planes, convoys, trains); "
            "3) Huge money balance / PP / CIC Bank / Manpower / XP / Command Power / Fuel / 100% Stability & War Support; "
            "4) Factories, infrastructure & resources tailored to the nation; "
            "5) Well-balanced divisions/armies (use companion-mod scripted effects like `ai_mod_spawn_elite_army_group` or tailored combo); "
            "6) Useful National Spirit buffs (`ai_mod_super_economy`, `ai_mod_super_military`, `ai_mod_super_research`, `ai_mod_infinite_fuel`)."
            f"{extra}\n"
            "Explain your tailored recommendation clearly in `summary` and respond directly with mode='execute'."
        )
        return self._run_prompt_loop(
            user_request=prompt,
            target_tag=tag,
            auto_send=auto_send,
            hide_cb=hide_cb,
            initial_context=ctx,
            initial_labels=labels,
            on_progress=on_progress,
            history_label=f"[AI Super Setup {tag or 'PLAYER'}]",
        )
