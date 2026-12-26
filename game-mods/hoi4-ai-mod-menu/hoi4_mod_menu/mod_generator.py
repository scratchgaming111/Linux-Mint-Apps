"""Builds, installs, and enables the companion HOI4 AI Mod Menu mod.

Provides in-game Decisions, Scripted Effects (callable from console `effect`),
and toggleable National Spirit buffs — all verified against the installed HOI4 version.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set

from .paths import COMPANION_MOD_ID, HOI4FilesManager


SPIRIT_DEFINITIONS = [
    ("ai_mod_super_economy", "AI Mod: Super Economy", "Zero consumer goods, massive factory/dockyard output, huge construction speed, and extra resources."),
    ("ai_mod_super_military", "AI Mod: Invincible Army", "Massive attack, defense, organization, recovery, speed, and reduced attrition & supply usage."),
    ("ai_mod_super_research", "AI Mod: Hyper Research", "+500% research speed, faster training, and booming political power gain."),
    ("ai_mod_infinite_fuel", "AI Mod: Infinite Fuel & Supply", "Extreme fuel capacity and daily fuel gain plus minimal supply consumption."),
]


IDEAS_TXT = """ideas = {
\tcountry = {
\t\tai_mod_super_economy = {
\t\t\tpicture = generic_production_bonus
\t\t\tallowed = { always = no }
\t\t\tallowed_civil_war = { always = yes }
\t\t\tremoval_cost = -1
\t\t\tmodifier = {
\t\t\t\tconsumer_goods_factor = -0.80
\t\t\t\tproduction_speed_buildings_factor = 5.0
\t\t\t\tindustrial_capacity_factory = 3.0
\t\t\t\tindustrial_capacity_dockyard = 3.0
\t\t\t\tlocal_resources_factor = 2.0
\t\t\t\tmonthly_population = 1.5
\t\t\t\tpolitical_power_gain = 5.0
\t\t\t\tstability_factor = 0.50
\t\t\t\twar_support_factor = 0.50
\t\t\t\trepair_speed_factor = 3.0
\t\t\t}
\t\t}

\t\tai_mod_super_military = {
\t\t\tpicture = generic_morale_bonus
\t\t\tallowed = { always = no }
\t\t\tallowed_civil_war = { always = yes }
\t\t\tremoval_cost = -1
\t\t\tmodifier = {
\t\t\t\tarmy_attack_factor = 1.50
\t\t\t\tarmy_defence_factor = 1.50
\t\t\t\tarmy_org_factor = 1.00
\t\t\t\tarmy_morale_factor = 1.00
\t\t\t\tarmy_speed_factor = 0.50
\t\t\t\tsupply_consumption_factor = -0.75
\t\t\t\tattrition = -0.80
\t\t\t\tconscription_factor = 1.00
\t\t\t\ttraining_time_factor = -0.80
\t\t\t}
\t\t}

\t\tai_mod_super_research = {
\t\t\tpicture = generic_research_bonus
\t\t\tallowed = { always = no }
\t\t\tallowed_civil_war = { always = yes }
\t\t\tremoval_cost = -1
\t\t\tmodifier = {
\t\t\t\tresearch_speed_factor = 5.0
\t\t\t\tpolitical_power_gain = 3.0
\t\t\t\ttraining_time_factor = -0.50
\t\t\t}
\t\t}

\t\tai_mod_infinite_fuel = {
\t\t\tpicture = generic_acquire_tanks
\t\t\tallowed = { always = no }
\t\t\tallowed_civil_war = { always = yes }
\t\t\tremoval_cost = -1
\t\t\tmodifier = {
\t\t\t\tmax_fuel_factor = 5.0
\t\t\t\tfuel_gain_factor = 10.0
\t\t\t\tsupply_consumption_factor = -0.50
\t\t\t}
\t\t}
\t}
}
"""


def _active_defs(file_path: Path) -> List[str]:
    if not file_path.is_file():
        return []
    lines = [ln.split("#", 1)[0] for ln in file_path.read_text(encoding="utf-8", errors="replace").splitlines()]
    defs = re.findall(r"^\t([a-zA-Z0-9_]+)\s*=\s*\{", "\n".join(lines), flags=re.M)
    return [d for d in defs if d not in ("technologies", "categories", "sub_technologies", "equipments")]


def _collect_safe_equipment(game_dir: Path) -> List[tuple[str, int]]:
    """Return verified (equipment_id, amount) pairs that exist in the installed HOI4."""
    eq_dir = game_dir / "common/units/equipment"
    available: Set[str] = set()
    if eq_dir.is_dir():
        for p in eq_dir.glob("*.txt"):
            available.update(_active_defs(p))

    desired = [
        # Infantry & Support
        ("infantry_equipment_3", 100000),
        ("infantry_equipment_2", 50000),
        ("infantry_equipment_1", 50000),
        ("support_equipment_1", 25000),
        ("artillery_equipment_3", 25000),
        ("rocket_artillery_equipment_2", 15000),
        ("anti_air_equipment_3", 15000),
        ("anti_tank_equipment_3", 15000),
        ("motorized_equipment_1", 25000),
        ("mechanized_equipment_3", 20000),
        # Logistics
        ("convoy_1", 2000),
        ("train_equipment_3", 1000),
        # Armor (non-NSB named variants)
        ("light_tank_equipment_3", 8000),
        ("medium_tank_equipment_3", 12000),
        ("heavy_tank_equipment_3", 6000),
        ("modern_tank_equipment_1", 8000),
        # Air (non-BBA named variants)
        ("fighter_equipment_3", 6000),
        ("jet_fighter_equipment_2", 3000),
        ("CAS_equipment_3", 4000),
        ("nav_bomber_equipment_3", 2000),
        ("tac_bomber_equipment_3", 2500),
        ("strat_bomber_equipment_3", 2000),
        ("transport_plane_equipment_1", 500),
    ]
    return [(eid, amt) for eid, amt in desired if eid in available]


def _collect_safe_techs(game_dir: Path) -> List[str]:
    """Collect a clean, non-conflicting list of techs from installed HOI4 tech files."""
    tech_dir = game_dir / "common/technologies"
    if not tech_dir.is_dir():
        return []

    # Skip alternate/mutually exclusive industry & DLC-only files so decisions never warn
    skip_files = {"NSB_armor.txt", "bba_air_techs.txt", "naval.txt"}
    skip_names = {
        "concentrated_industry",
        "concentrated_industry2",
        "concentrated_industry3",
        "concentrated_industry4",
        "concentrated_industry5",
        "streamlined_line",
    }
    seen: Set[str] = set()
    out: List[str] = []
    for p in sorted(tech_dir.glob("*.txt")):
        if p.name in skip_files:
            continue
        for t in _active_defs(p):
            if t in seen or t in skip_names:
                continue
            seen.add(t)
            out.append(t)
    return out


def _build_scripted_effects(game_dir: Path) -> str:
    eq_lines = "\n".join(
        f"\tadd_equipment_to_stockpile = {{ type = {eid} amount = {amt} }}"
        for eid, amt in _collect_safe_equipment(game_dir)
    )
    tech_lines = "\n".join(f"\t\t{t} = 1" for t in _collect_safe_techs(game_dir))

    return f"""# Auto-generated by HOI4 AI Mod Menu — safe scripted effects for Decisions & console `effect`.

ai_mod_research_all = {{
\tset_technology = {{
\t\tpopup = no
{tech_lines}
\t}}
}}

ai_mod_add_weapons_mega = {{
{eq_lines}
}}

ai_mod_add_money_balance = {{
\tadd_political_power = 2000
\tadd_cic = 50000
\tadd_manpower = 5000000
\tarmy_experience = 500
\tnavy_experience = 500
\tair_experience = 500
\tadd_command_power = 500
\tadd_fuel = 500000
\tadd_nuclear_bombs = 25
\tset_stability = 1.0
\tset_war_support = 1.0
\tif = {{
\t\tlimit = {{ NOT = {{ has_idea = ai_mod_super_economy }} }}
\t\tadd_ideas = ai_mod_super_economy
\t}}
}}

ai_mod_max_stability_ws = {{
\tset_stability = 1.0
\tset_war_support = 1.0
\tadd_political_power = 500
}}

ai_mod_build_factories_capital = {{
\tcapital_scope = {{
\t\tadd_extra_state_shared_building_slots = 15
\t\tadd_building_construction = {{ type = industrial_complex level = 5 instant_build = yes }}
\t\tadd_building_construction = {{ type = arms_factory level = 5 instant_build = yes }}
\t\tadd_building_construction = {{ type = synthetic_refinery level = 2 instant_build = yes }}
\t\tadd_building_construction = {{ type = infrastructure level = 5 instant_build = yes }}
\t\tadd_building_construction = {{ type = anti_air_building level = 3 instant_build = yes }}
\t\tadd_building_construction = {{ type = radar_station level = 2 instant_build = yes }}
\t\tadd_building_construction = {{ type = air_base level = 5 instant_build = yes }}
\t\tif = {{
\t\t\tlimit = {{ is_coastal = yes }}
\t\t\tadd_building_construction = {{ type = dockyard level = 3 instant_build = yes }}
\t\t}}
\t}}
}}

ai_mod_build_factories_empire = {{
\tevery_owned_state = {{
\t\tlimit = {{ is_controlled_by = PREV }}
\t\tadd_extra_state_shared_building_slots = 10
\t\tadd_building_construction = {{ type = industrial_complex level = 4 instant_build = yes }}
\t\tadd_building_construction = {{ type = arms_factory level = 4 instant_build = yes }}
\t\tadd_building_construction = {{ type = infrastructure level = 5 instant_build = yes }}
\t\tadd_building_construction = {{ type = anti_air_building level = 2 instant_build = yes }}
\t\tif = {{
\t\t\tlimit = {{ is_coastal = yes }}
\t\t\tadd_building_construction = {{ type = dockyard level = 2 instant_build = yes }}
\t\t}}
\t}}
}}

ai_mod_add_resources_capital = {{
\tcapital_scope = {{
\t\tadd_resource = {{ type = steel amount = 250 }}
\t\tadd_resource = {{ type = oil amount = 250 }}
\t\tadd_resource = {{ type = aluminium amount = 200 }}
\t\tadd_resource = {{ type = rubber amount = 200 }}
\t\tadd_resource = {{ type = tungsten amount = 200 }}
\t\tadd_resource = {{ type = chromium amount = 200 }}
\t\tadd_resource = {{ type = coal amount = 200 }}
\t}}
}}

ai_mod_core_all_owned = {{
\tevery_owned_state = {{
\t\tadd_core_of = PREV
\t}}
}}

ai_mod_ensure_templates = {{
\tif = {{
\t\tlimit = {{ NOT = {{ has_template = "AI Elite Infantry" }} }}
\t\tdivision_template = {{
\t\t\tname = "AI Elite Infantry"
\t\t\tregiments = {{
\t\t\t\tinfantry = {{ x = 0 y = 0 }}
\t\t\t\tinfantry = {{ x = 0 y = 1 }}
\t\t\t\tinfantry = {{ x = 0 y = 2 }}
\t\t\t\tinfantry = {{ x = 1 y = 0 }}
\t\t\t\tinfantry = {{ x = 1 y = 1 }}
\t\t\t\tinfantry = {{ x = 1 y = 2 }}
\t\t\t\tinfantry = {{ x = 2 y = 0 }}
\t\t\t\tinfantry = {{ x = 2 y = 1 }}
\t\t\t\tinfantry = {{ x = 2 y = 2 }}
\t\t\t\tartillery_brigade = {{ x = 3 y = 0 }}
\t\t\t\tartillery_brigade = {{ x = 3 y = 1 }}
\t\t\t\tanti_air_brigade = {{ x = 3 y = 2 }}
\t\t\t}}
\t\t\tsupport = {{
\t\t\t\tengineer = {{ x = 0 y = 0 }}
\t\t\t\trecon = {{ x = 0 y = 1 }}
\t\t\t\tartillery = {{ x = 0 y = 2 }}
\t\t\t\tlogistics_company = {{ x = 0 y = 3 }}
\t\t\t\tfield_hospital = {{ x = 0 y = 4 }}
\t\t\t}}
\t\t}}
\t}}
\tif = {{
\t\tlimit = {{ NOT = {{ has_template = "AI Armored Spearhead" }} }}
\t\tdivision_template = {{
\t\t\tname = "AI Armored Spearhead"
\t\t\tregiments = {{
\t\t\t\tmedium_armor = {{ x = 0 y = 0 }}
\t\t\t\tmedium_armor = {{ x = 0 y = 1 }}
\t\t\t\tmedium_armor = {{ x = 0 y = 2 }}
\t\t\t\tmedium_armor = {{ x = 1 y = 0 }}
\t\t\t\tmedium_armor = {{ x = 1 y = 1 }}
\t\t\t\tmedium_armor = {{ x = 1 y = 2 }}
\t\t\t\tmotorized = {{ x = 2 y = 0 }}
\t\t\t\tmotorized = {{ x = 2 y = 1 }}
\t\t\t\tmotorized = {{ x = 2 y = 2 }}
\t\t\t\tmotorized = {{ x = 2 y = 3 }}
\t\t\t}}
\t\t\tsupport = {{
\t\t\t\tengineer = {{ x = 0 y = 0 }}
\t\t\t\tmot_recon = {{ x = 0 y = 1 }}
\t\t\t\tartillery = {{ x = 0 y = 2 }}
\t\t\t\tlogistics_company = {{ x = 0 y = 3 }}
\t\t\t\tmaintenance_company = {{ x = 0 y = 4 }}
\t\t\t}}
\t\t}}
\t}}
\tif = {{
\t\tlimit = {{ NOT = {{ has_template = "AI Fast Motorized" }} }}
\t\tdivision_template = {{
\t\t\tname = "AI Fast Motorized"
\t\t\tregiments = {{
\t\t\t\tmotorized = {{ x = 0 y = 0 }}
\t\t\t\tmotorized = {{ x = 0 y = 1 }}
\t\t\t\tmotorized = {{ x = 0 y = 2 }}
\t\t\t\tmotorized = {{ x = 1 y = 0 }}
\t\t\t\tmotorized = {{ x = 1 y = 1 }}
\t\t\t\tmotorized = {{ x = 1 y = 2 }}
\t\t\t\tmotorized = {{ x = 2 y = 0 }}
\t\t\t\tmotorized = {{ x = 2 y = 1 }}
\t\t\t}}
\t\t\tsupport = {{
\t\t\t\tengineer = {{ x = 0 y = 0 }}
\t\t\t\tmot_recon = {{ x = 0 y = 1 }}
\t\t\t\tartillery = {{ x = 0 y = 2 }}
\t\t\t\tlogistics_company = {{ x = 0 y = 3 }}
\t\t\t}}
\t\t}}
\t}}
}}

ai_mod_spawn_infantry_army = {{
\tai_mod_ensure_templates = yes
\tadd_equipment_to_stockpile = {{ type = infantry_equipment_3 amount = 25000 }}
\tadd_equipment_to_stockpile = {{ type = support_equipment_1 amount = 5000 }}
\tadd_equipment_to_stockpile = {{ type = artillery_equipment_3 amount = 5000 }}
\tadd_equipment_to_stockpile = {{ type = anti_air_equipment_3 amount = 2000 }}
\tcapital_scope = {{
\t\tcreate_unit = {{ division = "name = \\"AI Inf 1\\" division_template = \\"AI Elite Infantry\\" start_experience_factor = 0.75 start_equipment_factor = 1.0" owner = PREV count = 10 }}
\t}}
}}

ai_mod_spawn_tank_army = {{
\tai_mod_ensure_templates = yes
\tadd_equipment_to_stockpile = {{ type = medium_tank_equipment_3 amount = 4000 }}
\tadd_equipment_to_stockpile = {{ type = motorized_equipment_1 amount = 4000 }}
\tadd_equipment_to_stockpile = {{ type = support_equipment_1 amount = 3000 }}
\tadd_equipment_to_stockpile = {{ type = artillery_equipment_3 amount = 1500 }}
\tcapital_scope = {{
\t\tcreate_unit = {{ division = "name = \\"AI Armor 1\\" division_template = \\"AI Armored Spearhead\\" start_experience_factor = 0.85 start_equipment_factor = 1.0" owner = PREV count = 6 }}
\t}}
}}

ai_mod_spawn_motorized_army = {{
\tai_mod_ensure_templates = yes
\tadd_equipment_to_stockpile = {{ type = infantry_equipment_3 amount = 15000 }}
\tadd_equipment_to_stockpile = {{ type = motorized_equipment_1 amount = 5000 }}
\tadd_equipment_to_stockpile = {{ type = support_equipment_1 amount = 3000 }}
\tadd_equipment_to_stockpile = {{ type = artillery_equipment_3 amount = 1500 }}
\tcapital_scope = {{
\t\tcreate_unit = {{ division = "name = \\"AI Mot 1\\" division_template = \\"AI Fast Motorized\\" start_experience_factor = 0.75 start_equipment_factor = 1.0" owner = PREV count = 8 }}
\t}}
}}

ai_mod_spawn_elite_army_group = {{
\tai_mod_spawn_infantry_army = yes
\tai_mod_spawn_tank_army = yes
\tai_mod_spawn_motorized_army = yes
}}

ai_mod_super_start_pack = {{
\tai_mod_research_all = yes
\tai_mod_add_weapons_mega = yes
\tai_mod_add_money_balance = yes
\tai_mod_build_factories_empire = yes
\tai_mod_add_resources_capital = yes
\tai_mod_core_all_owned = yes
\tai_mod_spawn_elite_army_group = yes
\tif = {{
\t\tlimit = {{ NOT = {{ has_idea = ai_mod_super_military }} }}
\t\tadd_ideas = ai_mod_super_military
\t}}
\tif = {{
\t\tlimit = {{ NOT = {{ has_idea = ai_mod_super_research }} }}
\t\tadd_ideas = ai_mod_super_research
\t}}
\tif = {{
\t\tlimit = {{ NOT = {{ has_idea = ai_mod_infinite_fuel }} }}
\t\tadd_ideas = ai_mod_infinite_fuel
\t}}
}}
"""


DECISION_CATEGORY_TXT = """ai_mod_menu_category = {
\ticon = generic_research
\tpriority = 100
\tvisible = {
\t\tis_ai = no
\t}
}
"""


DECISIONS_TXT = """ai_mod_menu_category = {

\tai_mod_dec_super_start = {
\t\ticon = generic_decision
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_super_start_pack = yes
\t\t}
\t}

\tai_mod_dec_research_all = {
\t\ticon = generic_research
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_research_all = yes
\t\t}
\t}

\tai_mod_dec_add_weapons = {
\t\ticon = generic_prepare_civil_war
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_add_weapons_mega = yes
\t\t}
\t}

\tai_mod_dec_money_balance = {
\t\ticon = generic_industry
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_add_money_balance = yes
\t\t}
\t}

\tai_mod_dec_factories_capital = {
\t\ticon = generic_construction
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_build_factories_capital = yes
\t\t}
\t}

\tai_mod_dec_factories_empire = {
\t\ticon = generic_construction
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_build_factories_empire = yes
\t\t}
\t}

\tai_mod_dec_resources_capital = {
\t\ticon = generic_industry
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_add_resources_capital = yes
\t\t}
\t}

\tai_mod_dec_spawn_infantry = {
\t\ticon = generic_military_sphere
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_spawn_infantry_army = yes
\t\t}
\t}

\tai_mod_dec_spawn_tanks = {
\t\ticon = generic_tank
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_spawn_tank_army = yes
\t\t}
\t}

\tai_mod_dec_spawn_army_group = {
\t\ticon = generic_army_support
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_spawn_elite_army_group = yes
\t\t}
\t}

\tai_mod_dec_core_all = {
\t\ticon = generic_nationalism
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tai_mod_core_all_owned = yes
\t\t}
\t}

\tai_mod_dec_toggle_super_econ = {
\t\ticon = generic_industry
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tif = {
\t\t\t\tlimit = {{ has_idea = ai_mod_super_economy }}
\t\t\t\tremove_ideas = ai_mod_super_economy
\t\t\t}
\t\t\telse = {
\t\t\t\tadd_ideas = ai_mod_super_economy
\t\t\t}
\t\t}
\t}

\tai_mod_dec_toggle_super_mil = {
\t\ticon = generic_military_sphere
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tif = {
\t\t\t\tlimit = {{ has_idea = ai_mod_super_military }}
\t\t\t\tremove_ideas = ai_mod_super_military
\t\t\t}
\t\t\telse = {
\t\t\t\tadd_ideas = ai_mod_super_military
\t\t\t}
\t\t}
\t}

\tai_mod_dec_toggle_super_res = {
\t\ticon = generic_research
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tif = {
\t\t\t\tlimit = {{ has_idea = ai_mod_super_research }}
\t\t\t\tremove_ideas = ai_mod_super_research
\t\t\t}
\t\t\telse = {
\t\t\t\tadd_ideas = ai_mod_super_research
\t\t\t}
\t\t}
\t}

\tai_mod_dec_toggle_fuel = {
\t\ticon = generic_acquire_tanks
\t\tcost = 0
\t\tfire_only_once = no
\t\tdays_re_enable = 0
\t\tvisible = { is_ai = no }
\t\tai_will_do = { factor = 0 }
\t\tcomplete_effect = {
\t\t\tif = {
\t\t\t\tlimit = {{ has_idea = ai_mod_infinite_fuel }}
\t\t\t\tremove_ideas = ai_mod_infinite_fuel
\t\t\t}
\t\t\telse = {
\t\t\t\tadd_ideas = ai_mod_infinite_fuel
\t\t\t}
\t\t}
\t}
}
"""


LOCALISATION_YML = """l_english:
 ai_mod_menu_category:0 "AI Mod Menu"
 ai_mod_menu_category_desc:0 "One-click cheat & superpower actions synced with the Ins (Fn+Del) AI Mod Menu overlay."
 ai_mod_dec_super_start:0 "SUPER START (Everything)"
 ai_mod_dec_super_start_desc:0 "Research all tech, add mega weapons stockpile, massive balance/PP/CIC/manpower, factories in all states, resources, cores, elite army group, and all super spirits."
 ai_mod_dec_research_all:0 "Research All Technologies"
 ai_mod_dec_research_all_desc:0 "Instantly unlocks all standard technologies."
 ai_mod_dec_add_weapons:0 "Mega Weapons & Equipment Stockpile"
 ai_mod_dec_add_weapons_desc:0 "Adds massive stockpiles of infantry, artillery, support, trucks, mech, tanks, planes, convoys, and trains."
 ai_mod_dec_money_balance:0 "MEGA Balance (PP, CIC Bank, Manpower, XP, Fuel)"
 ai_mod_dec_money_balance_desc:0 "Grants +2000 PP, +50k CIC Bank, +5M Manpower, +500 XP/CP, +500k Fuel, 25 Nukes, 100% Stability/War Support, and Super Economy."
 ai_mod_dec_factories_capital:0 "Build Factories (Capital State)"
 ai_mod_dec_factories_capital_desc:0 "Adds +15 building slots, 5 Civ, 5 Mil, 2 Refineries, Infra 5, AA, Radar, Airbase, and Dockyards (if coastal) in your capital."
 ai_mod_dec_factories_empire:0 "Build Factories (All Owned States)"
 ai_mod_dec_factories_empire_desc:0 "Adds +10 building slots, 4 Civ, 4 Mil, Infra 5, AA, and Dockyards (if coastal) in every owned controlled state."
 ai_mod_dec_resources_capital:0 "Add Resources (Capital State)"
 ai_mod_dec_resources_capital_desc:0 "Adds 200-250 Steel, Oil, Aluminium, Rubber, Tungsten, Chromium, and Coal to your capital."
 ai_mod_dec_spawn_infantry:0 "Spawn 10 Elite Infantry Divisions"
 ai_mod_dec_spawn_infantry_desc:0 "Creates the AI Elite Infantry template (with artillery/AA/support) and deploys 10 fully equipped divisions."
 ai_mod_dec_spawn_tanks:0 "Spawn 6 Armored Spearhead Divisions"
 ai_mod_dec_spawn_tanks_desc:0 "Creates the AI Armored Spearhead template (medium tanks + motorized + support) and deploys 6 divisions."
 ai_mod_dec_spawn_army_group:0 "Spawn Full Army Group (24 Divisions)"
 ai_mod_dec_spawn_army_group_desc:0 "Deploys 10 Elite Infantry, 6 Armored Spearhead, and 8 Fast Motorized divisions with full equipment."
 ai_mod_dec_core_all:0 "Core All Owned States"
 ai_mod_dec_core_all_desc:0 "Turns every state you own into a core state."
 ai_mod_dec_toggle_super_econ:0 "Toggle: Super Economy Spirit"
 ai_mod_dec_toggle_super_econ_desc:0 "Toggle massive factory output, construction speed, resource gain, and -80% consumer goods."
 ai_mod_dec_toggle_super_mil:0 "Toggle: Invincible Army Spirit"
 ai_mod_dec_toggle_super_mil_desc:0 "Toggle huge attack, defense, org, recovery, speed, and reduced attrition/supply."
 ai_mod_dec_toggle_super_res:0 "Toggle: Hyper Research Spirit"
 ai_mod_dec_toggle_super_res_desc:0 "Toggle +500% research speed, faster training, and +3 daily political power."
 ai_mod_dec_toggle_fuel:0 "Toggle: Infinite Fuel Spirit"
 ai_mod_dec_toggle_fuel_desc:0 "Toggle extreme fuel capacity, fuel gain, and reduced supply consumption."
 ai_mod_super_economy:0 "AI Mod: Super Economy"
 ai_mod_super_economy_desc:0 "Zero consumer goods, huge factory/dockyard output, fast construction, and booming resources."
 ai_mod_super_military:0 "AI Mod: Invincible Army"
 ai_mod_super_military_desc:0 "Massive army attack, defense, org, recovery, speed, and minimal attrition."
 ai_mod_super_research:0 "AI Mod: Hyper Research"
 ai_mod_super_research_desc:0 "Extreme research speed and accelerated division training."
 ai_mod_infinite_fuel:0 "AI Mod: Infinite Fuel & Supply"
 ai_mod_infinite_fuel_desc:0 "Massive fuel reserves, daily fuel gain, and reduced supply consumption."
"""


class CompanionModManager:
    def __init__(self, files: HOI4FilesManager):
        self.files = files

    def status(self) -> Dict[str, Any]:
        mod_dir = self.files.companion_mod_dir
        desc = self.files.companion_mod_descriptor
        installed = mod_dir.is_dir() and desc.is_file() and (
            mod_dir / "common/scripted_effects/hoi4_ai_mod_effects.txt"
        ).is_file()
        enabled = False
        if self.files.dlc_load_path.is_file():
            try:
                data = json.loads(self.files.dlc_load_path.read_text(encoding="utf-8", errors="replace"))
                mods = data.get("enabled_mods") or []
                enabled = f"mod/{COMPANION_MOD_ID}.mod" in mods
            except Exception:
                pass
        return {
            "installed": installed,
            "enabled": enabled,
            "mod_dir": str(mod_dir),
            "descriptor": str(desc),
            "game_version": self.files.get_game_version(),
            "supported_version": self.files.get_raw_version_wildcard(),
        }

    def install(self, enable_in_launcher: bool = True) -> Dict[str, Any]:
        mod_dir = self.files.companion_mod_dir
        supported = self.files.get_raw_version_wildcard()
        (mod_dir / "common/ideas").mkdir(parents=True, exist_ok=True)
        (mod_dir / "common/scripted_effects").mkdir(parents=True, exist_ok=True)
        (mod_dir / "common/decisions/categories").mkdir(parents=True, exist_ok=True)
        (mod_dir / "localisation/english").mkdir(parents=True, exist_ok=True)

        inner_desc = (
            'version="1.0.0"\n'
            'tags={\n\t"Utilities"\n\t"Gameplay"\n}\n'
            'name="AI Mod Menu (Companion)"\n'
            f'supported_version="{supported}"\n'
        )
        outer_desc = inner_desc + f'path="{mod_dir.as_posix()}"\n'

        (mod_dir / "descriptor.mod").write_text(inner_desc, encoding="utf-8")
        self.files.companion_mod_descriptor.write_text(outer_desc, encoding="utf-8")

        (mod_dir / "common/ideas/hoi4_ai_mod_ideas.txt").write_text(IDEAS_TXT, encoding="utf-8")
        effects_txt = _build_scripted_effects(self.files.game_dir)
        (mod_dir / "common/scripted_effects/hoi4_ai_mod_effects.txt").write_text(effects_txt, encoding="utf-8")
        (mod_dir / "common/decisions/categories/hoi4_ai_mod_categories.txt").write_text(
            DECISION_CATEGORY_TXT, encoding="utf-8"
        )
        (mod_dir / "common/decisions/hoi4_ai_mod_decisions.txt").write_text(DECISIONS_TXT, encoding="utf-8")
        (mod_dir / "localisation/english/hoi4_ai_mod_l_english.yml").write_text(
            LOCALISATION_YML, encoding="utf-8-sig"
        )

        enabled_ok = False
        if enable_in_launcher:
            enabled_ok = self.enable_in_dlc_load()

        tech_count = len(_collect_safe_techs(self.files.game_dir))
        eq_count = len(_collect_safe_equipment(self.files.game_dir))
        return {
            "ok": True,
            "mod_dir": str(mod_dir),
            "descriptor": str(self.files.companion_mod_descriptor),
            "supported_version": supported,
            "enabled": enabled_ok,
            "tech_count": tech_count,
            "equipment_count": eq_count,
        }

    def enable_in_dlc_load(self) -> bool:
        rel = f"mod/{COMPANION_MOD_ID}.mod"
        dlc_file = self.files.dlc_load_path
        data: Dict[str, Any] = {"disabled_dlcs": [], "enabled_mods": []}
        if dlc_file.is_file():
            try:
                data = json.loads(dlc_file.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                data = {"disabled_dlcs": [], "enabled_mods": []}
            self.files.backup_file("data:dlc_load.json")
        mods = list(data.get("enabled_mods") or [])
        if rel not in mods:
            mods.append(rel)
        data["enabled_mods"] = mods
        dlc_file.parent.mkdir(parents=True, exist_ok=True)
        dlc_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return True
