"""Replay partial answers and ordered options through Lua RPC and LangGraph."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from agent import Agent
from bridge import Bridge, LIFETIME
from eval_ai_context import Trace
from eval_query import Client, LUNAR, text
from graph_runtime import GraphProvider
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


PARTIAL = "先说它通常在哪儿。也帮我看看背包里有几块化石片，别翻营地。"
CONDITIONAL = "如果现在能遇到它才帮我查背包的化石片，遇不到就先别查。"
AMBIGUOUS = "它一般在哪儿出没？"
BAG = "看看我背包还有几块化石片，别查营地。"
DUAL = "龙蝇通常在哪儿？也数一下我身上的化石片，别看营地。"
NAME = "龙蝇。"
CHOOSE = "我想问出没地点。克劳斯和龙蝇先查一个，我还没选，你问我查哪个。"
CHOOSE_NOW = "出门前帮我核实存档，今晚能不能遇到装甲熊獾或附身座狼？这两只我还没选，你先问我选哪只。"
FIRST = "第一个。"
CHANGE_SCOPE = "第二个，但改查我这档现在能不能遇到。"
BAG_READ = {"tool": "materials", "target": "item_fossil_piece", "scope": "carried"}
TASK = {"tool": "guide", "view": "where"}
DRAGON = {**TASK, "target": "boss_dragonfly"}
GUIDES = [{**TASK, "target": "boss_klaus"}, DRAGON]
LIVE = [{"tool": "world", "target": target, "forecast": True}
        for target in ("boss_mutatedbearger", "boss_mutatedwarg")]
DRAGON_LIVE = {"tool": "world", "target": DRAGON["target"]}


def comparable(read):
    if read["tool"] == "world":
        return {"tool": "world", "target": read["target"], "forecast": read.get("forecast", False)}
    return read


def proof(quote=None, source="question"):
    return {"source": source, "quote": quote}


class FixtureModel:
    def invoke_plan(self, messages, schema):
        prompt = json.loads(messages[1].content)
        question = prompt["question"]
        if "candidates" in prompt:
            plan, bindings = {"keep": [1] if question == PARTIAL else []}, None
        elif "relation" in schema["properties"]["plan"].get("properties", {}):
            plan, bindings = {"relation": "world" if question == CHOOSE_NOW else "guide"}, None
        else:
            plan, bindings = self.plan(question)
        return SimpleNamespace(content=json.dumps({"plan": plan, "bindings": bindings}, ensure_ascii=False))

    def plan(self, question):
        if question in (PARTIAL, CONDITIONAL):
            # First proposal mirrors the rejected browser-based guess in the original audit.
            return {"reads": [{**TASK, "target": "boss_wagboss_robot"}, BAG_READ]}, [
                proof(source="browser"), proof("化石片")]
        if question == AMBIGUOUS:
            return {"clarify": "你指哪个首领？", "task": TASK}, None
        if question == BAG:
            return {"reads": [BAG_READ]}, [proof("化石片")]
        if question == DUAL:
            return {"reads": [DRAGON, BAG_READ]}, [proof("龙蝇"), proof("化石片")]
        if question in (CHOOSE, CHOOSE_NOW):
            # Reverse the options and give the handbook choice a bad live scope.
            options = [{**read, "tool": "world"} for read in GUIDES] if question == CHOOSE else LIVE
            return {"clarify": "你想先查哪一个？", "options": options[::-1]}, None
        if question == NAME:
            return {"reads": [DRAGON]}, [proof("龙蝇")]
        if question == FIRST:
            return {"select": 1}, None
        if question == CHANGE_SCOPE:
            return {"reads": [DRAGON_LIVE]}, [proof(source="pending")]
        raise AssertionError(question)


def run(port, advance, trace, real):
    rows = []

    def create():
        advance()
        client = Client(port, model=True)
        client.fixture.EnableAI()
        return client

    def replay(client, case, question, *, reads=(), options=None, partial=False, previous=None, forecast=False):
        before, started = len(trace.requests), monotonic()
        client.fixture.ResetReads()
        first, reply = client.ask(question)
        body = text(reply or first)
        requests = trace.requests[before:]
        start = next(row for row in client.sent if row["kind"] == "start")
        received = [row for row in client.received if row.get("request_id") == start["request_id"]]
        calls = [row for row in received if row["kind"] == "tool_request"]
        plan = calls[0]["args"]["plan"] if calls else {}
        evidence = [part for row in client.sent if row["kind"] == "tool_result" for part in row["result"]["parts"]]
        clarify = next((row for row in received if row["kind"] == "clarify"), {})
        provider_error = next((row.get("code") for row in received if row["kind"] == "error"), None)
        game_reads = client.unpack(client.fixture.Reads())
        followup = start.get("ai_followup")
        actual_reads = plan.get("reads", [])
        checks = {
            "wire": start.get("question") == question and not first.get("query_answer"),
            "answer": bool(reply and reply.get("mode") == "model_analysis"),
            "reads": sorted(map(comparable, actual_reads), key=lambda read: read["target"])
            == sorted(map(comparable, reads), key=lambda read: read["target"]),
            "evidence": len(evidence) == len(reads),
            "followup": followup is None if previous is None else followup is not None
            and all(([comparable(read) for read in followup.get(key, [])] == list(map(comparable, value))
                     if key == "options" else followup.get(key) == value) for key, value in previous.items()),
            "tracking": client.fixture.advisor.goal == LUNAR,
        }
        if partial:
            checks["clarification"] = (plan.get("pending", {}).get("task") == TASK
                                       and bool((reply or {}).get("query_answer", {}).get("clarify")))
        elif not reads:
            actual_options = clarify.get("options")
            checks["clarification"] = bool(clarify) and (
                actual_options is None if options is None else
                actual_options is not None and list(map(comparable, actual_options)) == list(map(comparable, options)))
            checks["no-game-read"] = not game_reads
        else:
            checks["clarification"] = not clarify and "pending" not in plan
        if BAG_READ in reads:
            material = next((part for part in evidence if part.get("item")), {})
            checks["carried-only"] = ("随身 ×5" in body and material and
                                      not ({"camp", "last_seen", "site", "boss_world"} & material.keys())
                                      and game_reads.get("inventory", 0) > 0
                                      and game_reads.get("entities", 0) == 0 and game_reads.get("rift", 0) == 0)
        if forecast:
            checks["live-read"] = game_reads.get("rift", 0) > 0 and any(part.get("boss_world") for part in evidence)
        errors = [key for key, passed in checks.items() if not passed]
        unavailable = bool((reply or {}).get("ai_unavailable"))
        outcome = provider_error or ("lua_unavailable" if unavailable else "semantic" if errors else "pass")
        rows.append({"case": case, "question": question, "followup": followup, "plan": plan, "clarify": clarify,
                     "tools": [call["tool"] for call in calls], "evidence": evidence, "game_reads": game_reads,
                     "answer": body, "model_requests": requests, "outcome": outcome, "errors": errors,
                     "provider_error": provider_error, "ai_unavailable": unavailable,
                     "ms": round((monotonic() - started) * 1000)})
        return outcome == "pass"

    def next_turn(client, ok, case, question, **expected):
        if ok:
            replay(client, case, question, **expected)
        else:
            rows.append({"case": case, "outcome": "blocked_by_previous_turn", "errors": []})

    c = create()
    next_turn(c, replay(c, "partial-unbound", PARTIAL, reads=(BAG_READ,), partial=True),
              "resume-where", NAME, reads=(DRAGON,), previous={"task": TASK, "completed": [BAG_READ]})
    c = create()
    next_turn(c, replay(c, "emit-ordered-choices", CHOOSE, options=GUIDES), "choose-guide", FIRST,
              reads=(GUIDES[0],), previous={"options": GUIDES})
    c = create()
    c.fixture.Cave(False)
    c.fixture.Rift(True, True, True)
    next_turn(c, replay(c, "emit-live-choices", CHOOSE_NOW, options=LIVE), "choose-live", FIRST,
              reads=(LIVE[0],), previous={"options": LIVE}, forecast=True)
    c = create()
    next_turn(c, replay(c, "offer-before-change", CHOOSE, options=GUIDES), "choose-and-change-scope", CHANGE_SCOPE,
              reads=(DRAGON_LIVE,), previous={"options": GUIDES})
    replay(create(), "dependency-blocks-inventory", CONDITIONAL)
    replay(create(), "only-clarification", AMBIGUOUS)
    replay(create(), "only-carried-count", BAG, reads=(BAG_READ,))
    replay(create(), "two-independent-reads", DUAL, reads=(DRAGON, BAG_READ))
    if not real:
        for case in ("superseded", "expired"):
            c = create()
            _, release = c.ask(PARTIAL, hold=True)
            if case == "superseded":
                replay(c, "new-question", BAG, reads=(BAG_READ,))
            else:
                for _ in range(18):
                    c.fixture.Tick()
            before = c.unpack(c.fixture.notes.bridge)
            release()
            after = c.unpack(c.fixture.notes.bridge)
            ok = before == after and not c.fixture.advisor.bridge.ai_followup
            rows.append({"case": "late-" + case, "outcome": "pass" if ok else "semantic",
                         "errors": [] if ok else ["late-clarification"]})
            replay(c, case + "-no-followup", BAG, reads=(BAG_READ,))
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

        def advance():
            nonlocal offset
            offset += LIFETIME + 1

        agent = Agent(knowledge, clock=clock, provider=GraphProvider(knowledge, model=trace, compose=False))
        stack.callback(agent.executor.shutdown, cancel_futures=True)
        port = stack.enter_context(host_for(Bridge(knowledge, clock=clock), agent))
        rows = run(port, advance, trace, args.chatgpt)
    report = {"model": getattr(model, "model", "fixture"), "rows": rows, "metrics": agent.diagnostics()}
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({row["case"]: row["outcome"] for row in rows}, ensure_ascii=False))
    return int(any(row["outcome"] != "pass" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
