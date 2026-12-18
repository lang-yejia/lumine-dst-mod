"""One bounded StateGraph invocation per turn. Only verified object references survive."""
import asyncio
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from time import monotonic, time
from types import SimpleNamespace
from typing import TypedDict
from uuid import uuid4

import httpx
from jsonschema import Draft202012Validator
from langgraph.graph import END, START, StateGraph

from chatgpt_login import LocalAccount, SignInError
from chatgpt_model import ChatGPTPlanModel
from evidence import PARAMS, STOCK, SEARCH, Rejected, assessment, compact_args, fingerprint, gaps, render
from memory import Denied, fit, size, INPUT_LIMIT, HISTORY_LIMIT

SKILL = Path(__file__).with_name("SKILL.md").read_text(encoding="utf-8")


def obj(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


TEXT = {"type": "string"}
SCHEMA = obj(plan=obj(
    action={"type": "string", "description": "明确的新对象优先。普通指代只用本会话，缺少先行对象则 clarify。",
            "enum": ["call", "answer", "chat", "clarify", "insufficient",
                                         "recall_goal", "recall_context", "reset_topic"]},
    calls={"type": "array", "items": obj(name={"type": "string", "enum": list(PARAMS)}, argument=TEXT)},
    answer=TEXT, refs={"type": "array", "items": TEXT}))
VALID = Draft202012Validator(SCHEMA)


def recall_choices(payload):
    """The model and the execution gate must agree on the available reads."""
    if payload.get("observations") or payload["saved_goal_state"] == "loaded" or payload.get("context_loaded"):
        return []
    choices = ["recall_context"] if payload.get("available_context") else []
    if payload["saved_goal_state"] == "unread":
        choices.append("recall_goal")
    return choices


def action_schema(payload):
    recall = recall_choices(payload)
    plan = SCHEMA["properties"]["plan"]["properties"]
    action = plan["action"]
    choices = [a for a in action["enum"] if not a.startswith("recall_")] + recall
    description = action["description"]
    if not any(row.get("ref") for row in payload.get("observations", ())):
        choices.remove("answer")
        description += "没有本轮 E 证据时，继续取证或用 insufficient/clarify 说明缺项。"
    if "recall_goal" in recall:
        description += "仅当玩家明确指向保存的目标时才必须先 recall_goal，即使未点名。"
    elif payload["saved_goal_state"] == "unavailable":
        description += "仅当玩家询问已保存目标时，选 insufficient 或 clarify，说明当前没有可用的已保存目标，refs 为空。"
    return obj(plan=obj(**{**plan, "action": {"type": "string", "enum": choices, "description": description}}))


@dataclass(frozen=True)
class Limits:
    max_rounds: int = 7
    max_tools: int = 8
    timeout_s: float = 75
    model_timeout_s: float = 18
    tool_timeout_ms: int = 5000


class Luna:
    provider = "chatgpt"
    model = "gpt-6-luna"

    def __init__(self, adapter=None):
        self.http = httpx.Client(timeout=8, follow_redirects=False) if not adapter else None
        self.adapter = adapter
        if adapter:
            self.model = adapter.model

    def invoke(self, payload, timeout):
        return self.invoke_result(payload, timeout).content

    def invoke_result(self, payload, timeout, cancelled=None):
        started = monotonic()
        if not self.adapter:
            self.adapter = ChatGPTPlanModel(LocalAccount(), self.http, self.model)
        messages = [SimpleNamespace(content=SKILL),
                    SimpleNamespace(content=json.dumps(payload, ensure_ascii=False, separators=(",", ":")))]
        kwargs = {"cancelled": cancelled} if cancelled and isinstance(self.adapter, ChatGPTPlanModel) else {}
        return self.adapter.invoke_plan_bounded(messages, action_schema(payload),
                                                max(.01, timeout - (monotonic() - started)), **kwargs)


def parse_action(raw, payload=None):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError
        return data

    try:
        parsed = json.loads(raw, object_pairs_hook=unique)
        validator = Draft202012Validator(action_schema(payload)) if payload is not None else VALID
        if not validator.is_valid(parsed):
            raise ValueError
        plan = parsed["plan"]
        call = plan["action"] == "call"
        if (call != bool(plan["calls"]) or ((call or plan["action"].startswith("recall_"))
                and (plan["answer"] or plan["refs"])) or len(plan["answer"]) > 600):
            raise ValueError
        if payload is not None:
            json.dumps(plan, ensure_ascii=False).encode("utf-8")
            if (len(plan["calls"]) > 8 or len(plan["refs"]) > 8
                    or any(len(c["argument"]) > 200 for c in plan["calls"])):
                raise ValueError
        return plan
    except (TypeError, ValueError, RecursionError):
        raise Rejected("invalid_plan") from None


class State(TypedDict, total=False):
    plan: dict
    observations: list
    result: dict


def elapsed(start):
    return round((monotonic() - start) * 1000)


class Turn:
    def __init__(self, gateway, model, limits, trace, session, question, working, store=None, use_goal=False):
        self.gate, self.model, self.limits = gateway, model, limits
        self.trace, self.session, self.question = trace, session, question
        self.working, self.store, self.use_goal = working, store, use_goal
        self.history = [] if use_goal or working.private else working.context()
        self.readable = {source for past in self.history for source in past.get("entries", {})}
        self.goal, self.recalled = None, set()
        self.allowed_recall = []
        self.goal_state = "unread" if store and store.view()["goal"] else "unavailable"
        self.peak_input = 0
        self.evidence, self.seen, self.errors = {}, set(), []
        self.rounds = self.calls = self.corrections = 0
        self.repeat_repair = self.recall_repair = False
        self.start = monotonic()
        self.run_id = uuid4().hex
        self.model_usage = {}
        self.meta = dict(run_id=self.run_id, model=model.model, provider=model.provider, snapshot=gateway.snapshot)

    def log(self, event, **info):
        row = dict(self.meta, event=event, ts_ms=int(time()*1000), elapsed_ms=elapsed(self.start),
                   session=fingerprint(self.session)[:16], round=self.rounds, tools_used=self.calls, **info)
        if hasattr(self.trace, "record"):
            self.trace.record(row)
        else:
            self.trace.write(json.dumps(row, ensure_ascii=False) + "\n")
            self.trace.flush()

    def final(self, status, text, refs, error=None):
        rows = [self.evidence[r] for r in refs]
        if status != "chat":
            text = render(rows, text)
        return {"result": dict(status=status, answer=text, sources=[row["source_id"] for row in rows],
                               assessment=assessment(rows), error=error,
                               answer_origin="local_fallback" if status == "fallback" else self.model.provider)}

    def fallback(self, error):
        self.log("fallback", error=error)
        refs = list(self.evidence)
        message = "本轮未完成，无法确认更多条件。请稍后重试。"
        if error in ("model_unavailable", "model_timeout"):
            message = "模型暂时不可用，请检查派蒙授权和网络后重试。"
        result = self.final("fallback", message, refs, error)
        if result["result"]["assessment"]:
            return result
        for doc in self.evidence.values():
            if "text" in doc:
                result["result"]["answer"] += "\n" + doc["title"] + "：" + doc["text"]
        return result

    async def recall(self, state):
        # SQLite belongs to the event loop thread. LangGraph dispatches sync nodes to workers.
        action = state.get("plan", {}).get("action", "recall_goal")
        # --use-goal enters this node directly. Model requests must match the last advertised schema.
        if state.get("plan") and action not in self.allowed_recall:
            if not self.recall_repair and self.rounds < self.limits.max_rounds:
                self.recall_repair = True
                self.log("skipped", error="invalid_recall")
                return {"observations": state["observations"]}
            return self.fallback("invalid_recall")
        self.recalled.add(action)
        if action == "recall_goal":
            view = self.store.view() if self.store else {}
            self.goal = view.get("goal")
            self.log("recall", key="goal", hit=bool(self.goal), stale=view.get("stale", False),
                     source_id=self.goal["source_id"] if self.goal else None)
            if not self.goal:
                reason = "已保存的条目版本已失效" if view.get("stale") else "当前没有可用的已保存目标"
                return {"result": dict(status="clarify", answer=reason + "，想查哪个目标？",
                                       sources=[], assessment=None, error="goal_unavailable", answer_origin="local")}
            self.history = []
            self.readable = {self.goal["source_id"]}
        else:
            self.history = self.working.context(include_pending=True)
            self.readable.update(key for past in self.history for key in past.get("entries", {}))
            self.log("recall", key="working", hit=bool(self.history), pending=bool(self.working.pending))
        return {"observations": state["observations"]}

    async def decide(self, state):
        if self.rounds >= self.limits.max_rounds:
            return self.fallback("round_budget")
        self.rounds += 1
        payload = dict(question=self.question, saved_goal_state="loaded" if self.goal else self.goal_state,
                       history=list(self.history), snapshot=self.gate.snapshot,
                       tools=self.gate.contract, observations=state["observations"], gaps=gaps(self.evidence.values()),
                       calls_left=self.limits.max_tools-self.calls, rounds_after_this=self.limits.max_rounds-self.rounds)
        if self.goal:
            payload["saved_goal"] = dict(source_id=self.goal["source_id"], title=self.goal["title"])
        elif "recall_context" in self.recalled:
            payload["context_loaded"] = True
        elif not self.calls:
            if self.working.pending:
                payload["available_context"] = "pending"
            elif self.working.private and self.working.focus:
                payload["available_context"] = "topic"
        if self.recall_repair:
            payload["recall_error"] = "此前召回不在可选动作内。按当前问题和可用上下文继续。"
        try:
            payload = fit(payload)
        except Denied as exc:
            return self.fallback(str(exc))
        chars = size(payload)
        self.allowed_recall = recall_choices(payload)
        self.peak_input = max(chars, self.peak_input)
        self.log("context", input_chars=chars, limit=INPUT_LIMIT, history_chars=size(payload["history"]),
                 history_limit=HISTORY_LIMIT, compressed=self.working.compressed, history_hit=bool(payload["history"]),
                 goal_hit=bool(self.goal), saved_goal_state=payload["saved_goal_state"],
                 recall_actions=self.allowed_recall, evidence_count=len(self.evidence))
        started = monotonic()
        try:
            if self.gate.snapshot == "game":
                plan = await self.model.complete(self, payload)
            else:
                async with asyncio.timeout(self.limits.model_timeout_s):
                    raw = await asyncio.to_thread(self.model.invoke, payload, self.limits.model_timeout_s)
                plan = parse_action(raw)
        except Rejected as exc:
            self.log("rejected", error=str(exc))
            return self.fallback(str(exc))
        except (TimeoutError, httpx.TimeoutException):
            return self.fallback("model_timeout")
        except (SignInError, httpx.HTTPError, OSError):
            return self.fallback("model_unavailable")
        except Exception:
            return self.fallback("model_error")
        self.log("decision", action=plan["action"], proposed=[c["name"] for c in plan["calls"]],
                 duration_ms=elapsed(started))
        return {"plan": plan}

    async def observe(self, state):
        observations = list(state["observations"])
        batch = []
        try:
            for call in state["plan"]["calls"]:
                name, arg = call["name"], call["argument"].strip()
                args = self.gate.bind(name, arg, self.readable, self.limits.tool_timeout_ms)
                key = name, arg.casefold()
                if key in self.seen:
                    self.log("skipped", error="duplicate_tool", tool=name, arguments=compact_args(name, args))
                    continue
                self.seen.add(key)
                batch.append((name, args))
            if not batch:
                if not self.repeat_repair and self.rounds < self.limits.max_rounds:
                    self.repeat_repair = True
                    return {"observations": [*observations, dict(validation_error="duplicate_tool",
                            instruction="这些调用已执行。请立即引用已有证据回答，资料不足就明确缺项。")]}
                raise Rejected("duplicate_tool")
            if self.calls + len(batch) > self.limits.max_tools:
                raise Rejected("tool_budget")
        except Rejected as exc:
            self.log("rejected", error=str(exc), tool=name)
            return self.fallback(str(exc))
        for name, args in batch:
            self.calls += 1
            started = monotonic()
            self.log("tool_start", tool=name, arguments=compact_args(name, args))
            try:
                row = await self.gate.invoke(name, args, self.limits.tool_timeout_ms/1000)
            except asyncio.CancelledError:
                self.log("tool_end", tool=name, duration_ms=elapsed(started), error="cancelled")
                raise
            except Rejected as exc:
                error = str(exc)
                self.errors.append(error)
                self.log("tool_end", tool=name, duration_ms=elapsed(started), error=error)
                observations.append(dict(tool=name, argument=args[PARAMS[name]], error=error))
                if error not in ("no_results", "not_found", "timeout"):
                    return self.fallback(error)
                continue
            if name == SEARCH:
                self.readable.update(h["source_id"] for h in row["candidates"])
                observations.append(dict(tool=name, query=args["query"], **row))
                summary = dict(mode=row["mode"], sources=[h["source_id"] for h in row["candidates"]])
            else:
                ref = "E" + str(len(self.evidence)+1)
                self.evidence[ref] = row
                observations.append(dict(tool=name, ref=ref, **row))
                summary = dict(ref=ref, source_id=row["source_id"])
                if name == STOCK:
                    summary.update(carried=row["carried"], camp=row["camp"])
                    if row.get("live"):
                        summary["applied"] = row["applied"]
                else:
                    summary.update(requirements=row["requirements"])
            self.log("tool_end", tool=name, duration_ms=elapsed(started), result=summary)
        return {"observations": observations}

    def verify(self, state):
        p = state["plan"]
        action, refs = p["action"], p["refs"]
        if action == "reset_topic":
            self.working.reset()
            self.log("reset_topic")
            return {"result": dict(status="chat", answer="已放下本会话的话题。", sources=[],
                                   assessment=None, error=None, answer_origin="local")}
        try:
            if len(refs) != len(set(refs)) or any(r not in self.evidence for r in refs):
                raise Rejected("invalid_reference")
            if (action == "answer" and not refs) or (action == "chat" and (refs or self.calls)):
                raise Rejected("missing_evidence")
            if not p["answer"].strip() and not (action == "answer" and
                    all("item_id" in self.evidence[r] for r in refs)):
                raise Rejected("empty_answer")
            if any(token in p["answer"] for token in ("synthetic/", "boss/", "lunar/", "shadow/", "chapter/")):
                raise Rejected("inline_reference")
            return self.final(action, p["answer"].strip(), refs, self.errors[-1] if self.errors else None)
        except Rejected as exc:
            self.log("rejected", error=str(exc))
            if action == "answer" and str(exc) == "unverified_quantity":
                rows = [self.evidence[r] for r in refs]
                check = assessment(rows)
                if check:
                    # Discard the entire untrusted prose. Retain only sources used in the calculation.
                    used = [ref for ref in refs if self.evidence[ref]["source_id"] == check["source_id"]
                            or self.evidence[ref].get("item_id") in check["materials"]]
                    result = self.final("answer", "", used, str(exc))
                    result["result"]["answer_origin"] = "verified_evidence"
                    self.log("degraded", error=str(exc), outcome=check["outcome"])
                    return result
            if self.corrections or self.rounds >= self.limits.max_rounds:
                return self.fallback(str(exc))
            self.corrections += 1
            return {"observations": [*state["observations"], {"validation_error": str(exc),
                    "instruction": "修正答复，引用已读 E 编号，数量由宿主展示，不要重复调用。"}]}

    async def run(self):
        self.log("start", limits=asdict(self.limits), history_turns=len(self.working.recent),
                 tools=list(self.gate.contract), content_rev=self.gate.kb.revision)
        graph = StateGraph(State)
        graph.add_node("decide", self.decide)
        graph.add_node("observe", self.observe)
        graph.add_node("verify", self.verify)
        graph.add_node("recall", self.recall)
        graph.add_edge(START, "recall" if self.use_goal else "decide")
        graph.add_conditional_edges("decide", lambda s: END if s.get("result") else
                                    ("recall" if s["plan"]["action"].startswith("recall_") else
                                     "observe" if s["plan"]["action"] == "call" else "verify"))
        for node in ("observe", "verify", "recall"):
            graph.add_conditional_edges(node, lambda s: END if s.get("result") else "decide")
        try:
            async with asyncio.timeout(self.limits.timeout_s):
                state = await graph.compile().ainvoke({"observations": []}, {"recursion_limit": 2*self.limits.max_rounds+4})
        except TimeoutError:
            state = self.fallback("total_timeout")
        except Exception:
            state = self.fallback("runtime_error")
        result = state["result"]
        if result["status"] != "fallback" and result["answer_origin"] != "local":
            self.working.remember(result, self.evidence.values(), self.question, state["plan"]["answer"],
                                  bool(self.goal) or self.working.private and "recall_context" in self.recalled)
        style = self.store.view()["style"] if self.store and result["sources"] else None
        if style == "detailed" and self.gate.snapshot != "game":
            for row in self.evidence.values():
                if row["source_id"] not in result["sources"]:
                    continue
                if "text" in row:
                    result["answer"] += "\n手册原文 · " + row["path"] + "\n" + row["text"]
                elif row.get("synthetic"):
                    result["answer"] += "\n合成库存依据 · " + row["source_id"] + "（营地与随身分开计数）"
        result["style"] = style
        usage = dict(rounds=self.rounds, tools=self.calls, elapsed_ms=elapsed(self.start),
                     peak_input_chars=self.peak_input, **self.model_usage)
        self.log("working", recent=len(self.working.recent), compressed=self.working.compressed,
                 pending=bool(self.working.pending), style_hit=bool(style))
        self.log("finish", status=result["status"], error=result["error"], sources=result["sources"],
                 answer_origin=result["answer_origin"], answer_sha256=fingerprint(result["answer"]), usage=usage)
        return dict(self.meta, session=self.session, usage=usage, **result)
