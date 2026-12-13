"""Replay the production AI entry through Lua, the tool bridge and LangGraph."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from agent import Agent
from bridge import Bridge, LIFETIME
from eval_query import Client, LUNAR, text
from graph_runtime import GraphProvider
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


BEAR = "跑去等装甲熊獾，会不会扑空？通常又在哪儿出没？"
GUIDE = "远古织影者怎么招出来？只说原版做法，别碰我的存档。"
COMPARE = "继续做暗影女王，还是先开月亮线？想知道先做一个什么。"
CAMP = "先只盘一下营地的启迪碎片，背包别查。"
ROUTE = "就这档而言，想打战争瓦器人的话，眼下先干哪一件？"
FOLLOW = "那现在回地面还值得去找它吗？"
PLANS = {
    BEAR: [{"tool": "world", "target": "boss_mutatedbearger", "view": "where"}],
    GUIDE: [{"tool": "guide", "target": "stalker_atrium"}],
    COMPARE: [{"tool": "compare_routes"}],
    CAMP: [{"tool": "materials", "target": "item_alterguardianhatshard", "scope": "camp"}],
    ROUTE: [{"tool": "progress", "target": LUNAR}],
    FOLLOW: [{"tool": "world", "target": "boss_mutatedbearger"}],
}


class FixtureModel:
    def invoke(self, messages):
        request = json.loads(messages[1].content)
        return SimpleNamespace(content=json.dumps({"reads": PLANS[request["question"]]}))


class RecordedModel:
    def __init__(self, model):
        self.provider = model
        self.model = model.model
        self.outputs = []

    def invoke_plan(self, messages, schema):
        try:
            result = self.provider.invoke_plan(messages, schema)
        except Exception:
            self.outputs.append(None)
            raise
        self.outputs.append(result.content)
        return result


def run(port, expire):
    rows = []

    def create():
        expire()
        client = Client(port, model=True)
        client.fixture.EnableAI()
        return client

    def replay(client, case, question, *, proof, phrases=(), previous=None):
        t = monotonic()
        first, reply = client.ask(question)
        start = next(m for m in client.sent if m["kind"] == "start")
        reads = [m["result"]["parts"] for m in client.sent if m["kind"] == "tool_result"]
        tools = [m for m in client.received if m["kind"] == "tool_request"]
        plan = tools[0]["args"].get("plan") if tools else None
        bridge_error = next((m.get("code") for m in client.received if m["kind"] == "error"), None)
        answer = reply.get("query_answer", {}) if reply else {}
        result = " ".join(page["text"] for page in answer.get("pages", [])) if answer else text(reply or first)
        expected = {
            "raw_entry": start["question"] == question and "ai_context" in start and "route_intent" not in start
                         and start["goal"] == "question_bundle" and not first.get("query_answer"),
            "model_answer": bool(reply and reply.get("mode") == "model_analysis" and answer),
            "previous": (not start.get("ai_previous") if previous == () else previous is None
                         or (start.get("ai_previous") or [None])[0] == previous),
            "evidence": len(reads) == 1 and proof(reads[0]),
            "tracking": client.fixture.advisor.goal == LUNAR,
        }
        errors = [name for name, ok in expected.items() if not ok] + [f"missing:{p}" for p in phrases if p not in result]
        rows.append(dict(case=case, question=question, plan=plan, mode=(reply or {}).get("mode"), bridge_error=bridge_error,
                         evidence=reads, answer=result, errors=errors, ms=round((monotonic() - t) * 1000)))

    c = create()
    c.fixture.Cave(False)
    c.fixture.SetDay(8)
    for active in (False, True):
        c.fixture.Rift(True, active, True)
        replay(c, f"bear-{active}", BEAR, proof=lambda parts: any(
            row.get("boss_world", {}).get("active") == ("yes" if active else "no") for row in parts),
            phrases=("普通熊獾死亡", "当前有活跃" if active else "当前没有活跃"))
    c.fixture.Cave(True)
    replay(c, "bear-cave-named", BEAR, proof=lambda parts: any(
        row.get("boss_world", {}).get("history", {}).get("day") == 8 for row in parts),
        phrases=("第 8 天", "回地表复查"), previous=())
    follow = rows[-1]["plan"]["reads"][0] if rows[-1]["plan"] else None
    replay(c, "bear-cave-followup", FOLLOW, proof=lambda parts: [row.get("goal") for row in parts] == ["boss_mutatedbearger"],
        phrases=("回地表复查",), previous=follow)

    c = create()
    replay(c, "pure-guide", GUIDE, proof=lambda rows: all("site" not in row and "materials" not in row for row in rows),
        phrases=("八块化石碎片",))
    replay(c, "camp-only", CAMP, proof=lambda rows: any(row.get("item", {}).get("camp") == 1
                                                      and "carried" not in row["item"] for row in rows),
        phrases=("营地 ×1",))
    replay(c, "compare", COMPARE, proof=lambda rows: len(rows) == 1 and len(rows[0].get("routes", [])) == 2,
        phrases=("地表", "化石碎片"))
    c.fixture.Cave(False)
    c.fixture.Rift(True, True, True)
    replay(c, "route", ROUTE, proof=lambda rows: any(row.get("progress", {}).get("goal") == LUNAR for row in rows),
        phrases=("变异巨鹿、熊獾和座狼",))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chatgpt", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        model = FixtureModel()
        if args.chatgpt:
            model = RecordedModel(configure_chatgpt(stack, argparse.Namespace(
                login=False, logout=False, list_models=False, chatgpt_model="gpt-6-luna")))
        offset = 0

        def clock():
            return monotonic() + offset

        def expire():
            nonlocal offset
            offset += LIFETIME + 1

        agent = Agent(knowledge, clock=clock, provider=GraphProvider(knowledge, model=model, compose=False))
        stack.callback(agent.executor.shutdown, cancel_futures=True)
        port = stack.enter_context(host_for(Bridge(knowledge, clock=clock), agent))
        rows = run(port, expire)
    if isinstance(model, RecordedModel):
        for row, output in zip(rows, model.outputs):
            if row["errors"]:
                row["model_output"] = output
    report = {"model": getattr(model, "model", "fixture"), "rows": rows, "metrics": agent.diagnostics()}
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"passed": sum(not row["errors"] for row in rows), "total": len(rows),
                      "errors": {row["case"]: row["errors"] for row in rows if row["errors"]},
                      "metrics": report["metrics"]}, ensure_ascii=False))
    return int(any(row["errors"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
