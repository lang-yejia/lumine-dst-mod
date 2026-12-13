"""Replay the reported planner regressions through Lua RPC."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from types import SimpleNamespace

from agent import Agent
from bridge import Bridge
from eval_ai_answer import Trace
from eval_query import Client, LUNAR, SHADOW, text
from graph_runtime import GraphProvider
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


WARG = "出门前帮我核实这个档的附身座狼条件。我在当前分片应该先做什么？通用攻略不用说。"
BEAR = "熊獾被月能幻灵附身后的形态，怎么让它出现？只讲通常机制，普通熊獾的攻略先不用。"
MIXED = "那个首领通常去哪儿找？另外我背包里有几块绝望石，只数随身。"
RESUME = "我说的是龙蝇。"
DEPENDENT = "先确认那只首领在这档能不能遇到。只有现在能遇到，才数我背包里的绝望石。"
ORDINARY = "普通熊獾平时在哪儿出没？只查手册里的地点，附身形态不用查。"
WARG_READ = {"tool": "world", "target": "boss_mutatedwarg", "guide": False}
BEAR_READ = {"tool": "guide", "target": "boss_mutatedbearger", "view": "mechanism"}
STOCK = {"tool": "materials", "target": "item_dreadstone", "scope": "carried"}
DRAGON = {"tool": "guide", "target": "boss_dragonfly", "view": "where"}
PLAIN = {"tool": "guide", "target": "boss_bearger", "view": "where"}


def proof(anchor, quote=None, *, source="question", after=None):
    return {"source": source, "anchor": anchor, "quote": quote, "after": after}


class FixtureModel:
    def invoke_plan(self, messages, schema):
        request = json.loads(messages[1].content)
        question = request["question"]
        bindings = None
        if "evidence" in request:
            ids = [card["id"] for card in request["evidence"] if card["required"]]
            plan = {"first_ref": ids[0], "paragraphs": [{"lead": None, "refs": ids}]}
        elif "reads_to_review" in request:
            plan = {"keep": [], "needs_clarification": True}
        elif "forms" in request:
            plan = {"target": "boss_mutatedbearger"}
        elif "inventory_candidates" in request:
            plan = {"inventory": [{"target": STOCK["target"], "scope": "carried", "anchor": "绝望石",
                               "after": "只有现在能遇到" if question == DEPENDENT else None}],
                "task": {"tool": "world"} if question == DEPENDENT else {"tool": "world", "view": "where"}}
        elif question == WARG:
            plan = {"reads": [WARG_READ, {"tool": "progress", "target": LUNAR}]}
            bindings = [proof("附身座狼"), proof("我在当前分片应该先做什么", source="browser")]
        elif question == BEAR:
            plan, bindings = {"reads": [BEAR_READ]}, [proof("熊獾被月能幻灵附身后的形态", "装甲熊獾")]
        elif question in (MIXED, DEPENDENT):
            task = {"tool": "world"} if question == DEPENDENT else {"tool": "guide", "view": "where"}
            plan = {"clarify": "你指哪个首领？", "options": [
                {**task, "target": target} for target in ("boss_charlie_boss", "boss_shrouden")]}
        elif question == RESUME:
            plan = {"reads": [DRAGON, {**STOCK, "target": "item_fossil_piece"}]}
            bindings = [proof("那个首领", "龙蝇", source="pending"), proof("绝望石", "化石碎片")]
        elif question == ORDINARY:
            plan, bindings = {"reads": [PLAIN]}, [proof("普通熊獾")]
        else:
            raise AssertionError(question)
        return SimpleNamespace(content=json.dumps({"plan": plan, "bindings": bindings}, ensure_ascii=False))


def run(port, trace, selection):
    rows = []

    def create(route=None):
        client = Client(port, model=True)
        client.fixture.EnableAI()
        if route:
            client.fixture.Call("preview", route)
        return client

    def replay(client, case, question, expected, required, *, clarification=False, inventory=False, source=None):
        if selection and case not in selection:
            return True
        before = len(trace.calls)
        client.fixture.ResetReads()
        first, reply = client.ask(question)
        answer = text(reply or first)
        wire = client.unpack(client.fixture.Reads())
        plan = next((row["args"]["plan"] for row in client.received if row["kind"] == "tool_request"), {})
        start = next(row for row in client.sent if row["kind"] == "start")
        sent = next((row for row in client.sent if row["kind"] == "tool_result"), {})
        reads = plan.get("reads", [])
        opened = None
        if source and reply and reply.get("query_answer"):
            page = next((page for page in reply["query_answer"].get("pages", []) if page.get("source")), {})
            if page.get("part"):
                client.fixture.Call("bridge_source", str(page["part"]))
                opened = client.fixture.Source()
        final_clarify = ((reply or {}).get("query_answer", {}).get("clarify") if expected else
                         next((row.get("text") for row in client.received if row["kind"] == "clarify"), None))
        checks = {
            "evidence": all(value in answer for value in required),
            "selected_read": len(reads) == (1 if expected else 0) and
            (not expected or all(reads[0].get(key) == value for key, value in expected.items())),
            "clarification": bool(final_clarify) == clarification,
            "published": not expected or bool(reply and reply.get("answer_status") in ("generated", "fallback")),
            "scope": (wire.get("inventory", 0) > 0 and wire.get("entities", 0) == 0 and "营地 ×" not in answer
                      if inventory else wire.get("inventory", 0) == 0),
            "source": not source or opened == source and not wire,
            "dependent_zero_reads": bool(expected) or not wire and not sent
            and not any(row.get("options") for row in client.received if row["kind"] == "clarify"),
        }
        if case == "resume":
            followup = start.get("ai_followup", {})
            checks["completed_inventory"] = followup.get("completed") == [STOCK]
            checks["pending_scope"] = followup.get("task") == {"tool": "guide", "view": "where"}
        errors = [key for key, passed in checks.items() if not passed]
        rows.append({"case": case, "question": question, "plan": plan, "followup": start.get("ai_followup"),
                     "answer": answer, "evidence": sent.get("result"), "reads": wire, "source": opened,
                     "status": (reply or {}).get("answer_status"), "fallback": (reply or {}).get("answer_fallback"),
                     "model_calls": trace.calls[before:], "errors": errors})
        print(json.dumps({"case": case, "errors": errors, "status": rows[-1]["status"]}, ensure_ascii=False), flush=True)
        return not errors

    for active in (True, False):
        client = create()
        client.fixture.Cave(False)
        client.fixture.Rift(True, active, True)
        replay(client, "warg-active" if active else "warg-inactive", WARG,
               {"tool": "world", "target": "boss_mutatedwarg"},
               ("先找普通首领",) if active else ("等地表出现活跃裂隙",))
    replay(create(SHADOW), "bear-described", BEAR, {"tool": "guide", "target": BEAR_READ["target"]},
           ("活跃月亮裂隙", "避免点燃尸体"), source="boss/mutatedbearger")
    replay(create(SHADOW), "bear-ordinary", ORDINARY, {"tool": "guide", "target": PLAIN["target"]},
           ("秋季地表",), source="boss/bearger")
    client = create(SHADOW)
    client.fixture.bag.dreadstone = 4
    if replay(client, "partial", MIXED, STOCK, ("绝望石随身 ×4",), clarification=True, inventory=True):
        replay(client, "resume", RESUME, {"tool": "guide", "target": DRAGON["target"]}, ("龙蝇沙漠",),
               source="boss/dragonfly")
    elif not selection or "resume" in selection:
        rows.append({"case": "resume", "errors": ["blocked_by_previous_turn"]})
    replay(create(SHADOW), "dependent", DEPENDENT, None, ("首领",), clarification=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chatgpt", action="store_true")
    parser.add_argument("--group", choices=("all", "warg", "forms", "inventory"), default="all")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    selection = {"all": (), "warg": ("warg-active", "warg-inactive"), "forms": ("bear-described", "bear-ordinary"),
                 "inventory": ("partial", "resume", "dependent")}[args.group]
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        model = configure_chatgpt(stack, argparse.Namespace(login=False, logout=False, list_models=False,
                                  chatgpt_model="gpt-6-luna")) if args.chatgpt else FixtureModel()
        trace = Trace(model)
        agent = Agent(knowledge, provider=GraphProvider(knowledge, model=trace))
        stack.callback(agent.executor.shutdown, cancel_futures=True)
        port = stack.enter_context(host_for(Bridge(knowledge), agent))
        rows = run(port, trace, selection)
    with args.output.open("w", encoding="utf-8") as file:
        json.dump({"model": getattr(model, "model", "fixture"), "rows": rows, "metrics": agent.diagnostics()},
                  file, ensure_ascii=False, indent=2)
    return int(any(row["errors"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
