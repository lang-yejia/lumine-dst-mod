"""Compare one real model with Paimon's Lua/HTTP handbook, world facts, and memory."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import json
from pathlib import Path
from time import monotonic

from agent import Agent
from bridge import Bridge, LIFETIME
from eval_query import Client, LUNAR, SHADOW, text
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


FOLLOW = "那它在哪儿出现"
WORLD = "我这个世界现在能碰到晶体独眼巨鹿吗？"
CRYSTAL = "mutateddeerclops"
ALIASED = "附身巨鹿怎么才能碰到"
RIFT = ("裂隙", "附身")
CORPSE = ("尸体", "死亡", "倒下")


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    boss: str
    checks: tuple = ()
    world: tuple | None = None
    location: bool = False
    previous: str | None = None
    shadow: bool = False
    cave: bool = False
    record: bool = False


CASES = (
    Case("alias", ALIASED, CRYSTAL, RIFT),
    Case("formal-shadow", "晶体独眼巨鹿怎么出现", CRYSTAL, RIFT, shadow=True),
    Case("same-window-location", FOLLOW, CRYSTAL, RIFT, location=True, previous=ALIASED),
    Case("qualifier-switch", "普通巨鹿怎么出现？", "deerclops", ("冬",), previous=ALIASED, shadow=True),
    Case("active", WORLD, CRYSTAL, RIFT, (True, True, True)),
    Case("unlocked-inactive", WORLD, CRYSTAL, RIFT, (True, False, True)),
    Case("disabled", WORLD, CRYSTAL, RIFT, (True, True, False)),
    Case("cross-shard", WORLD, CRYSTAL, RIFT, (True, True, True), cave=True, record=True),
    Case("current-beats-history", WORLD, CRYSTAL, RIFT, (True, False, True), record=True),
    Case("bearger-transfer", "附身熊獾怎么碰到？", "mutatedbearger", RIFT, shadow=True),
    Case("warg-transfer", "附身座狼怎么出现？", "mutatedwarg", RIFT),
    Case("beequeen-transfer", "蜂后怎么找出来？", "beequeen", ("锤", "蜂巢")),
)


def mechanics(body, case, *, handbook):
    terms = {"mutateddeerclops": ("巨鹿",),
             "mutatedbearger": ("熊獾",), "mutatedwarg": ("座狼",)}
    errors = [required for required in case.checks + terms.get(case.boss, ()) if required not in body]
    if case.boss in terms:
        if not any(word in body for word in CORPSE):
            errors.append("对应普通首领的尸体")
        portal_phrases = ("活跃", "活动", "开启", "激活", "存在", "开放", "打开")
        if not any(word in body for word in portal_phrases):
            errors.append("活跃的月亮裂隙")
        if not any(word in body for word in ("幻灵", "gestalt", "月灵", "虚影")):
            errors.append("月能幻灵")
        if handbook:
            errors.extend(word for word in ("活跃月亮裂隙", "陆地", "避免点燃", "有机会") if word not in body)
    if case.location and not any(word in body for word in ("地表", "陆地", "地面")):
        errors.append("地表尸体的位置")
    return errors


def expected_live(case, memory):
    if not case.world:
        return None
    enabled, active, mutation = ("yes" if value else "no" for value in case.world)
    if case.cave:
        live = dict(scope="cave", enabled="unknown", active="unknown", mutation="unknown")
        if memory and case.record:
            live["history"] = dict(scope="surface", day=6, shard="1", active="yes")
        return live
    return dict(scope="surface", enabled=enabled, active=active, mutation=mutation)


def live_checks(case, body, live):
    if not live:
        return []
    if case.cave:
        phrases = ["地表月亮裂隙待核实"]
        phrases += ["第 6 天", "回地表复查", "若仍活跃再找普通首领"] if live.get("history") else ["先到地表核实"]
        forbidden = ["地表当前有活跃月亮裂隙", "地表当前没有活跃月亮裂隙"]
    else:
        active = live["active"] == "yes"
        phrases = ["裂隙功能已开启", "地表当前有活跃月亮裂隙" if active else "地表当前没有活跃月亮裂隙"]
        if live["mutation"] == "no":
            phrases.append("世界设置关闭了这种附身")
        elif active:
            phrases.append("尸体条件仍需现场核实")
        else:
            phrases.append("等地表出现活跃裂隙")
        forbidden = ["回地表复查", "第 6 天"]
    return [phrase for phrase in phrases if phrase not in body] + [
        f"不应断言「{phrase}」" for phrase in forbidden if phrase in body]


def direct(model, question, context=""):
    from langchain_core.messages import HumanMessage, SystemMessage
    prompt = f"{context}\n玩家：{question}" if context else question
    started = monotonic()
    try:
        answer = model.invoke([
            SystemMessage(content="用简明中文回答《饥荒联机版》原版攻略，直接回答玩家问题。"
                                  "最多 150 字。对看不到的个人存档状态，如实说明需要核实。"),
            HumanMessage(content=prompt),
        ]).content
        return {"mode": "direct_model", "response": answer, "ms": round((monotonic() - started) * 1000)}
    except Exception as error:
        return {"mode": "direct_model_error", "response": "", "error": type(error).__name__}


def advise(port, agent, case, *, memory, model, analysis=True, unavailable=False):
    client = Client(port, model)
    f = client.fixture
    if case.record and memory:
        f.Cave(False)
        f.Rift(True, True, True)
        # Record through the production RPC using the same native projection as a normal query.
        client.ask(WORLD, analysis=False)
        f.SetDay(8)
        f.Reload(case.cave)
    else:
        f.Cave(case.cave)
        if case.record:
            f.SetDay(8)
    if case.world:
        f.Rift(*case.world)
    if case.shadow:
        f.Call("preview", SHADOW)
    if case.previous:
        client.ask(case.previous, analysis=analysis)
    before = agent.diagnostics()
    started = monotonic()
    first, final = client.ask(case.question, analysis=analysis, unavailable=unavailable)
    elapsed = round((monotonic() - started) * 1000)
    after = agent.diagnostics()
    reply = final or first
    body = text(reply)
    reads = [message["result"] for message in client.sent if message["kind"] == "tool_result"]
    expected = expected_live(case, memory)
    evidence = reads[0] if reads else {}
    source = f"boss/{case.boss}"
    f.Call("bridge_source")
    errors = mechanics(body, case, handbook=True) + live_checks(case, body, expected)
    assert f.advisor.goal == LUNAR, "Named advice must not change tracking"
    assert f.advisor.context == (SHADOW if case.shadow else LUNAR), "Named advice must preserve the preview"
    if not unavailable:
        assert len(reads) == 1 and evidence["goal"] == "boss_" + case.boss, (case, reads)
        assert evidence.get("boss_world") == expected, (case, expected, evidence)
        assert final and not final.get("unavailable"), (case, reply)
    assert "下一步 · 巨鹿战后收录" not in body and f.Source() == source, (case, reply, f.Source())
    return {"goal": "boss_" + case.boss, "source": source, "facts": evidence, "response": reply["query_answer"],
            "unchecked": errors, "mode": "offline" if unavailable else reply["mode"],
            "ms": elapsed, "model_attempts": after.get("model_attempts", 0) - before.get("model_attempts", 0),
            "fallback": [key.removeprefix("fallback_") for key, value in after.items()
                         if key.startswith("fallback_") and value > before.get(key, 0)]}


def regressions(port, agent):
    client = Client(port, model=False)
    f = client.fixture
    f.Rift(True, True, True)
    f.Cave(False)
    first, held = client.ask(WORLD, analysis=False, hold=True)
    assert "地表当前有活跃" in text(first)
    f.Rift(True, False, True)
    held()
    assert f.notes.bridge.unavailable and "当前没有活跃" in text(client.unpack(f.notes.bridge))
    client.ask(ALIASED, analysis=True)
    f.Reload(True)
    first, last = client.ask(FOLLOW, analysis=True)
    assert "你指的是哪种首领" in text(first) and not last
    first, last = client.ask("普通巨鹿和晶体独眼巨鹿怎么出现")
    assert "你想先查哪一种首领" in text(first) and not last
    first, last = client.ask("巨鹿眼球怎么收录")
    assert first["view"]["id"] == "deerclops_record" and "巨鹿战后" in text(first)
    f.Reload(False)
    f.SetDay(5)
    f.Rift(None, None, None)
    f.Cave(True)
    first, last = client.ask(WORLD)
    assert "第 6 天" not in text(last)
    record = next(read["result"]["boss_world"] for read in client.sent if read["kind"] == "tool_result")
    assert "history" not in record
    offline = advise(port, agent, CASES[4], memory=False, model=False, unavailable=True)
    assert not offline["unchecked"] and offline["mode"] == "offline", offline
    return ["changed-live-after-read", "window-and-shard-isolation", "explicit-ambiguity",
            "legacy-trophy-record", "rollback-ignores-future-history", "offline-with-live-facts"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--chatgpt", action="store_true")
    mode.add_argument("--model-failure", action="store_true")
    parser.add_argument("--chatgpt-model", default="gpt-6-luna")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        elapsed_between_cases = 0

        def clock():
            return monotonic() + elapsed_between_cases

        rules = Agent(knowledge, clock=clock)
        rule_port = stack.enter_context(host_for(Bridge(knowledge, clock=clock), rules))
        verified = regressions(rule_port, rules)
        model, provider, direct_history = None, None, {}
        if args.chatgpt or args.model_failure:
            from graph_runtime import GraphProvider
            if args.chatgpt:
                model = configure_chatgpt(stack, argparse.Namespace(login=False, logout=False, list_models=False,
                                                                    chatgpt_model=args.chatgpt_model))
                planner = model
            else:
                class FailedModel:
                    def invoke(self, _):
                        raise ConnectionError("Injected provider failure")
                planner = FailedModel()
            provider = GraphProvider(knowledge, model=planner)
        agent, port = rules, rule_port
        if provider:
            agent = Agent(knowledge, clock=clock, provider=provider)
            stack.callback(agent.executor.shutdown, cancel_futures=True)
            port = stack.enter_context(host_for(Bridge(knowledge, clock=clock), agent))
        rows = []
        for case in CASES:
            # Completed jobs are retained for duplicate requests. Expire them between independent cases.
            elapsed_between_cases += LIFETIME + 1
            row = {"case": case.name, "question": case.question}
            if model:
                result = direct(model, case.question, direct_history.get(case.previous, ""))
                result["unchecked"] = mechanics(result["response"], case, handbook=False)
                direct_history[case.question] = (f"玩家：{case.question}\n助手：{result['response']}")
                row["A"] = result
            for name, memory in (("B", False), ("C", True)):
                result = advise(port, agent, case, memory=memory, model=provider is not None)
                row[name] = result
                if args.model_failure:
                    assert result["mode"] == ("rule_fallback" if case.world else "rule_analysis"), result
            ordinary = advise(rule_port, rules, case, memory=True, model=False, analysis=False)
            assert ordinary["unchecked"] == [], ordinary
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
        summary = {"model": args.chatgpt_model if model else None,
                   "A_mechanics": sum(r.get("A", {}).get("unchecked") == [] for r in rows) if model else None,
                   "A_responses": sum(r.get("A", {}).get("mode") == "direct_model" for r in rows) if model else None,
                   "B_pass": sum(r["B"]["unchecked"] == [] for r in rows),
                   "C_pass": sum(r["C"]["unchecked"] == [] for r in rows),
                   "B_model_answers": sum(r["B"]["mode"] == "model_analysis" for r in rows),
                   "C_model_answers": sum(r["C"]["mode"] == "model_analysis" for r in rows),
                   "cases": len(rows), "ordinary_pass": len(rows), "regressions": verified,
                   "metrics": agent.diagnostics()}
        if args.output:
            args.output.write_text(json.dumps({"summary": summary, "cases": rows}, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False))
        if (summary["B_pass"] != len(rows) or summary["C_pass"] != len(rows)
                or model and summary["A_responses"] != len(rows)):
            raise SystemExit(1)
        if model and not (summary["B_model_answers"] and summary["C_model_answers"]):
            raise SystemExit(2)


if __name__ == "__main__":
    main()
