"""Replay referents and clarification through production Lua RPC and LangGraph."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from agent import Agent
from bridge import Bridge, LIFETIME
from eval_query import Client, LUNAR, SHADOW, text
from graph_runtime import GraphProvider
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


MISSING = "它的召唤前置是什么？"
CHOOSE = "我想问龙蝇或蚁狮的出现位置。"
LATTER = "后面那个，只说它通常在哪儿。"
ORDINAL = "第一个。"
CHANGE_TASK = "第二个，改查打法。"
CHANGE_TARGET = "改问蜂后的打法。"
VARG = "附身座狼照原版手册通常在哪儿？只说地点，不查存档。"
FOLLOW = "它在手册上的出现地点在哪儿？不用查当前状态。"
NEXT = "接下来该做什么？"
OUT_OF_RANGE = "第三个。"
DRAGON = {"tool": "guide", "target": "boss_dragonfly", "view": "where"}
ANTLION = {"tool": "guide", "target": "boss_antlion", "view": "where"}
VARG_GUIDE = {"tool": "guide", "target": "boss_mutatedwarg", "view": "where"}
OPTIONS = [DRAGON, ANTLION]
CHOICES = [{"position": i, "read": option} for i, option in enumerate(OPTIONS, 1)]
PROGRESS = {"tool": "progress", "target": LUNAR}
SELECTIONS = (
    ("answer-clarification", LATTER, ANTLION),
    ("ordinal-keeps-task", ORDINAL, DRAGON),
    ("selected-object-new-task", CHANGE_TASK, {**ANTLION, "view": "fight"}),
    ("new-object-and-task", CHANGE_TARGET, {"tool": "guide", "target": "boss_beequeen", "view": "fight"}),
)


class FixtureModel:
    def invoke(self, messages):
        question = json.loads(messages[1].content)["question"]
        plans = {
            MISSING: {"clarify": "你指的是哪个首领？"},
            CHOOSE: {"clarify": "你想先查龙蝇还是蚁狮？", "options": OPTIONS},
            OUT_OF_RANGE: {"select": 3},
            VARG: {"reads": [VARG_GUIDE]},
            FOLLOW: {"reads": [VARG_GUIDE]},
            NEXT: {"reads": [PROGRESS]},
            **{question: {"reads": [read]} for _, question, read in SELECTIONS},
            LATTER: {"select": 2},
            ORDINAL: {"select": 1},
            CHANGE_TASK: {"select": 2, "view": "fight"},
        }
        return SimpleNamespace(content=json.dumps(plans[question], ensure_ascii=False))


class Trace:
    def __init__(self, provider):
        self.provider = provider
        self.requests = []
        if hasattr(provider, "invoke_plan"):
            self.invoke_plan = self.trace_plan

    def record(self, messages):
        prompt = json.loads(messages[1].content)
        record = {key: value for key, value in prompt.items() if key not in {"routes", "targets"}}
        self.requests.append(record)
        return record

    def invoke(self, messages):
        self.record(messages)
        return self.provider.invoke(messages)

    def trace_plan(self, messages, schema):
        record = self.record(messages)
        result = self.provider.invoke_plan(messages, schema)
        record["raw_model_output"] = result.content
        return result


def run(port, expire, trace, real):
    rows = []

    def create():
        expire()
        client = Client(port, model=True)
        client.fixture.EnableAI()
        return client

    def replay(client, case, question, *, read=None, previous=(), pending=False, options=False, route=LUNAR):
        before, started = len(trace.requests), monotonic()
        first, reply = client.ask(question)
        elapsed = round((monotonic() - started) * 1000)
        start = next((row for row in client.sent if row["kind"] == "start"), {})
        prompt = trace.requests[before] if len(trace.requests) > before else {}
        checks_from_model = trace.requests[before + 1:]
        tools = [row for row in client.received if row["kind"] == "tool_request"]
        error = next((row.get("code") for row in client.received if row["kind"] == "error"), None)
        clarification = next((row for row in client.received if row["kind"] == "clarify"), {})
        plan = tools[0]["args"]["plan"] if tools else {}
        body = text(reply or first)
        parts = [row["result"]["parts"] for row in client.sent if row["kind"] == "tool_result"]
        pending_context = prompt.get("pending_clarification")
        shown = "你想先查哪一个？1. 龙蝇  2. 蚁狮"
        checks = {
            "raw_rpc": start.get("question") == question and not first.get("query_answer"),
            "browser": prompt.get("browser") == {"route": route},
            "previous": prompt.get("previous_reads") == list(previous) and (start.get("ai_previous") or []) == list(previous),
            "referents": prompt.get("referents") == {"state": "confirmed" if previous else "none",
                                                   "targets": [item["target"] for item in previous]},
            "pending": (pending_context == {"original_request": CHOOSE, "question_shown": shown, "choices": CHOICES}
                        and start.get("ai_followup", {}).get("options") == OPTIONS
                        if pending else pending_context is None and "ai_followup" not in start),
            "reply": not error and bool(reply and reply.get("mode") == "model_analysis"),
            "tracking": client.fixture.advisor.goal == LUNAR,
        }
        if read is None:
            checks["no_read"] = not tools and not parts and bool(clarification)
            checks["question"] = (body == shown and clarification.get("options") == OPTIONS if options else
                                  "首领" in body and clarification.get("options") is None)
        else:
            checks["read"] = len(tools) == len(parts) == 1 and plan == {"reads": [read]}
            checks["evidence"] = bool(parts and len(parts[0]) == 1 and (
                parts[0][0].get("progress", {}).get("goal") if read["tool"] == "progress"
                else parts[0][0]["goal"]) == read["target"])
        raw = prompt.pop("raw_model_output", None)
        row = {"case": case, "question": question, "planner_input": prompt, "plan": plan, "clarification": clarification,
               "tools": [tool["tool"] for tool in tools], "evidence": parts, "answer": body, "provider_error": error,
               "raw_model_output": raw, "model_checks": checks_from_model,
               "ms": elapsed, "errors": [name for name, passed in checks.items() if not passed]}
        rows.append(row)
        return not row["errors"]

    replay(create(), "missing-object", MISSING)
    replay(create(), "current-route-next", NEXT, read=PROGRESS)
    c = create()
    if replay(c, "name-confirmed-object", VARG, read=VARG_GUIDE):
        c.fixture.Call("preview", SHADOW)
        replay(c, "confirmed-object-after-preview", FOLLOW, previous=(VARG_GUIDE,), read=VARG_GUIDE, route=SHADOW)
    else:
        rows.append({"case": "confirmed-object-after-preview", "errors": ["blocked_by_previous_turn"]})

    for label, question, read in SELECTIONS:
        c = create()
        if replay(c, "offer-for-" + label, CHOOSE, options=True):
            if replay(c, label, question, read=read, pending=True) and not real and label == "answer-clarification":
                replay(c, "selection-clears-pending", NEXT, read=PROGRESS, previous=(read,))
        else:
            rows.append({"case": label, "errors": ["blocked_by_clarification"]})

    if not real:
        c = create()
        if replay(c, "offer-before-invalid-ordinal", CHOOSE, options=True):
            if replay(c, "invalid-ordinal-stays-unresolved", OUT_OF_RANGE, options=True, pending=True):
                replay(c, "confirmed-after-repeated-clarification", LATTER, read=ANTLION, pending=True)
        for kind in ("shard", "reload", "offline"):
            c = create()
            if not replay(c, "offer-before-" + kind, CHOOSE, options=True):
                continue
            if kind == "shard":
                c.fixture.Cave(False)
            elif kind == "reload":
                c.fixture.Reload(True)
            else:
                c.ask("蜂后如何召唤？", analysis=False)
            replay(c, "no-pending-after-" + kind, MISSING)
            if kind == "shard":
                c.fixture.Cave(True)
                replay(c, "return-to-shard-has-no-stale-choices", MISSING)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chatgpt", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        model = (configure_chatgpt(stack, argparse.Namespace(login=False, logout=False, list_models=False,
                                                            chatgpt_model="gpt-6-luna"))
                 if args.chatgpt else FixtureModel())
        trace = Trace(model)
        offset = 0

        def clock():
            return monotonic() + offset

        def expire():
            nonlocal offset
            offset += LIFETIME + 1

        agent = Agent(knowledge, clock=clock, provider=GraphProvider(knowledge, model=trace, compose=False))
        stack.callback(agent.executor.shutdown, cancel_futures=True)
        port = stack.enter_context(host_for(Bridge(knowledge, clock=clock), agent))
        rows = run(port, expire, trace, args.chatgpt)
    report = {"model": getattr(model, "model", "fixture"), "rows": rows, "metrics": agent.diagnostics()}
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": sum(not row["errors"] for row in rows), "total": len(rows),
                      "errors": {row["case"]: row["errors"] for row in rows if row["errors"]}}, ensure_ascii=False))
    return int(any(row["errors"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
