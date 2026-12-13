"""Compare direct, local-template and grounded model answers through the Lua RPC."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace

from agent import Agent
from bridge import Bridge
from eval_ai_partial import FixtureModel as PlannerFixture, NAME, PARTIAL, proof
from eval_query import Client, LUNAR, text
from graph_runtime import GraphProvider
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


BEAR = "我现在要去找装甲熊獾，这档的裂隙条件够吗？不用手册，只核实当前存档。"
WEAVER = "远古织影者在我这档现在能召唤吗？手头还差哪一步？只核实当前现场和随身材料。"
WHERE = "克劳斯通常在哪儿出现？只说通用地点，不用看存档。"
LOCATION_AND_NOW = "装甲熊獾平时在哪儿出没？也请核实我这档现在的裂隙。"


class FixtureModel(PlannerFixture):
    failure = None

    def invoke_plan(self, messages, schema):
        request = json.loads(messages[1].content)
        if "evidence" not in request:
            if "possibly_complete" in request:
                return SimpleNamespace(content='{"plan":{"keep":[1],"needs_clarification":false}}')
            return super().invoke_plan(messages, schema)
        if self.failure == "model_unavailable":
            raise TimeoutError("fixture generation failure")
        if self.failure == "generation_timeout":
            sleep(8)
        if self.failure and self.failure != "generation_timeout":
            paragraphs = {"invalid_evidence_reference": [{"lead": None, "refs": [99]}],
                          "invalid_model_output": [{"lead": "你已经打赢了", "refs": [1]}]}[self.failure]
        else:
            leads = {"action": "下一步：", "handbook": "按手册，", "history": "至于过去的记录，",
                     "live": "目前核实到的是：", "unknown": "还有一项要确认。"}
            group = {"action": 0, "live": 1, "unknown": 2, "history": 3, "handbook": 4}
            ordered = sorted((card for card in request["evidence"] if card["required"]),
                             key=lambda card: (card["part"], group.get(card["kind"], 5)))
            paragraphs = []
            for card in ordered:
                lead = leads.get(card["kind"], "另外，")
                paragraphs.append({"lead": lead if lead in request["available_links"] else "另外，", "refs": [card["id"]]})
        return SimpleNamespace(content=json.dumps({"plan": {"paragraphs": paragraphs}}, ensure_ascii=False))

    def plan(self, question):
        facts = {
            BEAR: ({"tool": "world", "target": "boss_mutatedbearger", "guide": False, "view": "where"}, "装甲熊獾"),
            WEAVER: ({"tool": "world", "target": "stalker_atrium", "guide": False}, "远古织影者"),
            WHERE: ({"tool": "guide", "target": "boss_klaus", "view": "where"}, "克劳斯"),
            LOCATION_AND_NOW: ({"tool": "world", "target": "boss_mutatedbearger", "view": "where"}, "装甲熊獾"),
        }
        if question in facts:
            read, alias = facts[question]
            plan = {"reads": [read]}
            if question == LOCATION_AND_NOW:
                plan["pending"] = {"clarify": "你说的是哪类裂隙？", "task": {"tool": "world"}}
            return plan, [proof(alias)]
        return super().plan(question)


class Trace:
    def __init__(self, model):
        self.model = model
        self.calls = []

    def invoke_plan(self, messages, schema):
        return self.record(messages, lambda: self.model.invoke_plan(messages, schema))

    def invoke_plan_bounded(self, messages, schema, timeout):
        bounded = getattr(self.model, "invoke_plan_bounded", None)
        if bounded:
            return self.record(messages, lambda: bounded(messages, schema, timeout))
        return self.invoke_plan(messages, schema)

    def record(self, messages, invoke):
        packet = json.loads(messages[1].content)
        fields = {"routes", "targets", "available_links", "scoped_links"}
        record = {"phase": "generate" if "evidence" in packet else "plan",
                  "input": {key: value for key, value in packet.items() if key not in fields}}
        self.calls.append(record)
        start = monotonic()
        try:
            response = invoke()
            record["output"] = response.content
            return response
        except Exception as error:
            record["provider_error"] = type(error).__name__
            raise
        finally:
            record["ms"] = round((monotonic() - start) * 1000)


def run(port, trace, real, partial_only=False, mixed_only=False):
    rows = []

    def create():
        client = Client(port, model=True)
        client.fixture.EnableAI()
        return client

    def replay(client, name, question, required, *, forbidden=(), kinds=None, forbidden_kinds=(),
               fallback=None, source=None):
        started = monotonic()
        offset = len(trace.calls)
        client.fixture.ResetReads()
        first, reply = client.ask(question)
        calls = trace.calls[offset:]
        draft = client.drafts[0] if client.drafts else {}
        body = text(reply or first)
        plan = next((msg["args"]["plan"] for msg in client.received if msg["kind"] == "tool_request"), {})
        sent = next((msg for msg in client.sent if msg["kind"] == "tool_result"), {})
        final = next((msg for msg in reversed(client.received) if msg["kind"] in {"answer", "error"}), {})
        cards = sent.get("answer_cards", [])
        latest = calls[-1] if calls else {}
        actual = (reply or {}).get("answer_status")
        errors = []
        if not (draft and actual == ("fallback" if fallback else "generated")):
            errors.append("missing_draft_or_terminal")
        if (reply or {}).get("answer_fallback") != fallback:
            errors.append("unexpected_fallback")
        if not all(token in body for token in required) or any(token in body for token in forbidden):
            errors.append("answer_evidence")
        if bool((reply or {}).get("query_answer", {}).get("clarify")) != (question == PARTIAL):
            errors.append("clarification")
        actual_kinds = {card["kind"] for card in cards}
        if (kinds and actual_kinds != kinds) or actual_kinds.intersection(forbidden_kinds):
            errors.append("scope")
        if body == text(draft) and not fallback:
            errors.append("no_visible_change")
        if client.fixture.advisor.goal != LUNAR:
            errors.append("tracking_changed")
        opened_source = None
        if source and actual == "generated":
            pages = reply["query_answer"]["pages"]
            cited = next((page for page in pages if page.get("source")), {})
            client.fixture.Call("bridge_source", str(cited.get("part", "")))
            opened_source = client.fixture.Source()
            if not cited or opened_source != source:
                errors.append("source")
        rows.append({"case": name, "question": question, "plan": plan, "cards": cards, "draft": text(draft),
                     "answer": body, "game_reads": client.unpack(client.fixture.Reads()),
                     "tool_evidence": sent.get("result"), "source_opened": opened_source, "timings_ms": {
                         "total": round((monotonic() - started) * 1000),
                         "plan": sum(call.get("ms", 0) for call in calls if call["phase"] == "plan"),
                         "generate": latest.get("ms") if latest.get("phase") == "generate" else None,
                         "first_verified": client.draft_ms[0] if client.draft_ms else None,
                     }, "model_calls": calls, "status": actual, "fallback": (reply or {}).get("answer_fallback"),
                     "wire_error": final.get("code"), "paragraphs": final.get("paragraphs"),
                     "unsupported_claims": "rejected_by_validator" if fallback in {"invalid_model_output", "invalid_evidence_reference"}
                     else "none_in_validated_composition" if actual == "generated" else "local_template",
                     "errors": errors})
        print(json.dumps({"case": name, "status": actual, "errors": errors}, ensure_ascii=False), flush=True)
        return not errors

    def partial():
        client = create()
        if replay(client, "partial", PARTIAL, ("随身 ×5", "首领"), kinds={"live"}, forbidden=("营地 ×",)):
            replay(client, "clarification-continuation", NAME, ("龙蝇", "沙漠"), kinds={"handbook"},
                   forbidden=("随身",), source="boss/dragonfly")
        else:
            rows.append({"case": "clarification-continuation", "errors": ["blocked_by_previous_turn"]})

    def mixed():
        client = create()
        client.fixture.Cave(False)
        client.fixture.Rift(True, True, True)
        replay(client, "handbook-and-live", LOCATION_AND_NOW, ("普通熊獾死亡的位置", "有活跃月亮裂隙"),
               source="boss/mutatedbearger")

    if partial_only:
        partial()
        return rows
    if mixed_only:
        mixed()
        return rows

    c = create()
    c.fixture.Cave(False)
    c.fixture.SetDay(14)
    c.fixture.Rift(True, True, True)
    replay(c, "rift-active", BEAR, ("有活跃月亮裂隙", "先找普通首领", "尸体条件仍需现场核实"),
           forbidden_kinds=("handbook",))
    c.fixture.Cave(True)
    replay(c, "cave-history", BEAR, ("身在洞穴", "第 14 天", "回地表复查"), forbidden_kinds=("handbook",))
    c.fixture.Cave(False)
    c.fixture.Rift(True, False, True)
    replay(c, "live-overrides-history", BEAR, ("没有活跃月亮裂隙", "等地表出现活跃裂隙"),
           forbidden=("第 14 天",), forbidden_kinds=("history", "handbook"))

    c = create()
    c.fixture.Night(True)
    c.fixture.Mound(True, 1, 5)
    c.fixture.bag.fossil_piece = 1
    c.fixture.bag.shadowheart = 1
    replay(c, "weaver-material-shortage", WEAVER, ("随身缺化石碎片 ×2", "骨架未拼完"), forbidden=("已满足召唤条件",))
    c.fixture.Mound(True, 1, 8)
    replay(c, "weaver-ready", WEAVER, ("已满足召唤条件", "交普通暗影中庭"), forbidden=("随身缺化石碎片",))

    replay(create(), "handbook-only", WHERE, ("赃物袋",), kinds={"handbook"}, source="boss/klaus")
    partial()
    mixed()

    if not real:
        for error in ("model_unavailable", "invalid_evidence_reference", "invalid_model_output",
                      "generation_timeout"):
            trace.model.failure = error
            client = create()
            client.fixture.Cave(False)
            client.fixture.Rift(True, True, True)
            replay(client, error, BEAR, ("有活跃月亮裂隙", "先找普通首领"), fallback=error)
        trace.model.failure = None
        for case in ("changed", "expired", "closed"):
            c = create()
            c.fixture.Cave(False)
            c.fixture.Rift(True, True, True)
            _, release = c.ask(BEAR, hold_answer=True)
            if case == "changed":
                c.fixture.Rift(True, False, True)
            elif case == "expired":
                for _ in range(13):
                    c.fixture.Tick()
            else:
                c.fixture.Call("close")
            before = c.unpack(c.fixture.notes.bridge)
            release()
            after = c.unpack(c.fixture.notes.bridge)
            ok = (before == after if case != "changed" else
                  after.get("answer_fallback") == "facts_changed" and "没有活跃月亮裂隙" in text(after))
            rows.append({"case": "late-" + case, "draft": text(c.drafts[0]),
                         "answer": text(after or {}), "fallback": (after or {}).get("answer_fallback"),
                         "errors": [] if ok else ["late_generated_answer"]})
    return rows


def compare_direct(model, questions):
    from langchain_core.messages import HumanMessage, SystemMessage

    results = {}
    for question in questions:
        started = monotonic()
        try:
            previous = ({"question": PARTIAL, "clarification": "你说的“它”是指哪一个首领？"} if question == NAME else None)
            reply = model.invoke([SystemMessage(content="你是饥荒联机版向导。请用简短自然的中文回复玩家。"),
                                  HumanMessage(content=question if previous is None else json.dumps(
                                      {"previous": previous, "question": question}, ensure_ascii=False))])
            result = {"answer": reply.content, "provided_game_evidence": [], "provided_context": previous}
        except Exception as error:
            result = {"provider_error": type(error).__name__}
        results[question] = {**result, "ms": round((monotonic() - started) * 1000)}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chatgpt", action="store_true")
    focus = parser.add_mutually_exclusive_group()
    focus.add_argument("--partial-only", action="store_true", help="Replay the two-turn partial clarification path.")
    focus.add_argument("--mixed-only", action="store_true", help="Replay the combined handbook and live query.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        model = (configure_chatgpt(stack, argparse.Namespace(login=False, logout=False, list_models=False,
                                                            chatgpt_model="gpt-6-luna"))
                 if args.chatgpt else FixtureModel())
        trace = Trace(model)
        agent = Agent(knowledge, provider=GraphProvider(knowledge, model=trace))
        stack.callback(agent.executor.shutdown, cancel_futures=True)
        port = stack.enter_context(host_for(Bridge(knowledge), agent))
        rows = run(port, trace, args.chatgpt, args.partial_only, args.mixed_only)
        if args.partial_only:
            questions = (PARTIAL, NAME)
        elif args.mixed_only:
            questions = (LOCATION_AND_NOW,)
        else:
            questions = (BEAR, WEAVER, WHERE, PARTIAL, NAME, LOCATION_AND_NOW)
        direct = compare_direct(model, questions) if args.chatgpt else {}
    report = {"model": getattr(model, "model", "fixture"), "rows": rows, "direct": direct,
              "metrics": agent.diagnostics()}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return int(any(row["errors"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
