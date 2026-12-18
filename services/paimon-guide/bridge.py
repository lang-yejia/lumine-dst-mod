"""Version 2 loopback exchange with a bounded, deterministic mock workflow."""

from dataclasses import dataclass
import re
from threading import Lock
from time import monotonic

from knowledge import normalize


MAX_BYTES = 12288
LIFETIME = 12
MAX_JOBS = 24
BASE = {"protocol_version", "mod_version", "content_rev", "scope", "request_id", "fact_rev", "kind"}
EXTRAS = {
    "start": {"question", "goal"},
    "poll": set(),
    "cancel": set(),
    "tool_result": {"call_id", "result"},
}
IDENT = re.compile(r"[a-zA-Z0-9_:.\-]+\Z")
ROUTES = ("journey_lunar", "journey_shadow")
ROUTE_STATES = {"complete", "active", "remote", "aftermath", "robot_defeated"}
LOCAL_PREPARATIONS = dict(zip(ROUTES, ("detector_cave", "shadowheart_surface")))
QUERY_INTENTS = {"summon": ("guide", "world"), "guide": ("guide", "world"),
                 "item": ("guide", "materials", "handoff"), "recipe": ("recipe",), "route": ("guide", "progress")}


class BridgeError(ValueError):
    pass


def string(value, maximum=120, identifier=False):
    return (isinstance(value, str) and bool(value.strip()) and not any(0xD800 <= ord(char) <= 0xDFFF for char in value)
            and len(value.encode("utf-8")) <= maximum
            and (not identifier or IDENT.fullmatch(value) is not None)
            and not any(ord(char) < 32 for char in value))


def count(value, cap=1_000_000):
    return type(value) is int and 0 <= value <= cap


def validate_routes(result):
    rows = result.get("routes") if isinstance(result, dict) and result.keys() == {"routes"} else None
    if not isinstance(rows, list) or len(rows) != 2:
        raise BridgeError("invalid_routes")
    for goal, row in zip(ROUTES, rows):
        if (not isinstance(row, dict) or not {"goal", "state", "title"} <= row.keys()
                or row.keys() - {"goal", "state", "title", "materials", "guide_source", "preparation", "action"}
                or row["goal"] != goal
                or not string(row["state"], 30, True) or row["state"] not in ROUTE_STATES
                or not string(row["title"], 180) or not materials(row.get("materials", []))
                or ("materials" in row and row["state"] in {"complete", "remote"})
                or ("preparation" in row and (row["state"] != "remote"
                                               or row["preparation"] != LOCAL_PREPARATIONS[goal]))
                or ("action" in row and (not string(row["action"], 540) or row["state"] == "complete"
                                        or row["state"] == "remote" and "preparation" not in row))
                or ("guide_source" in row and not string(row["guide_source"], 120))):
            raise BridgeError("invalid_routes")
        parts = row.get("materials", [])
        if (any(part.keys() != {"item", "name", "required", "carried", "equipped"} or not part["required"]
                for part in parts) or len({part["item"] for part in parts}) != len(parts)):
            raise BridgeError("invalid_routes")


def validate_start(data, knowledge):
    if not string(data.get("question"), 600) or not string(data.get("goal"), 48, True) or data["goal"] not in knowledge.goals:
        raise BridgeError("invalid_start")
    if ("route_intent" in data and (data["route_intent"] not in ("progress", "materials")
                                   or data["goal"] not in knowledge.aliases or data.get("compare"))):
        raise BridgeError("invalid_route_intent")


def progress(data, goal):
    return (isinstance(data, dict) and data.get("goal") == goal
            and data.keys() <= {"goal", "title", "step", "confirmed", "detail", "source", "previous_day", "previous_title",
                                "guide_source", "route_state"}
            and string(data.get("title"), 180) and string(data.get("step"), 80, True)
            and type(data.get("confirmed")) is bool
            and all(key not in data or string(data[key], size)
                    for key, size in (("detail", 600), ("source", 80), ("previous_title", 180), ("guide_source", 120),
                                      ("route_state", 30)))
            and ("previous_day" not in data or count(data["previous_day"])))


def materials(data):
    if not isinstance(data, list) or len(data) > 5:
        return False
    for row in data:
        if not isinstance(row, dict) or not string(row.get("item"), 80, True) or not string(row.get("name"), 180):
            return False
        keys = {"required", "carried", "equipped", "camp", "declared", "last_seen", "last_day"}
        if row.keys() - keys - {"item", "name", "need"} or not all(count(row.get(key)) for key in ("required", "carried", "equipped")):
            return False
        if any(not count(row[key]) for key in row.keys() & keys):
            return False
        if "need" in row:
            need = row["need"]
            quantities = {"missing", "unequip", "fetch", "remaining"}
            if (not isinstance(need, dict) or need.keys() != quantities | {"camp_known"}
                    or type(need["camp_known"]) is not bool or not all(count(need[key]) for key in quantities)
                    or need["missing"] > row["required"]
                    or need["missing"] != need["unequip"] + need["fetch"] + need["remaining"]
                    or need["unequip"] > row["equipped"] or need["fetch"] > row.get("camp", 0)
                    or (not need["camp_known"] and need["fetch"])):
                return False
    return True


def recipe_readiness(data):
    if (not isinstance(data, dict) or not {"name", "state"} <= data.keys()
            or data.keys() - {"name", "state", "station", "technology", "shortages"}
            or not string(data["name"], 180)
            or "station" in data and not string(data["station"], 100)
            or data["state"] not in ("complete", "owned", "unknown", "ineligible", "blocked", "ready", "technology")):
        return False
    state, technology = data["state"], data.get("technology")
    if ((state in ("blocked", "ready", "technology")) != ("technology" in data)
            or "technology" in data and technology not in ("ready", "missing")
            or state == "ready" and technology != "ready" or state == "technology" and technology != "missing"
            or "shortages" in data and state != "blocked"):
        return False
    shortages = data.get("shortages", [])
    return (isinstance(shortages, list) and len(shortages) <= 5
            and all(isinstance(row, dict) and row.keys() == {"item", "name", "amount", "unequip", "fetch"}
                    and string(row["item"], 80, True) and string(row["name"], 180)
                    and all(count(row[key]) for key in ("amount", "unequip", "fetch")) and row["amount"] > 0
                    and row["unequip"] + row["fetch"] <= row["amount"] for row in shortages)
            and len({row["item"] for row in shortages}) == len(shortages))


RECIPE_STEPS = {"complete", "owned", "ready", "technology", "ineligible", "unknown", "equipped",
                "retrieve_camp", "retrieve_declared", "materials"}


def validate_result(output, result, goal):
    if output == "progress":
        valid = progress(result, goal)
    else:
        opts = {"materials", "goal"}
        if output == "preconditions":
            opts.add("progress")
        if output == "recipe":
            opts.update({"step", "station", "recipe", "parents", "readiness"})
        if goal == "upgrade":
            opts.add("recipe_action")
        valid = (isinstance(result, dict) and result.get("goal") == goal and result.keys() <= opts
                 and materials(result.get("materials", [])))
        if valid and "recipe_action" in result:
            action = result["recipe_action"]
            valid = (isinstance(action, dict) and action.keys() <= {"step", "item", "name", "station"}
                     and string(action.get("step"), 30, True) and action["step"] in RECIPE_STEPS
                     and all(key not in action or string(action[key], maximum, key == "item")
                             for key, maximum in (("item", 80), ("name", 180), ("station", 100))))
        if valid and output == "preconditions":
            valid = progress(result.get("progress"), goal)
        if valid and output == "recipe":
            parents = result.get("parents", [])
            valid = (string(result.get("step"), 80, True) and isinstance(parents, list)
                     and len(parents) <= 4 and all(string(parent, 80, True) for parent in parents)
                     and ("station" not in result or string(result["station"], 100))
                     and ("recipe" not in result or string(result["recipe"], 80, True))
                     and ("readiness" not in result or recipe_readiness(result["readiness"])))
    if not valid:
        raise BridgeError("invalid_tool_result")


def material_need(row):
    if "need" in row:
        return row["need"]
    missing = max(0, row["required"] - row["carried"])
    unequip = min(missing, row["equipped"])
    fetch = min(missing - unequip, row.get("camp", 0))
    return {"missing": missing, "unequip": unequip, "fetch": fetch,
            "remaining": missing - unequip - fetch, "camp_known": "camp" in row}


def describe_material(row):
    name, need = row["name"], material_need(row)
    remaining = need["remaining"]
    actions = []
    if need["unequip"]:
        actions.append(f"把装备栏里的{name} ×{need['unequip']} 卸回背包")
    if need["fetch"]:
        actions.append(f"从营地取回{name} ×{need['fetch']}")
    if remaining:
        if need["camp_known"]:
            actions.append(f"补齐差的{name} ×{remaining}" if actions else f"补齐{name} ×{remaining}")
        else:
            actions.append(f"核实营地有没有{name}，还需 {remaining} 件")
    text = "先" + "，再".join(actions) + "。"
    if remaining and row.get("declared"):
        text += "你登记的数量为自报。"
    elif remaining and row.get("last_day"):
        text += "上次营地记录只供参考。"
    return text, remaining > 0 and not need["camp_known"]


def describe_recipe(result):
    action = result.get("recipe_action")
    if not action and result.get("step") in RECIPE_STEPS:
        action = {"step": result["step"], "station": result.get("station"), "name": result.get("title")}
    if not action:
        return None
    step = action["step"]
    name = f"「{action['name']}」" if action.get("name") else "这件装备"
    if step == "complete":
        return "制作目标已完成。", False
    if step == "owned":
        return f"已持有{name}成品。", False
    if step == "ready":
        return f"现在可以制作{name}。", False
    if step == "technology":
        text = f"先到{action['station']}旁确认能否制作{name}。" if action.get("station") else "先满足配方的科技条件。"
        return text, False
    if step == "ineligible":
        return "当前角色无法学习这张配方。", False
    if step == "unknown":
        return "当前版本的配方待核实。", True

    selected = next((row for row in result.get("materials", [])
                     if (not action.get("item") or row["item"] == action["item"]) and material_need(row)["missing"]), None)
    if selected:
        if step == "retrieve_declared":
            return f"先核实自报的{selected['name']}，再取回可用材料。", True
        return describe_material(selected)
    return "当前制作材料待核实。", True


@dataclass
class Job:
    start: dict
    expires: float
    tool: str | None = None
    requested: bool = False
    result: dict | None = None
    terminal: dict | None = None


class Bridge:
    optional_start_fields = {"route_intent"}
    optional_fields = {}
    protocol_version = 2
    fields = EXTRAS

    def __init__(self, knowledge, clock=monotonic):
        self.knowledge = knowledge
        self.clock = clock
        self.jobs = {}
        self.lock = Lock()

    def validate(self, data):
        if not isinstance(data, dict) or type(data.get("protocol_version")) is not int or data["protocol_version"] != self.protocol_version:
            raise BridgeError("unsupported_protocol")
        if data.get("content_rev") != self.knowledge.revision or data.get("mod_version") != self.knowledge.mod_version:
            raise BridgeError("content_mismatch")
        kind, scope = data.get("kind"), data.get("scope")
        if not isinstance(kind, str) or kind not in self.fields:
            raise BridgeError("invalid_fields")
        required = BASE | self.fields[kind]
        optional = self.optional_start_fields if kind == "start" else self.optional_fields.get(kind, set())
        if not required <= data.keys() <= required | optional:
            raise BridgeError("invalid_fields")
        if (not isinstance(scope, dict) or scope.keys() != {"load", "shard", "window"}
                or not string(scope["load"], 64, True) or not string(scope["shard"], 48, True)
                or not count(scope["window"]) or not string(data["request_id"], 48, True)
                or not count(data["fact_rev"], 10_000_000)):
            raise BridgeError("invalid_scope")
        if kind == "start":
            validate_start(data, self.knowledge)
        if kind == "tool_result" and not string(data["call_id"], 48, True):
            raise BridgeError("invalid_call_id")

    def exchange(self, data):
        self.validate(data)
        scope = data["scope"]
        epoch = (scope["load"], scope["shard"], scope["window"])
        key = (*epoch, data["request_id"])
        with self.lock:
            now = self.clock()
            self.jobs = {key: job for key, job in self.jobs.items() if job.expires > now}
            job = self.jobs.get(key)
            kind = data["kind"]
            if job and job.start["fact_rev"] != data["fact_rev"]:
                raise BridgeError("stale_facts")
            if kind == "start":
                if job:
                    if job.terminal and job.terminal.get("code") == "cancelled":
                        return job.terminal
                    if job.start != data:
                        raise BridgeError("duplicate_conflict")
                    return self.reply(data, "pending")
                if len(self.jobs) >= MAX_JOBS or any(
                    scope_key[:3] == epoch and not current.terminal for scope_key, current in self.jobs.items()
                ):
                    raise BridgeError("busy")
                self.jobs[key] = Job(data, now + LIFETIME, self.select_tool(data))
                return self.reply(data, "pending")
            if not job:
                if kind == "cancel":
                    terminal = self.reply(data, "error", code="cancelled")
                    if len(self.jobs) < MAX_JOBS:
                        self.jobs[key] = Job(data, now + LIFETIME, terminal=terminal)
                    return terminal
                raise BridgeError("unknown_or_expired")
            if kind == "cancel":
                job.terminal = self.reply(data, "error", code="cancelled")
                return job.terminal
            if kind == "tool_result":
                if job.terminal and job.terminal.get("code") == "cancelled":
                    return job.terminal
                if not job.tool or not job.requested or data["call_id"] != "lookup-1":
                    raise BridgeError("unexpected_tool_result")
                self.validate_tool_result(job.tool, data["result"], job.start["goal"])
                if job.result is not None and job.result != data["result"]:
                    raise BridgeError("duplicate_conflict")
                job.result = data["result"]
            if job.terminal:
                return job.terminal
            if job.tool and job.result is None:
                job.requested = True
                return self.reply(data, "tool_request", call_id="lookup-1", tool=job.tool,
                                  tool_version=self.knowledge.tools[job.tool]["version"],
                                  args={"goal": job.start["goal"]})
            job.terminal = self.answer(job)
            return job.terminal

    def select_tool(self, data):
        if data["goal"] == self.knowledge.bundle_goal:
            return "get_question_evidence"
        if data["goal"] in self.knowledge.query_targets:
            return "get_query_evidence"
        if "route_intent" in data:
            return "get_preconditions"
        text = normalize(data["question"])
        if data["goal"] == "upgrade" and any(term in text for term in ("配方", "制作", "锯片", "折叠工具")):
            return "get_recipe_path"
        if any(term in text for term in ("基地", "营地", "身上", "背包", "还缺", "库存")):
            return "get_inventory"
        if any(term in text for term in ("前置", "条件", "准备好")):
            return "get_preconditions"
        if any(term in text for term in ("下一步", "进度", "继续", "现在", "打完")):
            return "get_progress"
        return None

    @staticmethod
    def reply(data, kind, **fields):
        return {**{key: data[key] for key in BASE - {"kind"}}, "kind": kind, **fields}

    def answer(self, job):
        result = job.result or {}
        if job.tool == "get_question_evidence":
            return self.reply(job.start, "answer", fact="", mode="mock", references=[])
        if job.tool == "get_query_evidence":
            return self.query_answer(job.start, result, "mock")
        if "route_intent" in job.start:
            return self.scoped_route_answer(job.start, result, "mock")
        current = result if job.tool == "get_progress" else result.get("progress", {})
        fact = ""
        recommendation = describe_recipe(result) if job.tool == "get_recipe_path" else None
        if recommendation:
            fact = recommendation[0]
        elif current:
            fact = f"当前建议：{current['title']}。"
            if current.get("detail"):
                fact += current["detail"]
            if current.get("previous_day"):
                previous = current.get("previous_title", "此前已核实的阶段")
                fact += f"第{current['previous_day']}天的历史记录是「{previous}」。"
        elif job.tool and result.get("materials"):
            rows = []
            ordered = sorted(result["materials"], key=lambda item: item["carried"] >= item["required"])
            for item in ordered[:2]:
                held = item["carried"] + item["equipped"]
                count_text = f"身上{held}/{item['required']}"
                if item["equipped"]:
                    count_text += f"（装备中{item['equipped']}）"
                count_text += f"，营地{item['camp']}" if "camp" in item else "，营地待核实"
                if item.get("declared"):
                    count_text += f"，另有自报{item['declared']}"
                rows.append(f"{item['name']} {count_text}")
            fact = "；".join(rows) + "。"
        elif job.tool:
            fact = "当前步骤没有可供核实的材料清单。"
        if result.get("station") and not recommendation:
            fact = f"制作站：{result['station']}。" + fact

        rows = self.knowledge.search(job.start["question"], job.start["goal"])
        current_guide = self.knowledge.documents.get(current.get("guide_source"))
        if current_guide:
            rows = [current_guide] + [row for row in rows if row["id"] != current_guide["id"]]
        references = [{"source_id": row["id"], "jump": row["jump"]} for row in rows[:2]]
        if not fact and not references:
            fact = "这版手册没有找到相关资料。可以试试首领名称、物品名或对应主线。"
        return self.reply(job.start, "answer", fact=fact, references=references, mode="mock")

    def validate_tool_result(self, tool, result, goal):
        if tool == "get_question_evidence":
            self.validate_bundle(result, goal)
            return
        if tool != "get_query_evidence":
            validate_result(self.knowledge.tools[tool]["output"], result, goal)
            return
        spec = self.knowledge.query_targets.get(goal)
        payload_fields = {"summon": {"site", "materials"}, "guide": {"boss_world"}, "item": {"item"},
                          "recipe": {"recipe"}, "route": {"progress"}}
        if (not spec or not isinstance(result, dict) or result.get("goal") != goal
                or result.keys() - {"goal", "reference", "intent"} - payload_fields[spec["kind"]]):
            raise BridgeError("invalid_query_evidence")
        kind = spec["kind"]
        intent = result.get("intent")
        if "intent" in result and intent not in QUERY_INTENTS[kind]:
            raise BridgeError("invalid_query_intent")
        expected_payload = {"summon": "site", "guide": "boss_world", "item": "item", "route": "progress"}.get(kind)
        if intent is not None and expected_payload:
            needs_live = intent in ("world", "progress", "materials") and (kind != "guide" or bool(spec.get("mutation_tuning")))
            if (expected_payload in result) != needs_live or kind == "summon" and not needs_live and "materials" in result:
                raise BridgeError("invalid_query_evidence")
        source = spec.get("source")
        if kind == "route" and intent != "guide":
            route_progress = result.get("progress")
            if not progress(route_progress, spec["route"]):
                raise BridgeError("invalid_query_evidence")
            observed_source = route_progress.get("guide_source", "")
            if observed_source.startswith(source.split("/")[0] + "/"):
                source = observed_source
        if source:
            document = self.knowledge.documents.get(source)
            if not document or result.get("reference") != {"source_id": source, "jump": document["jump"]}:
                raise BridgeError("invalid_query_reference")
        elif "reference" in result:
            raise BridgeError("invalid_query_reference")
        if kind == "item" and intent in (None, "materials"):
            self.validate_query_item(spec, result.get("item"))
        elif kind == "recipe":
            validate_result("recipe", result.get("recipe"), spec["route"])
        elif kind == "summon" and intent in (None, "world"):
            self.validate_summon(spec, result)
        elif kind == "guide" and "boss_world" in result:
            self.validate_boss_world(spec, result["boss_world"])

    def validate_bundle(self, result, goal):
        if (goal != self.knowledge.bundle_goal or not isinstance(result, dict)
                or result.keys() != {"goal", "parts"} or result["goal"] != goal
                or not isinstance(result["parts"], list) or not 1 <= len(result["parts"]) <= self.knowledge.bundle_limit):
            raise BridgeError("invalid_question_evidence")
        for part in result["parts"]:
            if not isinstance(part, dict) or not isinstance(part.get("goal"), str) or "intent" not in part:
                raise BridgeError("invalid_question_part")
            target, intent = part["goal"], part["intent"]
            if target == "routes" and intent == "compare" and part.keys() == {"goal", "intent", "routes"}:
                validate_routes({"routes": part["routes"]})
            elif target == "tracking" and intent == "tracking":
                if (not part.keys() <= {"goal", "intent", "tracked", "paused"}
                        or type(part.get("paused")) is not bool
                        or ("tracked" not in part and part["paused"])
                        or ("tracked" in part and (not isinstance(part["tracked"], str)
                            or part["tracked"] not in self.knowledge.tracking_goals))):
                    raise BridgeError("invalid_tracking")
            elif target in ROUTES and intent in ("progress", "materials"):
                facts = {key: value for key, value in part.items() if key not in ("intent", "reference")}
                validate_result("preconditions", facts, target)
                if part.get("reference") != self.route_reference(target, part["progress"]):
                    raise BridgeError("invalid_query_reference")
            else:
                self.validate_tool_result("get_query_evidence", part, target)

    @staticmethod
    def validate_boss_world(spec, live):
        flags = ("yes", "no", "unknown")
        required = {"scope", "enabled", "active", "mutation"}
        if (not spec.get("mutation_tuning") or not isinstance(live, dict)
                or not required <= live.keys() <= required | {"history"}
                or live["scope"] not in ("surface", "cave")
                or any(live[key] not in flags for key in required - {"scope"})
                or (live["scope"] == "cave" and any(live[key] != "unknown" for key in required - {"scope"}))):
            raise BridgeError("invalid_boss_world")
        if "history" in live:
            history = live["history"]
            if (live["active"] != "unknown" or live["mutation"] == "no" or not isinstance(history, dict)
                    or history.keys() != {"scope", "shard", "day", "active"}
                    or history["scope"] != "surface" or history["active"] not in ("yes", "no")
                    or not isinstance(history["shard"], str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", history["shard"])
                    or type(history["day"]) is not int or not 1 <= history["day"] <= 1_000_000):
                raise BridgeError("invalid_boss_world_history")

    @staticmethod
    def validate_query_item(spec, item):
        quantities = {"carried", "camp", "declared", "last_seen", "last_day", "placed"}
        if (not isinstance(item, dict) or item.get("scope") not in ("local", "remote")
                or item.keys() - quantities - {"scope", "installed"}
                or any(not count(item[key]) for key in item.keys() & quantities)
                or ("last_seen" in item) != ("last_day" in item)
                or ("camp" in item and "last_seen" in item)
                or ("placed" in item and (spec["item"] != "fossil_piece" or not 1 <= item["placed"] <= spec["amount"]))
                or ("installed" in item and (spec["item"] != "atrium_key"
                                              or item["installed"] not in ("inserted", "empty", "unknown")))
                or (item["scope"] == "remote" and ("placed" in item or item.get("installed") in ("inserted", "empty")))):
            raise BridgeError("invalid_query_item")

    @staticmethod
    def validate_summon(spec, result):
        if "site" not in result:
            raise BridgeError("invalid_boss_summon")
        site = result["site"]
        flags = {"yes", "no", "unknown"}
        domains = {"shard": {"surface", "cave"}, "atrium": flags, "key": {"inserted", "empty", "unknown"},
                   "gate": {"ready", "blocked", "unknown"}, "bones": {"ready", "wrong", "partial", "unknown"},
                   "night": flags, "stalker": flags}
        if (not isinstance(site, dict) or not domains.keys() <= site.keys() <= domains.keys() | {"placed"}
                or any(not isinstance(site[key], str) or site[key] not in options for key, options in domains.items())):
            raise BridgeError("invalid_boss_summon")
        if (site["shard"] == "surface" and any(site[key] != "unknown" for key in domains if key != "shard")
                or site["atrium"] != "yes" and any(site[key] != "unknown" for key in ("key", "gate", "bones"))
                or site["gate"] == "ready" and site["key"] != "inserted"):
            raise BridgeError("invalid_boss_summon")
        required = dict(spec["items"])
        placed = site.get("placed")
        full = required["fossil_piece"]
        if ((site["bones"] in {"ready", "partial"}) != ("placed" in site)
                or "placed" in site and (type(placed) is not int or not 1 <= placed <= full
                                          or (placed == full) != (site["bones"] == "ready"))):
            raise BridgeError("invalid_boss_summon")
        required["fossil_piece"] -= placed or 0
        if site["key"] != "empty":
            required["atrium_key"] = 0
        rows = result.get("materials", [])
        if not materials(rows) or (rows and (
            any(not {"item", "name", "required", "carried", "equipped"} <= row.keys()
                or row.keys() - {"item", "name", "required", "carried", "equipped", "camp"}
                or required.get(row["item"], 0) != row["required"] or not row["required"] for row in rows)
            or len(rows) != sum(amount > 0 for amount in required.values())
            or len({row["item"] for row in rows}) != len(rows)
        )):
            raise BridgeError("invalid_boss_summon")

    def query_answer(self, start, evidence, mode, **extra):
        spec = self.knowledge.query_targets[start["goal"]]
        reference = evidence.get("reference")
        return self.reply(start, "answer", fact=spec["text"], mode=mode, **extra,
                          references=[reference] if reference else [])

    def route_reference(self, goal, current):
        spec = self.knowledge.query_targets["query_" + goal]
        source = current.get("guide_source", "")
        if not source.startswith(spec["source"].split("/")[0] + "/"):
            source = spec["source"]
        document = self.knowledge.documents.get(source)
        return {"source_id": source, "jump": document["jump"]} if document else None

    def scoped_route_answer(self, start, evidence, mode, **extra):
        current = evidence["progress"]
        reference = self.route_reference(start["goal"], current)
        return self.reply(start, "answer", fact=current["title"], mode=mode, references=[reference] if reference else [], **extra)
