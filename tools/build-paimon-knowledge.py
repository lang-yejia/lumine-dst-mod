"""Export the Mod handbook and its read-only tool contract as versioned data."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MOD = ROOT / "mod/lumine"
PACK = ROOT / "services/paimon-guide/knowledge.json"
REVISION = MOD / "scripts/paimon/bridge_revision.lua"
MATERIAL_NAMES = {
    "hermit_pearl": "珍珠之泪", "vault_key": "圣所钥石", "atrium_key": "远古钥匙",
    "alterguardianhatshard": "启迪碎片", "wagpunk_floor_kit": "基底扩展器",
    "dragon_scales": "龙蝇鳞片", "atrium_ritual_organ_bat": "枯萎喉头",
    "atrium_ritual_organ_rocky": "枯萎钳爪", "atrium_ritual_organ_worm": "枯萎内脏",
    "fossil_piece": "化石碎片", "shadowheart": "暗影中庭", "dreadstone": "绝望石",
    "archive_resonator_item": "星象探测仪", "gestalt_cage": "幻灵捕获器",
}


def stable_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def build(dst_build):
    sys.path.insert(0, str(ROOT / ".tools/journey-lua"))
    try:
        from lupa.lua51 import LuaRuntime
    except ImportError as error:
        raise SystemExit("Install tests/requirements.txt into .tools/journey-lua before building.") from error
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.globals().STRINGS = lua.table(NAMES=lua.table_from({k.upper(): v for k, v in MATERIAL_NAMES.items()}))
    lua.globals().read_module = lambda name: (MOD / "scripts" / (name + ".lua")).read_text(encoding="utf-8-sig")
    lua.execute("table.insert(package.loaders, 1, function(name) return assert(loadstring(read_module(name))) end)")
    load = lua.globals().require
    entries = load("journey/expedition_index").Entries()
    rows = []
    for _, entry in entries.items():
        kind = entry.kind
        key = entry.step_id or entry.id or "overview"
        row = {"id": kind + "/" + key, "title": entry.title, "path": entry.path,
               "terms": entry.name_key + " " + (entry.material_key or ""),
               "text": entry.body, "jump": {"kind": kind, "id": key},
               "source": "journey/" + {"boss": "boss_guides", "chapter": "catalog"}.get(kind, "expedition_routes") + ".lua"}
        if kind in {"lunar", "shadow"}:
            row["terms"] += " " + kind
        rows.append(row)
    rows.sort(key=lambda row: row["id"])
    if len(rows) != len({row["id"] for row in rows}):
        raise SystemExit("Duplicate handbook source IDs.")
    contract = load("paimon/bridge_contract")
    goals = load("paimon/advisor_rules").GOALS
    route_goals = load("paimon/advisor_journey").GOALS
    query_targets = {}
    for key, spec in load("paimon/advisor_query").TARGETS.items():
        entry = {"kind": spec.kind, "text": spec.text, "aliases": list(spec.aliases.values())}
        if spec.kind == "recipe" and spec.route and goals[spec.route]:
            entry["page_tab"] = goals[spec.route].tab
            entry["page_title"] = goals[spec.route].title
        for field in ("item", "route", "amount", "where", "mutation_tuning", "journey_route", "base_target"):
            if spec[field] is not None:
                entry[field] = spec[field]
        if spec.guide:
            entry["source"] = spec.guide_kind + "/" + spec.guide
        if spec.requirements:
            entry["items"] = {part[1]: part[2] for part in spec.requirements.values()}
        query_targets[key] = entry
    if any(spec.get("source") not in {None, *(row["id"] for row in rows)} for spec in query_targets.values()):
        raise SystemExit("Missing query handbook source.")
    if any("base_target" in spec and spec["base_target"] not in query_targets for spec in query_targets.values()):
        raise SystemExit("Missing registered base form in query catalog.")
    mod_version = re.search(r'^version\s*=\s*"([^"]+)"', (MOD / "modinfo.lua").read_text(encoding="utf-8"), re.M)[1]
    data = {"protocol": contract.protocol_version, "mod_version": mod_version, "dst_build": dst_build,
            "documents": rows, "goals": sorted(goals.keys()), "query_targets": query_targets,
            "bundle_goal": contract.bundle_goal, "bundle_limit": contract.bundle_limit,
            "ai_context_version": contract.ai_context_version,
            "answer_generation": {key: list(value.values()) if key in ("kinds", "links") else
                                  dict(value.items()) if key == "link_kinds" else value
                                  for key, value in contract.answer_generation.items()
                                  if key in {"version", "lifetime", "max_card_bytes", "max_page_bytes",
                                             "max_cards", "max_pages", "kinds", "links", "link_kinds"}},
            "goal_aliases": {key: [goal.aliases[index] for index in range(1, len(goal.aliases) + 1)]
                             for key, goal in route_goals.items()},
            "tools": {key: dict(spec.items()) for key, spec in contract.tools.items()}}
    revision = hashlib.sha256(stable_json(data)).hexdigest()
    data["content_rev"] = revision
    lua_revision = ('-- Generated by tools/build-paimon-knowledge.py.\n'
                    f'return {{mod_version = "{mod_version}", content_rev = "{revision}"}}\n')
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n", lua_revision


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dst-build", default="26797476")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for path, content in zip((PACK, REVISION), build(args.dst_build)):
        if args.check:
            if path.read_text(encoding="utf-8") != content:
                raise SystemExit(f"Stale generated file: {path.relative_to(ROOT)}")
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
        print(path.relative_to(ROOT))
