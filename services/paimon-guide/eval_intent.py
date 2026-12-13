"""Replay natural save, guide, route and stock questions through both Mod RPCs."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
from pathlib import Path
from time import monotonic

from agent import Agent
from bridge import Bridge, LIFETIME
from eval_query import Client, LUNAR, SHADOW, text
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


FORAGE = "今晚要去地表蹲装甲熊獾，会白跑吗？"
VARG = "我从洞里赶过去能撞见附身座狼吗？"
QUEEN = "我想继续做暗影女王，这档先办哪件？"
SCION = "想接着做天体后裔，先从哪一步着手？"
FOSSILS = "包里备的化石片，这回还得捎几块？"
WORLD = ("get_query_evidence",)


def run(port, agent, enter_scenario, analysis, model):
    rows = []

    def create():
        enter_scenario()
        return Client(port, model=model and analysis)

    def ask(client, case, question, *, intent, goal=None, route=None, tool=None, source=None,
            phrases=(), forbidden=(), fields=(), absent=(), live=None, history=None, offline=False):
        f = client.fixture
        before = agent.diagnostics()
        started = monotonic()
        initial, result = client.ask(question, analysis=analysis)
        elapsed = round((monotonic() - started) * 1000)
        after = agent.diagnostics()
        plan = client.unpack(f.advisor.query_memory)
        plan = plan["query"] if plan else {}
        answer = text(result or initial)
        tools = tuple(row["tool"] for row in client.received if row["kind"] == "tool_request")
        reads = [row["result"] for row in client.sent if row["kind"] == "tool_result"]
        start = next((row for row in client.sent if row["kind"] == "start"), {})
        if goal:
            f.Call("bridge_source")
        actual_source = f.Source() if goal else None
        observed = reads[-1] if reads else {}
        world = observed.get("boss_world", {})
        if tool == "route":
            second = "get_inventory" if intent == "materials" else "get_preconditions"
            expected_tools = ("get_progress", second) if analysis else ("get_preconditions",)
        elif goal and not offline:
            expected_tools = WORLD
        else:
            expected_tools = ()
        checks = {
            "intent": plan.get("intent", "clarify") == intent,
            "object": plan.get("goal") == goal,
            "route": plan.get("route") == route,
            "tools": tools == expected_tools and len(reads) == len(expected_tools),
            "reply": bool(result and not result.get("unavailable")) == bool(expected_tools),
            "tracking": f.advisor.goal == LUNAR,
            "source": not source or actual_source == source,
            "fields": all(key in observed for key in fields) and not any(key in observed for key in absent),
            "live": live is None or (world.get("scope"), world.get("active")) == live,
            "history": world.get("history", {}).get("day") == history,
        }
        errors = [key for key, value in checks.items() if not value]
        errors += [f"missing:{phrase}" for phrase in phrases if phrase not in answer]
        errors += [f"unexpected:{phrase}" for phrase in forbidden if phrase in answer]
        rows.append({"case": case, "entry": "analyze" if analysis else "ask", "question": question, "intent": intent,
                     "plan": plan, "tool_goal": start.get("goal"), "tools": tools, "facts": reads,
                     "source": actual_source, "response": answer, "mode": (result or initial).get("mode", "offline"),
                     "model_attempts": after.get("model_attempts", 0) - before.get("model_attempts", 0), "ms": elapsed,
                     "fallback": {key.removeprefix("fallback_"): value - before.get(key, 0)
                                  for key, value in after.items() if key.startswith("fallback_") and value > before.get(key, 0)},
                     "errors": errors})

    def boss(client, case, question, boss, intent="guide", **assertions):
        ask(client, case, question, intent=intent, goal="boss_" + boss, source="boss/" + boss,
            absent=("boss_world",) if intent == "guide" else (), **assertions)

    client = create()
    f = client.fixture
    f.Cave(False)
    f.Rift(True, True, True)
    boss(client, "bear-active", FORAGE, "mutatedbearger", "world",
         live=("surface", "yes"), phrases=("尸体条件仍需现场核实",))
    boss(client, "bear-active-rephrase", "这会过去刷装甲熊獾有希望吗？", "mutatedbearger", "world",
         live=("surface", "yes"), phrases=("尸体条件仍需现场核实",))
    f.Rift(True, False, True)
    boss(client, "bear-inactive", FORAGE, "mutatedbearger", "world",
         live=("surface", "no"), phrases=("功能已开启", "当前没有活跃", "等地表出现"))
    boss(client, "bear-combat", "现在说说装甲熊獾怎么打，要躲什么？", "mutatedbearger",
         phrases=("冲撞", "震地"), forbidden=("当前没有活跃",))

    client = create()
    f = client.fixture
    f.Rift(True, True, True)
    boss(client, "varg-cave-unknown", VARG, "mutatedwarg", "world",
         live=("cave", "unknown"), phrases=("先到地表核实",))
    f.Cave(False)
    f.SetDay(11)
    client.ask("附身座狼这会能碰上吗？", analysis=False)
    f.SetDay(12)
    f.Reload(True)
    boss(client, "varg-cave-history", VARG, "mutatedwarg", "world", live=("cave", "unknown"), history=11,
         phrases=("第 11 天", "回地表复查", "若仍活跃再找"), forbidden=("地表当前有活跃",))
    f.Reload(False)
    f.Rift(True, False, True)
    boss(client, "varg-live-over-history", "这趟来地表找附身座狼会扑空吗？", "mutatedwarg", "world",
         live=("surface", "no"), phrases=("没有活跃",), forbidden=("第 11 天",))
    boss(client, "varg-conditional", "假如我这个存档今天还没开裂隙，附身座狼会出现吗？", "mutatedwarg",
         phrases=("沿足迹", "月能幻灵"), forbidden=("当前没有活跃",))
    f.SetDay(9)
    f.Reload(True)
    boss(client, "varg-rewind", VARG, "mutatedwarg", "world", live=("cave", "unknown"),
         phrases=("先到地表核实",), forbidden=("第 11 天", "第 12 天"))

    client = create()
    f = client.fixture
    f.Rift(True, True, True)
    boss(client, "crystal-static", "晶体独眼巨鹿通常从哪儿冒出来？", "mutateddeerclops",
         phrases=("普通巨鹿死亡",), forbidden=("待核实",))
    boss(client, "crystal-live-ellipsis", "那我今晚蹲它会白去吗？", "mutateddeerclops", "world",
         live=("cave", "unknown"), phrases=("到地表核实",))
    boss(client, "crystal-transform", "普通巨鹿怎样才会变成晶体独眼巨鹿？", "mutateddeerclops",
         phrases=("月能幻灵", "活跃月亮裂隙"))
    boss(client, "bee-static", "蜂后平时从哪儿找，怎么弄出来？", "beequeen", phrases=("锤子", "巨大蜂巢"))
    boss(client, "bee-live-unavailable", "今晚去敲巢，我能见到蜂后吗？", "beequeen", "world",
         phrases=("当前出现状态待核实", "巨大蜂巢"))

    client = create()
    f = client.fixture
    shadow = {"route": SHADOW, "tool": "route", "goal": "boss_charlie_boss", "source": "shadow/weaver"}
    ask(client, "queen-progress", QUEEN, intent="progress", phrases=("钥匙已插入", "缺化石碎片 ×3"), **shadow)
    ask(client, "queen-access", "这档我现在能直接进暗影女王的场子吗？", intent="progress",
        phrases=("钥匙已插入", "缺化石碎片 ×3"), **shadow)
    ask(client, "queen-materials", "手上还缺些什么才能推进暗影女王？", intent="materials",
        phrases=("化石碎片还差 ×3", "钥匙已插入"), forbidden=("远古钥匙还差",), **shadow)
    f.bag.fossil_piece = 8
    ask(client, "queen-phase-full-bag", QUEEN, intent="progress", phrases=("钥匙已插入", "骨架待核实"),
        forbidden=("缺化石碎片", "已满足召唤条件"), **shadow)
    boss(client, "queen-mechanic", "假设仪式已经齐了，暗影女王的固定条件是什么？", "charlie_boss",
         phrases=("器官", "三个圆圈"))
    boss(client, "queen-combat", "暗影女王怎么打比较稳？", "charlie_boss", phrases=("藤蔓",))
    f.CompleteShadow(True)
    ask(client, "queen-after-finish", QUEEN, intent="progress", route=SHADOW, goal="boss_charlie_boss", tool="route",
        source="shadow/abomination", phrases=("原版终局记录已确认",), forbidden=("化石",))

    client = create()
    f = client.fixture
    f.Cave(False)
    f.Rift(False, False, True)
    lunar = {"route": LUNAR, "tool": "route", "goal": "boss_alterguardian_phase4_lunarrift"}
    ask(client, "scion-lunar-start", SCION, intent="progress", source="lunar/find_island", phrases=("备船", "月岛"), **lunar)
    f.Rift(True, True, True)
    f.Cave(False)
    ask(client, "scion-lunar-rifts", SCION, intent="progress", source="lunar/mutations",
        phrases=("变异巨鹿、熊獾和座狼",), forbidden=("备船",), **lunar)
    f.Cave(True)
    ask(client, "scion-remote", SCION, intent="progress",
        phrases=("地表", "第 6 天", "复查"), forbidden=("备船", "击败变异巨鹿"), **lunar)
    f.SetDay(4)
    ask(client, "scion-route-rewind", SCION, intent="progress",
        phrases=("地表", "核实"), forbidden=("第 6 天", "击败变异巨鹿"), **lunar)

    client = create()
    f = client.fixture
    f.Call("preview", SHADOW)
    f.bag.fossil_piece, f.counts.fossil_piece = 5, 3
    ask(client, "unnamed-route-stock", "临出门想盘点一下材料，空手还缺哪几样？", intent="materials", route=SHADOW,
        goal="query_" + SHADOW, tool="route", phrases=("化石碎片还差 ×3", "可从营地取回 ×3"))
    item = {"goal": "item_fossil_piece", "source": "shadow/weaver"}
    ask(client, "fossils-before", FOSSILS, intent="materials", fields=("item",), phrases=("随身 ×5", "还差 3"), **item)
    f.bag.fossil_piece, f.counts.fossil_piece = 7, 1
    ask(client, "fossils-after", FOSSILS, intent="materials", fields=("item",), phrases=("随身 ×7", "还差 1"), **item)
    ask(client, "fossil-rules-only", "假设手里有八个化石片，可以拿来干什么？", intent="guide",
        absent=("item",), phrases=("八块化石碎片",), forbidden=("随身 ×7",), **item)
    ask(client, "fossil-required-quantity", "召唤织影者要几块化石片？", intent="guide",
        absent=("item",), phrases=("八块化石碎片",), forbidden=("随身 ×7",), **item)
    ask(client, "other-explicit-item", "启迪碎片在箱里还剩多少？", intent="materials", goal="item_alterguardianhatshard",
        source="lunar/rift", fields=("item",), phrases=("营地 ×1",), forbidden=("化石",))
    ask(client, "item-handoff", "钥石给谁收走？", intent="handoff", goal="item_vault_key", source="shadow/ritual",
        absent=("item",), phrases=("第二只召唤之手",))
    f.ElsewhereCamp(True)
    ask(client, "camp-history", FOSSILS, intent="materials", phrases=("第3日历史 ×4",), forbidden=("取回 ×",), **item)
    f.SetDay(2)
    ask(client, "camp-after-rewind", FOSSILS, intent="materials", phrases=("营地待核实",), forbidden=("第3日",), **item)
    ask(client, "unknown-explicit-item", "那包里有几块石头？", intent="clarify",
        phrases=("哪件物品",), forbidden=("化石碎片随身",))
    f.Offline()
    ask(client, "route-offline", QUEEN, intent="progress", route=SHADOW, goal="boss_charlie_boss", offline=True,
        phrases=("钥匙已插入", "缺化石碎片 ×1"))
    return rows


def compare(report, baseline):
    def index(data):
        return {(offset, row["entry"], row["case"]): row for offset, run_ in enumerate(data["runs"]) for row in run_}

    earlier, later = index(baseline), index(report)
    paired = [(earlier[key], row) for key, row in later.items() if key in earlier]
    return {"paired": len(paired), "both_pass": sum(not a["errors"] and not b["errors"] for a, b in paired),
            "rules_only_pass": sum(not a["errors"] and bool(b["errors"]) for a, b in paired),
            "model_only_pass": sum(bool(a["errors"]) and not b["errors"] for a, b in paired),
            "answer_changes": sum(a["response"] != b["response"] for a, b in paired)}


def main(run_suite=run):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--chatgpt", action="store_true")
    mode.add_argument("--model-failure", action="store_true")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    report = {"mode": "chatgpt" if args.chatgpt else "model_failure" if args.model_failure else "rules", "runs": []}
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        provider = None
        if args.chatgpt or args.model_failure:
            from graph_runtime import GraphProvider
            if args.chatgpt:
                model = configure_chatgpt(stack, argparse.Namespace(
                    login=False, logout=False, list_models=False, chatgpt_model="gpt-6-luna"))
                report["model"] = model.model
            else:
                class FailedModel:
                    def invoke(self, _):
                        raise ConnectionError("Injected model failure")
                model = FailedModel()
            provider = GraphProvider(knowledge, model=model)
        for offset in range(args.repeat):
            with ExitStack() as round_stack:
                elapsed_between_scenarios = 0

                def clock():
                    return monotonic() + elapsed_between_scenarios

                def enter_scenario():
                    nonlocal elapsed_between_scenarios
                    elapsed_between_scenarios += LIFETIME + 1

                agent = Agent(knowledge, clock=clock, provider=provider)
                if agent.executor:
                    round_stack.callback(agent.executor.shutdown, cancel_futures=True)
                port = round_stack.enter_context(host_for(Bridge(knowledge, clock=clock), agent))
                rows = [row for analysis in (False, True)
                        for row in run_suite(port, agent, enter_scenario, analysis, bool(provider))]
            report["runs"].append(rows)
            print(json.dumps({"round": offset + 1, "total": len(rows),
                              "failures": {f'{row["entry"]}/{row["case"]}': row["errors"] for row in rows if row["errors"]},
                              "paths": Counter(row["mode"] for row in rows), "metrics": agent.diagnostics()},
                             ensure_ascii=False), flush=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.compare:
            report["comparison"] = compare(report, json.loads(args.compare.read_text(encoding="utf-8")))
            print(json.dumps(report["comparison"]))
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rows = [row for round_ in report["runs"] for row in round_]
    if args.chatgpt and not any(row["mode"] == "model_analysis" for row in rows):
        return 2
    if args.model_failure and any(row["entry"] == "analyze" and any("boss_world" in fact for fact in row["facts"])
                                  and row["mode"] != "rule_fallback" for row in rows):
        return 1
    return int(any(row["errors"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
