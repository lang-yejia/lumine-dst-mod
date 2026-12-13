"""Replay action-first AI answers with native Lua evidence and optional Luna."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from types import SimpleNamespace

from agent import Agent
from bridge import Bridge
from eval_ai_answer import Trace
from eval_ai_partial import FixtureModel as PlannerFixture, proof
from eval_query import Client, LUNAR, text
from graph_runtime import GraphProvider
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


DEER = "我想打附身版的独眼巨鹿。按一般玩法，要怎么让它出现？只说生成机制，不用看我的存档。"
ORDINARY = "普通独眼巨鹿按一般玩法怎么出现？只说机制，不用看存档。"
WARG = "出门前，结合这个存档判断我该不该去找附身座狼。只说现场条件和下一步，手册先不讲。"
ROUTE = "这次我只想推进一边。月亮主线和暗影主线先做哪边？直接说我在当前分片能做的第一步。"
RECIPE = "按我现在的制作条件，精制旅人折叠工具能直接做吗？如果不能，告诉我缺的那一项。"

DEER_READ = {"tool": "guide", "target": "boss_mutateddeerclops", "view": "mechanism"}
ORDINARY_READ = {"tool": "guide", "target": "boss_deerclops", "view": "mechanism"}
WARG_READ = {"tool": "world", "target": "boss_mutatedwarg", "guide": False}
RECIPE_READ = {"tool": "recipe", "target": "recipe_upgrade"}
COMPARE_READ = {"tool": "compare_routes"}


class FixtureModel(PlannerFixture):
    unavailable = False

    def invoke_plan(self, messages, schema):
        request = json.loads(messages[1].content)
        if "reads_to_review" in request:
            # Simulate the logged unauthorized browser move and a grounded joint review.
            return SimpleNamespace(content='{"plan":{"keep":[1],"needs_clarification":false}}')
        if "evidence" not in request:
            if request["question"] == RECIPE and request.get("previous_reads"):
                return SimpleNamespace(content=json.dumps({"plan": {"reads": [RECIPE_READ]}, "bindings": [
                    proof("精制旅人折叠工具", source="previous") | {"anchor": "精制旅人折叠工具"}]}))
            return super().invoke_plan(messages, schema)
        if self.unavailable:
            raise ConnectionError("generation unavailable")
        focus = {"compare_routes": "action", "recipe": "live", "world": "action", "guide": "handbook"}
        tool = request["requests"][0]["tool"]
        cards = [card for card in request["evidence"] if card["required"]]
        first = next((card for card in cards if card["kind"] == focus[tool]), cards[0])
        return SimpleNamespace(content=json.dumps({"plan": {"first_ref": first["id"], "paragraphs": [
            {"lead": None, "refs": [card["id"] for card in cards]}]}}))

    def plan(self, question):
        if question == DEER:
            # Replays the recorded plan with the canonical alias in quote and no literal anchor.
            return {"reads": [DEER_READ]}, [proof("附身独眼巨鹿")]
        if question == WARG:
            return {"reads": [WARG_READ, {"tool": "progress", "target": LUNAR}]}, [
                proof("附身座狼"), proof(source="browser")]
        if question == ORDINARY:
            return {"reads": [ORDINARY_READ]}, [proof("普通独眼巨鹿") | {"anchor": "普通独眼巨鹿"}]
        if question == ROUTE:
            return {"reads": [COMPARE_READ]}, [proof(name) | {"anchor": name} for name in ("月亮主线", "暗影主线")]
        if question == RECIPE:
            return {"reads": [RECIPE_READ]}, [proof("精制旅人折叠工具")]
        raise AssertionError(question)


def run(port, trace, real, selected=()):
    rows = []

    def create():
        client = Client(port, model=True)
        client.fixture.EnableAI()
        return client

    def replay(client, case, question, expected, required, *, first_has=(), forbidden=(), source=None, fallback=None):
        if selected and case not in selected:
            return
        client.fixture.ResetReads()
        before = len(trace.calls)
        first, result = client.ask(question)
        payload = result or first
        answer = text(payload)
        pages = payload.get("query_answer", {}).get("pages", [])
        opening = pages[0]["text"] if pages else answer
        plan = next((msg["args"]["plan"] for msg in client.received if msg["kind"] == "tool_request"), {})
        sent = next((msg for msg in client.sent if msg["kind"] == "tool_result"), {})
        cards = sent.get("answer_cards", [])
        reads = plan.get("reads", [])
        wire = client.unpack(client.fixture.Reads())
        status = payload.get("answer_status")
        opened = None
        if source and pages:
            cite = next((page["part"] for page in pages if page.get("source")), None)
            if cite:
                client.fixture.Call("bridge_source", str(cite))
                opened = client.fixture.Source()
        checks = {
            "single_authorized_read": len(reads) == 1 and all(reads[0].get(key) == value for key, value in expected.items()),
            "no_false_clarification": "pending" not in plan and not any(msg["kind"] == "clarify" for msg in client.received),
            "status": status == ("fallback" if fallback else "generated") and payload.get("answer_fallback") == fallback,
            "evidence": all(piece in answer for piece in required) and not any(piece in answer for piece in forbidden),
            "opening": not first_has or any(piece in opening for piece in first_has),
            "handbook_scope": not source or (source == opened and not wire and all(card["kind"] == "handbook" for card in cards)),
            "tracking": client.fixture.advisor.goal == LUNAR,
        }
        errors = [key for key, passed in checks.items() if not passed]
        rows.append({"case": case, "question": question, "plan": plan, "tool_evidence": sent.get("result"),
                     "cards": cards, "opening": opening, "answer": answer, "status": status, "fallback": fallback,
                     "reported_fallback": payload.get("answer_fallback"), "game_reads": wire, "source": opened,
                     "model_calls": trace.calls[before:], "errors": errors})
        print(json.dumps({"case": case, "status": status, "errors": errors}, ensure_ascii=False), flush=True)

    replay(create(), "deer-guide", DEER, DEER_READ, ("活跃月亮裂隙", "普通巨鹿", "避免点燃尸体"),
           source="boss/mutateddeerclops")
    replay(create(), "ordinary-deer-guide", ORDINARY, ORDINARY_READ, ("冬季",),
           forbidden=("活跃月亮裂隙",), source="boss/deerclops")
    c = create()
    c.fixture.Cave(False)
    c.fixture.Rift(True, True, True)
    replay(c, "warg-active", WARG, WARG_READ, ("有活跃月亮裂隙", "先找普通首领"),
           forbidden=("月亮线当前",))
    c.fixture.Rift(True, False, True)
    replay(c, "warg-inactive", WARG, WARG_READ, ("没有活跃月亮裂隙", "等地表出现活跃裂隙"),
           forbidden=("先找普通首领",))

    c = create()
    c.fixture.Cave(False)
    replay(c, "route-surface", ROUTE, COMPARE_READ, ("备船寻找月岛",), first_has=("备船寻找月岛",),
           forbidden=("材料清单",))
    c.fixture.advisor.inst.components.luminejourney.experienced.alterguardian_phase3 = True
    c.fixture.Cave(False)
    c.fixture.bag.alterguardianhatshard = 1
    replay(c, "route-rift-stage", ROUTE, COMPARE_READ, ("带启迪碎片到瓦格斯塔夫",),
           first_has=("带启迪碎片到瓦格斯塔夫",))
    c = create()
    c.fixture.Cave(True)
    replay(c, "route-cave", ROUTE, COMPARE_READ, ("先补齐化石碎片 ×3",),
           first_has=("先补齐化石碎片 ×3",), forbidden=("先备船",))

    c = create()
    c.fixture.bag.nightmarefuel = 0
    replay(c, "craft-missing", RECIPE, RECIPE_READ, ("不能直接制作", "缺噩梦燃料 ×1"),
           first_has=("不能直接制作", "缺噩梦燃料"), forbidden=("材料尚待核实", "缺哪项需"))
    c.fixture.bag.nightmarefuel = 1
    replay(c, "craft-ready", RECIPE, RECIPE_READ, ("当前可以制作",), first_has=("当前可以制作",),
           forbidden=("缺噩梦燃料", "不能直接制作"))
    c.fixture.advisor.inst.components.builder.accessible_tech_trees.SCIENCE = 0
    replay(c, "craft-technology", RECIPE, RECIPE_READ, ("科技条件当前不满足", "炼金引擎"),
           first_has=("科技条件当前不满足",), forbidden=("缺噩梦燃料",))
    if not real:
        c = create()
        c.fixture.Cave(False)
        trace.model.unavailable = True
        replay(c, "route-generation-fallback", ROUTE, COMPARE_READ, ("备船寻找月岛",),
               first_has=("备船寻找月岛",), fallback="model_unavailable")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chatgpt", action="store_true")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", action="append", default=[], help="Only replay the selected named cases.")
    args = parser.parse_args()
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        model = configure_chatgpt(stack, argparse.Namespace(login=False, logout=False, list_models=False,
                                  chatgpt_model="gpt-6-luna")) if args.chatgpt else FixtureModel()
        trace = Trace(model)
        agent = Agent(knowledge, provider=GraphProvider(knowledge, model=trace))
        stack.callback(agent.executor.shutdown, cancel_futures=True)
        port = stack.enter_context(host_for(Bridge(knowledge), agent))
        rows = run(port, trace, args.chatgpt, args.case)
    if not rows or set(args.case) - {row["case"] for row in rows}:
        parser.error("--case must name a scenario available in this mode")
    with args.output.open("w", encoding="utf-8") as file:
        json.dump({"model": getattr(model, "model", "fixture"), "rows": rows, "metrics": agent.diagnostics()},
                  file, ensure_ascii=False, indent=2)
    return int(any(row["errors"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
