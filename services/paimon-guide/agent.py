"""Version 3 analysis using a deterministic, evidence-driven provider."""

from dataclasses import dataclass, field
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from time import monotonic

from bridge import (Bridge, BridgeError, EXTRAS, LIFETIME, MAX_JOBS, ROUTES, count, describe_material,
                    describe_recipe, material_need, string, validate_routes)
from answer_generation import build_input, validate_paragraphs
from intent_plan import valid_followup, validate_plan
from knowledge import normalize


TOPICS = {"progress", "materials", "recipe", "compare", "guide", "query"}
READ_LIMIT = 2
ROUTE_NAMES = dict(zip(ROUTES, ("月亮线", "暗影线")))


def route_advice(routes, focused):
    if all(row["state"] == "complete" for row in routes):
        return "两条主线均已结算。", "answer", None
    priorities = []
    for row in routes:
        name = ROUTE_NAMES[row["goal"]]
        state = row["state"]
        if state == "complete":
            continue
        if state == "remote":
            location = "地表" if row["goal"] == ROUTES[0] else "洞穴"
            text = f"{name}需到{location}核实。"
            if row.get("preparation"):
                priorities.append((2, row, f"先{row['title']}。" + text,
                                   f"可{row['title']}，进度仍需到{location}核实。", "answer"))
            else:
                priorities.append((0, row, text, text, "insufficient_evidence"))
            continue
        parts = row.get("materials", [])
        missing = [part for part in parts if part["carried"] < part["required"]]
        if parts and not missing:
            stage = f"{name}：{row['title']}（随身材料齐）。"
            priorities.append((3, row, "先推进" + stage, stage, "answer"))
        elif missing:
            part = missing[0]
            deficit = part["required"] - part["carried"]
            if part["equipped"] > 0:
                action = f"先卸下{part['name']} ×{min(deficit, part['equipped'])}"
                rank = 2
            else:
                action = "先从这里补齐"
                rank = 1
            shortage = f"{name}随身缺{part['name']} ×{deficit}"
            priorities.append((rank, row, f"{shortage}，{action}。", shortage + "。",
                               "answer" if rank == 2 else "insufficient_evidence"))
        elif row.get("action"):
            stage = f"{name}当前是「{row['title']}」。"
            priorities.append((1, row, f"先推进{name}。{row['action']}", stage, "answer"))
        else:
            stage = f"「{row['title']}」，这一步没有已核实的材料清单。"
            priorities.append((1, row, name + "可先查看" + stage, name + "当前是" + stage, "insufficient_evidence"))
    _, best, advice, _, outcome = max(priorities, key=lambda entry: (entry[0], entry[1]["goal"] == focused))
    other = next(row for row in routes if row is not best)
    alternative = next((entry[3] for entry in priorities if entry[1] is other), None)
    if other["state"] == "complete":
        alternative = ROUTE_NAMES[other["goal"]] + "已结算。"
    # Keep the preferred action first so it remains visible in the game panel.
    return advice + (alternative or ""), outcome, best


@dataclass
class Analysis:
    start: dict
    expires: float
    topic: str = "progress"
    pending: dict | None = None
    observations: dict = field(default_factory=dict)
    issued: set = field(default_factory=set)
    terminal: dict | None = None
    future: Future | None = None
    mode: str = "mock_analysis"
    plan: dict | None = None
    draft: dict | None = None
    answer_until: float | None = None
    answer_cards: list | None = None


@dataclass(frozen=True)
class Decision:
    tool: str | None
    mode: str = "rule_analysis"
    fallback: str | None = None
    focus: str | None = None


class ScriptedProvider:
    """Select the next read from typed observations. No network or model is required."""

    @staticmethod
    def topic(start):
        text = normalize(start["question"])
        if start["compare"]:
            return "compare"
        if any(term in text for term in ("材料", "库存", "背包", "营地", "还缺", "身上", "缺啥", "手里", "随身",
                                         "取什么", "取点什么", "取哪些", "拿点什么")):
            return "materials"
        if start["previous_topic"] == "materials" and any(
            term in text for term in ("差几", "差多少", "还要几", "然后呢", "接下来呢")
        ):
            return "materials"
        if start["goal"] == "upgrade":
            return "recipe"
        if any(term in text for term in ("怎么打", "怎么获得", "什么是", "在哪找", "为什么")):
            return "guide"
        return "materials" if start["previous_topic"] == "materials" and text in ("继续", "然后呢", "那接下来呢") else "progress"

    @staticmethod
    def next_tool(topic, observed, goal):
        if topic == "query":
            return None if observed else "get_query_evidence"
        if not observed:
            if topic == "compare":
                return "get_route_summary"
            if topic == "recipe":
                return "get_recipe_path"
            return "get_progress"
        if len(observed) >= READ_LIMIT:
            return None
        current = observed[0]
        if topic == "compare":
            return None
        if topic == "recipe":
            return None
        if current["confirmed"] or current["step"] in {"complete", "owned"}:
            return None
        if topic == "materials":
            return "get_inventory"
        if current["step"] == "retrieve_camp":
            return "get_inventory"
        if topic == "progress" and current["step"] == "journey":
            return "get_preconditions"
        return None

    @staticmethod
    def required_tool(topic, observed, goal):
        if not observed:
            return ScriptedProvider.next_tool(topic, observed, goal)
        if len(observed) == 1 and (topic == "materials" or observed[0].get("step") == "retrieve_camp"):
            return ScriptedProvider.next_tool(topic, observed, goal)
        return None


class Agent(Bridge):
    protocol_version = 3
    optional_start_fields = Bridge.optional_start_fields | {"ai_context", "ai_previous", "ai_followup"}
    fields = {**EXTRAS, "start": EXTRAS["start"] | {"compare", "previous_topic"},
              "tool_result": EXTRAS["tool_result"] | {"observed_rev"}}
    optional_fields = {"tool_result": {"answer_cards"}}

    def __init__(self, knowledge, clock=monotonic, provider=None):
        super().__init__(knowledge, clock)
        self.provider = provider or ScriptedProvider()
        self.metrics = Counter()
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="paimon-plan") if hasattr(self.provider, "plan") else None

    def diagnostics(self):
        with self.lock:
            return dict(self.metrics)

    def validate(self, data):
        super().validate(data)
        if data["kind"] == "start":
            topic = data["previous_topic"]
            if (type(data["compare"]) is not bool or (data["compare"] and data["goal"] not in ROUTES)
                    or not isinstance(topic, str) or (topic and topic not in TOPICS)):
                raise BridgeError("invalid_analysis_scope")
            if "ai_context" in data:
                context = data["ai_context"]
                followup = data.get("ai_followup")
                if (not string(context, 48, True) or context not in self.knowledge.goals
                        or data["goal"] != self.knowledge.bundle_goal or data["compare"] or topic
                        or "route_intent" in data or ("ai_previous" in data and not validate_plan(
                            {"reads": data["ai_previous"]}, self.knowledge))
                        or ("ai_followup" in data and not valid_followup(followup, self.knowledge))):
                    raise BridgeError("invalid_ai_scope")
            elif "ai_previous" in data or "ai_followup" in data:
                raise BridgeError("invalid_ai_scope")
        if data["kind"] == "tool_result" and (
            not count(data["observed_rev"], 10_000_000) or data["observed_rev"] < data["fact_rev"]
        ):
            raise BridgeError("invalid_fact_revision")

    def exchange(self, data):
        self.validate(data)
        scope = data["scope"]
        epoch = (scope["load"], scope["shard"], scope["window"])
        key = (*epoch, data["request_id"])
        with self.lock:
            now = self.clock()
            for expired in self.jobs.values():
                if expired.expires <= now and not expired.terminal:
                    if expired.future:
                        expired.future.cancel()
                    self.metrics["expired"] += 1
            self.jobs = {identity: job for identity, job in self.jobs.items() if job.expires > now}
            job = self.jobs.get(key)
            kind = data["kind"]
            if job and job.start["fact_rev"] != data["fact_rev"]:
                raise BridgeError("stale_facts")
            if kind == "cancel":
                if job and not job.terminal:
                    self.metrics["cancelled"] += 1
                terminal = self.reply(data, "error", code="cancelled")
                if job:
                    job.terminal = terminal
                    if job.future:
                        job.future.cancel()
                elif len(self.jobs) < MAX_JOBS:
                    self.jobs[key] = Analysis(data, now + LIFETIME, terminal=terminal)
                return terminal
            if kind == "start":
                if job:
                    if job.terminal and job.terminal.get("code") == "cancelled":
                        return job.terminal
                    if job.start != data:
                        raise BridgeError("duplicate_conflict")
                    return self.reply(data, "pending")
                if len(self.jobs) >= MAX_JOBS or any(
                    identity[:3] == epoch and not current.terminal for identity, current in self.jobs.items()
                ):
                    raise BridgeError("busy")
                topic = data.get("route_intent") or (
                    "query" if data["goal"] in self.knowledge.query_targets or data["goal"] == self.knowledge.bundle_goal
                    else self.provider.topic(data))
                if topic not in TOPICS:
                    raise BridgeError("invalid_topic")
                job = self.jobs[key] = Analysis(data, now + LIFETIME, topic)
                self.metrics["started"] += 1
                self.advance(job)
                return self.reply(data, "pending")
            if not job:
                raise BridgeError("unknown_or_expired")
            if job.answer_until is not None and not job.terminal and now >= job.answer_until:
                if job.future:
                    job.future.cancel()
                self.finish_generation(job, None, "generation_timeout")
            if kind == "tool_result" and not (job.terminal and job.terminal.get("code") == "cancelled"):
                self.observe(job, data)
                if job.draft and not job.terminal:
                    return job.draft
            return job.terminal or job.pending or self.reply(data, "pending")

    def observe(self, job, data):
        call = data["call_id"]
        if call in job.observations:
            if (job.observations[call] != (data["observed_rev"], data["result"])
                    or job.answer_cards != data.get("answer_cards")):
                raise BridgeError("duplicate_conflict")
            return
        pending = job.pending
        if not pending or pending["call_id"] != call:
            raise BridgeError("unexpected_tool_result")
        spec = self.knowledge.tools[pending["tool"]]
        goal = job.start["goal"]
        if spec["output"] == "routes":
            validate_routes(data["result"])
        else:
            self.validate_tool_result(pending["tool"], data["result"], goal)
        job.answer_cards = data.get("answer_cards")
        if job.answer_cards is not None and ("ai_context" not in job.start or pending["tool"] != "get_question_evidence"):
            raise BridgeError("invalid_answer_scope")
        job.observations[call] = (data["observed_rev"], data["result"])
        self.metrics["tool_reads"] += 1
        job.pending = None
        self.advance(job)

    def advance(self, job):
        goal = job.start["goal"]
        observed = [result for _, result in job.observations.values()]
        if "ai_context" in job.start:
            if observed:
                if getattr(self.provider, "compose_enabled", False):
                    self.start_generation(job, observed[0])
                else:
                    self.apply_choice(job, None, observed)
            elif self.executor and hasattr(self.provider, "plan_question"):
                job.future = self.executor.submit(self.plan_question, job)
            else:
                job.terminal = self.reply(job.start, "error", code="model_required")
            return
        if goal == self.knowledge.bundle_goal:
            if self.executor:
                job.mode = "rule_analysis"
            self.apply_choice(job, None if observed else "get_question_evidence", observed)
            return
        if "route_intent" in job.start:
            if self.executor:
                job.mode = "rule_analysis"
            second = "get_inventory" if job.topic == "materials" else "get_preconditions"
            self.apply_choice(job, ("get_progress", second, None)[len(observed)], observed)
            return
        if self.executor:
            job.future = self.executor.submit(self.plan_async, job, observed, set(job.issued))
            return
        tool = self.provider.next_tool(job.topic, observed, goal)
        self.apply_choice(job, tool, observed)

    def plan_question(self, job):
        with self.lock:
            remaining = job.expires - self.clock()
            if job.terminal or remaining <= 0:
                return
            self.metrics["model_attempts"] += 1
        try:
            plan, error = self.provider.plan_question(job.start, budget=remaining)
        except Exception:
            plan, error = None, "model_unavailable"
        with self.lock:
            if job.terminal or job.expires <= self.clock():
                return
            job.future = None
            if error or not validate_plan(plan, self.knowledge):
                job.terminal = self.reply(job.start, "error", code=error or "invalid_model_output")
                return
            job.mode = "model_analysis"
            if "clarify" in plan:
                pending = {key: value for key, value in plan.items() if key != "clarify"}
                job.terminal = self.reply(job.start, "clarify", text=plan["clarify"], **pending)
                self.metrics["completed"] += 1
            else:
                job.plan = plan
                self.apply_choice(job, "get_question_evidence", [], plan=plan)

    def start_generation(self, job, evidence):
        config = self.knowledge.answer_generation
        packet = build_input(job.start, job.plan, evidence, job.answer_cards, config)
        if not packet:
            self.finish_generation(job, None, "insufficient_evidence")
            return
        now = self.clock()
        job.expires = now + config["lifetime"]
        job.answer_until = job.expires - 1.5
        job.draft = self.reply(job.start, "draft", used_calls=list(job.observations))
        job.future = self.executor.submit(self.generate_async, job, packet)

    def generate_async(self, job, packet):
        with self.lock:
            if job.terminal or self.clock() >= job.answer_until:
                return
            self.metrics["generation_attempts"] += 1
        try:
            paragraphs, error = self.provider.generate_answer(packet)
            if not error:
                paragraphs, error = validate_paragraphs({"paragraphs": paragraphs}, packet["evidence"],
                                                        self.knowledge.answer_generation)
        except Exception:
            paragraphs, error = None, "model_unavailable"
        with self.lock:
            if job.terminal or self.clock() >= job.answer_until:
                return
            self.finish_generation(job, paragraphs, error)

    def finish_generation(self, job, paragraphs, error):
        job.future = None
        job.terminal = self.conclude(job, [result for _, result in job.observations.values()])
        if error:
            job.terminal["answer_fallback"] = error
            self.metrics["generation_" + error] += 1
        else:
            job.terminal["paragraphs"] = paragraphs
            self.metrics["generated"] += 1
        self.metrics["completed"] += 1

    def plan_async(self, job, observed, issued):
        with self.lock:
            if job.terminal or job.expires <= self.clock():
                return
        try:
            decision = self.provider.plan(job.start, job.topic, observed, issued)
        except Exception:
            decision = Decision(ScriptedProvider.next_tool(job.topic, observed, job.start["goal"]),
                                "rule_fallback", "planner_error")
        with self.lock:
            if job.terminal or job.expires <= self.clock():
                return
            job.future = None
            if decision.mode == "model_analysis" or decision.fallback in {"model_unavailable", "invalid_model_output"}:
                self.metrics["model_attempts"] += 1
            required = ScriptedProvider.required_tool(job.topic, observed, job.start["goal"])
            alternate = required == "get_inventory" and decision.tool == "get_preconditions"
            if required and decision.tool != required and not alternate:
                decision = Decision(required, "rule_fallback", "missing_required_read")
            if decision.fallback:
                self.metrics["fallback_" + decision.fallback] += 1
            if job.mode != "rule_fallback":
                if decision.mode != "rule_analysis" or job.mode == "mock_analysis":
                    job.mode = decision.mode
            self.apply_choice(job, decision.tool, observed, decision.focus)

    def apply_choice(self, job, tool, observed, focus=None, plan=None):
        goal = job.start["goal"]
        if tool is None:
            job.terminal = self.conclude(job, observed, focus)
            self.metrics["completed"] += 1
            return
        spec = self.knowledge.tools.get(tool) if isinstance(tool, str) else None
        if (len(observed) >= READ_LIMIT or not spec or tool in job.issued or spec["scope"] == "knowledge"
                or (spec["scope"] == "upgrade" and goal != "upgrade")
                or ((spec["scope"] == "query") != (goal in self.knowledge.query_targets))
                or ((spec["scope"] == "bundle") != (goal == self.knowledge.bundle_goal))
                or (spec["scope"] == "routes" and not job.start["compare"])):
            job.terminal = self.reply(job.start, "error", code="tool_scope_or_budget")
            self.metrics["blocked"] += 1
            return
        job.issued.add(tool)
        args = {"goal": goal}
        if plan is not None:
            args["plan"] = plan
        job.pending = self.reply(job.start, "tool_request", call_id=f"read-{len(observed) + 1}", tool=tool,
                                 tool_version=spec["version"], args=args)

    def conclude(self, job, observed, focus=None):
        start = job.start
        if start["goal"] == self.knowledge.bundle_goal:
            return self.reply(start, "answer", fact="", mode=job.mode, references=[], outcome="answer",
                              topic="query", used_calls=list(job.observations))
        if "route_intent" in start:
            evidence = {"progress": observed[0]} if job.topic == "materials" else observed[-1]
            outcome = "insufficient_evidence" if evidence["progress"].get("route_state") == "remote" else "answer"
            return self.scoped_route_answer(start, evidence, job.mode, outcome=outcome, topic=job.topic,
                                            used_calls=list(job.observations))
        if job.topic == "query":
            presentation = {}
            if (job.mode == "model_analysis" and "boss_world" in observed[0]
                    and focus in ("mechanism", "world", "next_step")):
                presentation["focus"] = focus
            return self.query_answer(start, observed[0], job.mode, outcome="answer", topic=job.topic,
                                     used_calls=list(job.observations), **presentation)
        first = observed[0] if observed else {}
        next_result = observed[1] if len(observed) > 1 else {}
        current = next_result.get("progress") or (first if "confirmed" in first else {})
        rows = next_result.get("materials", first.get("materials", []))
        stage = current.get("title")
        answer_kind = "answer"
        candidate = None
        note = ""
        best = None
        if "routes" in first:
            routes = first["routes"]
            step, answer_kind, best = route_advice(routes, start["goal"])
            home = next(route for route in routes if route["goal"] == start["goal"])
            if home["state"] == "complete" and best and best["state"] not in {"complete", "remote"}:
                candidate = best["goal"]
        if current.get("previous_day"):
            note += "有历史进度记录，当前分片需重新核实。"
        if current.get("route_state") == "remote":
            answer_kind = "insufficient_evidence"
            if not current.get("previous_day"):
                note += "当前分片的路线进度待核实。"
        recipe = None
        if start["goal"] == "upgrade":
            recipe = describe_recipe(next_result if "recipe_action" in next_result else first)
        missing = next((row for row in rows if material_need(row)["missing"]), None)
        if current.get("confirmed") or current.get("step") in ("complete", "owned"):
            step = "已持有成品。" if current.get("step") == "owned" else "当前目标已完成。"
        elif recipe:
            step, unknown = recipe
            if unknown:
                answer_kind = "insufficient_evidence"
        elif missing:
            step, unknown = describe_material(missing)
            if unknown:
                answer_kind = "insufficient_evidence"
        elif (job.topic == "materials" or current.get("step") == "retrieve_camp") and not rows:
            step = "当前步骤缺少可核实的材料清单。你要查哪件物品或哪个制作目标？"
            answer_kind = "insufficient_evidence"
        elif job.topic == "materials":
            step = "随身材料已达到这一步的清单要求。"
            if stage:
                step += f"下一步 · {stage}。"
        elif stage:
            step = f"下一步 · {stage}。"
            if current.get("detail"):
                step += current["detail"]
        elif "routes" not in first:
            step = "先查看对应手册，确认要推进的步骤。"
            answer_kind = "clarify"

        preferred = self.knowledge.documents.get((best or current).get("guide_source"))
        if "routes" in first:
            sources = [preferred] if preferred else []
        else:
            sources = self.knowledge.search(start["question"], start["goal"], limit=2)
            if preferred and (job.topic != "guide" or not sources):
                sources = [preferred] + [row for row in sources if row["id"] != preferred["id"]]
        fields = {"mode": job.mode, "outcome": answer_kind,
                  "fact": note + step, "topic": job.topic,
                  "used_calls": list(job.observations),
                  "references": [{"source_id": row["id"], "jump": row["jump"]} for row in sources[:2]]}
        if candidate:
            fields["track_goal"] = candidate
        return self.reply(start, "answer", **fields)
