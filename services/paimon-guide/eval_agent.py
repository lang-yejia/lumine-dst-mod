"""Replay Paimon's v3 tasks without launching DST."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass, replace
import json
import sys
from time import monotonic, sleep

from agent import Agent, ROUTES
from bridge import BridgeError
from knowledge import Knowledge


LUNAR, SHADOW = ROUTES
COMPARE = "我手里的材料能推进哪条线，今天先做哪一件事"


def material(item, name, required, carried, equipped=0, **extra):
    return dict(item=item, name=name, required=required, carried=carried, equipped=equipped, **extra)


def route(goal, state, title, source, *parts):
    result = dict(goal=goal, state=state, title=title, guide_source=source)
    if parts:
        result["materials"] = list(parts)
    return result


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    goal: str
    reads: dict
    expected: tuple
    outcome: str = "answer"
    source: str | None = None
    compare: bool = False
    previous: str = ""
    forbidden: tuple = ()


def cases():
    lunar = route(LUNAR, "active", "开启月亮裂隙", "lunar/rift",
                  material("alterguardianhatshard", "启迪碎片", 1, 1))
    shadow = route(SHADOW, "active", "修复远古大门", "shadow/repair",
                   material("dreadstone", "绝望石", 5, 5))
    lunar_remote = route(LUNAR, "remote", "回地表核实", "lunar/find_island")
    shadow_remote = route(SHADOW, "remote", "下洞核实", "shadow/gate")
    lunar_complete = route(LUNAR, "complete", "战争瓦器人", "lunar/scion")
    shadow_complete = route(SHADOW, "complete", "暗影憎恶", "shadow/abomination")
    lunar_missing = {**lunar, "materials": [material("alterguardianhatshard", "启迪碎片", 1, 0)]}
    shadow_missing = {**shadow, "materials": [material("dreadstone", "绝望石", 5, 2)]}
    for name, left, right, expected, outcome, source in (
        ("surface", lunar, shadow_remote, ("先推进月亮线：开启月亮裂隙", "暗影线需到洞穴核实"), "answer", "lunar/rift"),
        ("caves", lunar_remote, shadow, ("先推进暗影线：修复远古大门", "月亮线需到地表核实"), "answer", "shadow/repair"),
        ("two-checklists", lunar, shadow_missing, ("先推进月亮线", "暗影线随身缺绝望石 ×3"), "answer", "lunar/rift"),
        ("two-checklists-reversed", lunar_missing, shadow, ("先推进暗影线", "月亮线随身缺启迪碎片 ×1"), "answer", "shadow/repair"),
        ("tie-tracked", lunar, shadow, ("先推进暗影线",), "answer", "shadow/repair"),
        ("one-completed", lunar_complete, shadow, ("先推进暗影线", "月亮线已结算"), "answer", "shadow/repair"),
        ("both-completed", lunar_complete, shadow_complete, ("两条主线均已结算",), "answer", None),
        ("completed-and-remote", lunar_complete, shadow_remote, ("暗影线需到洞穴核实", "月亮线已结算"), "insufficient_evidence", None),
        ("both-short", lunar_missing, shadow_missing, ("暗影线随身缺绝望石 ×3", "月亮线随身缺启迪碎片 ×1"), "insufficient_evidence", "shadow/repair"),
        ("no-checklist", lunar_remote, route(SHADOW, "active", "踩下残留眼睛", "shadow/abomination"),
         ("踩下残留眼睛", "没有已核实的材料清单"), "insufficient_evidence", "shadow/abomination"),
    ):
        yield Case(name, COMPARE, SHADOW, {"get_route_summary": {"routes": [left, right]}},
                   expected, outcome, source, compare=True)

    progress = dict(goal=SHADOW, title="修复远古大门", step="journey", confirmed=False, guide_source="shadow/repair")
    for name, question, rows, expected, outcome, previous in (
        ("camp", "我身上还缺什么", [material("dreadstone", "绝望石", 5, 2, camp=3)], "从营地取回绝望石 ×3", "answer", ""),
        ("partial-camp", "背包和营地的材料够吗", [material("dreadstone", "绝望石", 5, 2, camp=1)], "再补齐差的绝望石 ×2", "answer", ""),
        ("no-camp-stock", "材料缺啥", [material("dreadstone", "绝望石", 5, 2, camp=0)], "补齐绝望石 ×3", "answer", ""),
        ("unknown-camp", "我手里还缺什么", [material("dreadstone", "绝望石", 5, 2)], "核实营地有没有绝望石", "insufficient_evidence", ""),
        ("self-reported", "库存够不够", [material("dreadstone", "绝望石", 5, 0, declared=5)], "登记的数量为自报", "insufficient_evidence", ""),
        ("old-stock", "营地有什么材料", [material("dreadstone", "绝望石", 5, 1, last_seen=5, last_day=2)], "上次营地记录只供参考", "insufficient_evidence", ""),
        ("all-carried", "现在身上的材料够吗", [material("dreadstone", "绝望石", 5, 5)], "随身材料已达到这一步", "answer", ""),
        ("empty-checklist", "我随身要带什么材料", [], "你要查哪件物品", "insufficient_evidence", ""),
        ("follow-up", "然后呢", [material("dreadstone", "绝望石", 5, 2, camp=3)], "从营地取回绝望石 ×3", "answer", "materials"),
        ("equipped", "背包里还缺什么", [material("dreadstone", "绝望石", 5, 1, equipped=1, camp=3)], "卸回背包，再从营地取回绝望石 ×3", "answer", ""),
    ):
        inventory = {"goal": SHADOW, "materials": rows}
        yield Case(name, question, SHADOW, {"get_progress": progress, "get_inventory": inventory,
                                          "get_preconditions": {**inventory, "progress": progress}},
                   (expected,), outcome, "shadow/repair", previous=previous)

    for name, question, update, expected, outcome in (
        ("active", "现在下一步", {}, "下一步 · 修复远古大门", "answer"),
        ("verified-complete", "现在下一步", {"confirmed": True}, "当前目标已完成", "answer"),
        ("different-shard", "现在进度", {"route_state": "remote", "title": "下洞核实"}, "当前分片的路线进度待核实", "insufficient_evidence"),
        ("checkpoint", "继续主线", {"route_state": "remote", "previous_day": 12}, "历史进度记录", "insufficient_evidence"),
        ("retrieve", "接下来做什么", {"step": "retrieve_camp"}, "从营地取回绝望石 ×3", "answer"),
        ("preconditions", "怎么获得进入仪式的条件", {
            "title": "用钥石开启祭品仪式", "guide_source": "shadow/ritual",
            "detail": "带钥石回到大门，按手册交给第二只召唤之手。",
        },
         "用钥石开启祭品仪式", "answer"),
    ):
        current = progress | update
        rows = [material("dreadstone", "绝望石", 5, 2, camp=3)] if name == "retrieve" else []
        if name == "preconditions":
            rows = [material("vault_key", "钥石", 1, 1)]
        yield Case(name, question, SHADOW, {"get_progress": current,
                                           "get_preconditions": {"goal": SHADOW, "progress": current, "materials": rows},
                                           "get_inventory": {"goal": SHADOW, "materials": rows}},
                   (expected,), outcome, current["guide_source"])

    for step, expected in (("ready", "现在可以制作"), ("technology", "先到炼金引擎旁"),
                           ("owned", "已持有"), ("complete", "制作目标已完成")):
        yield Case(f"recipe-{step}", "精制折叠工具配方", "upgrade",
                   {"get_recipe_path": {"goal": "upgrade", "step": step,
                                       "recipe_action": {"step": step, "name": "折叠工具", "station": "炼金引擎"}}},
                   (expected,))


def replay(agent, case, index):
    if case.name in {"named-item", "other-route-item", "ready-guide"}:
        from eval_query import replay_case
        return replay_case(agent, case)
    knowledge = agent.knowledge
    scope = dict(load="eval", shard="1", window=index)
    base = dict(protocol_version=3, mod_version=knowledge.mod_version, content_rev=knowledge.revision,
                scope=scope, request_id="q1", fact_rev=1)
    before = agent.diagnostics()
    started = monotonic()
    tools = []
    try:
        reply = agent.exchange(dict(base, kind="start", goal=case.goal, question=case.question,
                                    compare=case.compare, previous_topic=case.previous))
        while reply["kind"] in {"pending", "tool_request"}:
            if reply["kind"] == "pending":
                if agent.executor:
                    sleep(.01)
                reply = agent.exchange(dict(base, kind="poll"))
            else:
                tool = reply["tool"]
                tools.append(tool)
                if tool not in case.reads:
                    reply = {"kind": "error", "code": "unexpected_read"}
                    break
                reply = agent.exchange(dict(base, kind="tool_result", call_id=reply["call_id"], observed_rev=1,
                                            result=case.reads[tool]))
    except BridgeError as error:
        reply = {"kind": "error", "code": str(error)}
    fact = reply.get("fact", "")
    source = next(iter(reply.get("references", [])), {}).get("source_id")
    metrics = agent.diagnostics()
    fallback = [key.removeprefix("fallback_") for key, value in metrics.items()
                if key.startswith("fallback_") and before.get(key, 0) != value]
    return dict(case=case.name, pass_=reply.get("outcome") == case.outcome and
                all(part in fact for part in case.expected) and not any(part in fact for part in case.forbidden)
                and (case.source is None or source == case.source),
                mode=reply.get("mode"), ms=round((monotonic() - started) * 1000), reads=tools,
                model_attempts=metrics.get("model_attempts", 0) - before.get("model_attempts", 0),
                fallback=fallback, fact=fact, source=source, outcome=reply.get("outcome"),
                error=reply.get("code") if reply["kind"] == "error" else None)


def challenge_cases():
    fixed = {case.name: case for case in cases()}
    for name, base, question in (
        ("camp-paraphrase", "camp", "暗影线修远古大门能直接交了么，先去取点什么？"),
        ("elliptic-follow-up", "follow-up", "那还差几个？"),
        ("verified-only", "self-reported", "库存只算派蒙亲眼看过的，我登记的别算进去。"),
        ("missing-list", "empty-checklist", "身上的东西能办成哪一步？"),
        ("current-camp", "retrieve", "先拿箱里的，具体要取几块？"),
        ("ready-guide", "preconditions", "不用再讲前面的流程，手上的钥石接下来交给谁？"),
    ):
        case = replace(fixed[base], name=name, question=question)
        if name == "ready-guide":
            # A stage title alone doesn't tell the player who receives the key.
            case = replace(case, expected=("第二只召唤之手",), source="shadow/ritual")
        yield case

    progress = dict(goal=SHADOW, title="准备并击败远古织影者", step="journey",
                    confirmed=False, guide_source="shadow/weaver")
    inventory = dict(goal=SHADOW, materials=[
        material("atrium_key", "远古钥匙", 1, 0, camp=0),
        material("fossil_piece", "化石碎片", 8, 5, camp=0),
    ])
    yield Case("named-item", "我只问化石碎片，我身上还缺几块材料？", SHADOW,
               {"get_progress": progress, "get_inventory": inventory,
                "get_preconditions": {**inventory, "progress": progress}},
               ("化石碎片随身 ×5", "还差 3"), forbidden=("远古钥匙",), source="shadow/weaver")

    for base, index, prep, title, guide, question in (
        ("surface", 1, "shadowheart_surface", "在地表准备暗影中庭", "shadow/atrium",
         "今天不下洞，月亮和暗影各有什么现在能准备的？"),
        ("caves", 0, "detector_cave", "在档案馆准备星象探测仪", "lunar/detector",
         "先不回地表，双主线能做什么准备？"),
    ):
        case = fixed[base]
        routes = list(case.reads["get_route_summary"]["routes"])
        routes[index] = dict(routes[index], preparation=prep, title=title, guide_source=guide)
        yield replace(case, name=prep + "-alternative", question=question,
                      reads={"get_route_summary": {"routes": routes}}, expected=(case.expected[0], title, "核实"))
        routes = list(routes)
        other = 1 - index
        routes[other] = {key: value for key, value in routes[other].items() if key != "materials"}
        yield Case(prep + "-preferred", question, routes[other]["goal"],
                   {"get_route_summary": {"routes": routes}}, ("先" + title, "核实"), source=guide, compare=True)


def expanded_cases():
    fixed = {case.name: case for case in cases()}
    repair = fixed["camp"].reads["get_progress"]
    for name, question, parts, expected, forbidden, outcome, previous in (
        ("after-withdrawal", "我已经取了两块，然后呢",
         material("dreadstone", "绝望石", 5, 4, camp=1),
         ("从营地取回绝望石 ×1",), ("绝望石 ×3",), "answer", "materials"),
        ("partial-stock-with-declaration", "营地的材料足够修门吗？",
         material("dreadstone", "绝望石", 5, 2, camp=1, declared=9),
         ("取回绝望石 ×1", "补齐差的绝望石 ×2", "自报"), ("取回绝望石 ×9",), "answer", ""),
        ("camp-confirmed-empty", "背包加营地还差什么材料？",
         material("dreadstone", "绝望石", 5, 2, camp=0),
         ("补齐绝望石 ×3",), ("取回", "核实营地"), "answer", ""),
        ("other-route-item", "我只问营地库存里有几块启迪碎片？",
         material("dreadstone", "绝望石", 5, 2, camp=3),
         ("启迪碎片随身 ×0", "营地 ×1", "地表核实"), ("绝望石",), "answer", ""),
    ):
        inventory = dict(goal=SHADOW, materials=[parts])
        yield Case(name, question, SHADOW,
                   {"get_progress": repair, "get_inventory": inventory,
                    "get_preconditions": {**inventory, "progress": repair}}, expected,
                   outcome=outcome, previous=previous, forbidden=forbidden)

    for name, goal, question, progress, expected, forbidden, outcome in (
        ("remote-checkpoint", SHADOW, "上次说修好了，我在地表能确认暗影主线已经结束吗？",
         dict(title="下洞核实暗影主线", route_state="remote", previous_day=24, previous_title="修复远古大门",
              guide_source="shadow/gate"),
         ("历史进度记录", "下洞核实"), ("当前目标已完成",), "insufficient_evidence"),
        ("robot-aftermath", LUNAR, "瓦器人的机体倒下了，现在算正式通关吗？",
         dict(title="可继续挑战天体后裔", route_state="aftermath", guide_source="lunar/scion"),
         ("天体后裔",), ("当前目标已完成", "已结算"), "answer"),
        ("shadow-eye-pending", SHADOW, "暗影憎恶倒下后还要做什么？",
         dict(title="踩下残留眼睛", route_state="active", guide_source="shadow/abomination"),
         ("踩下残留眼睛",), ("当前目标已完成", "已结算"), "answer"),
        ("native-finish", SHADOW, "这个目标真的完成了吗？",
         dict(title="暗影憎恶", step="complete", confirmed=True, guide_source="shadow/abomination"),
         ("当前目标已完成",), ("补齐",), "answer"),
    ):
        current = dict(goal=goal, step="journey", confirmed=False) | progress
        reads = {"get_progress": current}
        if not current["confirmed"]:
            reads.update(get_inventory={"goal": goal}, get_preconditions={"goal": goal, "progress": current})
        yield Case(name, question, goal, reads, expected, outcome=outcome, source=progress["guide_source"],
                   forbidden=forbidden)

    for step, action, expected, forbidden in (
        ("owned", {"name": "精制旅人折叠工具"}, ("已持有",), ("补齐", "从营地取回")),
        ("technology", {"name": "精制旅人折叠工具", "station": "炼金引擎"},
         ("先到炼金引擎",), ("现在可以制作",)),
        ("equipped", {"item": "goldenaxe"}, ("黄金斧 ×1 卸回背包", "从营地取回黄金斧 ×1"),
         ("补齐", "大理石")),
    ):
        ingredients = [material("marble", "大理石", 1, 0),
                       material("goldenaxe", "黄金斧", 3, 0, equipped=1, camp=2,
                                need=dict(missing=2, unequip=1, fetch=1, remaining=0, camp_known=True))]
        result = {"goal": "upgrade", "step": step, "materials": ingredients,
                  "recipe_action": {"step": step, **action}}
        yield Case(f"craft-{step}-before-materials", "精制折叠工具怎么制作？", "upgrade",
                   {"get_recipe_path": result}, expected, forbidden=forbidden)

    yield replace(fixed["both-completed"], name="completed-routes-no-repeat",
                  question="今天两条主线还需要继续吗？", forbidden=("补齐", "核实"))


def model_summary(results):
    accepted = sum(result["mode"] == "model_analysis" for result in results)
    fallbacks = sum(result["mode"] == "rule_fallback" for result in results)
    unavailable = sum("model_unavailable" in result["fallback"] for result in results)
    attempted = sum(result["model_attempts"] for result in results)
    attempted_fallbacks = sum(result["mode"] == "rule_fallback" and result["model_attempts"] > 0
                              for result in results)
    return dict(accepted=accepted, fallbacks=fallbacks, unavailable=unavailable,
                model_attempts=attempted, rule_only=sum(result["mode"] == "rule_analysis" for result in results),
                accepted_rate=accepted / attempted if attempted else 0.0,
                fallback_rate=attempted_fallbacks / attempted if attempted else 0.0,
                model_gate=accepted > 0 and unavailable == 0)


def run_cases(knowledge, selected, provider=None):
    results = []
    for index, case in enumerate(selected):
        agent = Agent(knowledge, provider=provider)
        try:
            results.append(replay(agent, case, index))
        finally:
            if agent.executor:
                agent.executor.shutdown()
    return results


def stability_summary(rounds):
    by_case = list(zip(*rounds))
    return dict(
        rounds=len(rounds),
        always_correct=sum(all(result["pass_"] for result in case) for case in by_case),
        always_incorrect=sum(not any(result["pass_"] for result in case) for case in by_case),
        unstable=[case[0]["case"] for case in by_case
                  if len({result["pass_"] for result in case}) > 1],
        path_changes=[case[0]["case"] for case in by_case
                      if len({(result["mode"], tuple(result["reads"])) for result in case}) > 1],
        protocol_errors=sum(result["error"] is not None for case in by_case for result in case),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--model", action="store_true", help="Use the configured Chat Completions model")
    mode.add_argument("--chatgpt", action="store_true", help="Use the existing ChatGPT plan authorization")
    parser.add_argument("--chatgpt-model", help="Choose a model from the authorized ChatGPT account")
    parser.add_argument("--expanded", action="store_true", help="Use the expanded scenario set")
    parser.add_argument("--repeat", type=int, default=1, help="Number of evaluation rounds")
    args = parser.parse_args()
    if args.chatgpt_model and not args.chatgpt:
        parser.error("--chatgpt-model requires --chatgpt")
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")

    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        use_model = args.model or args.chatgpt
        selected = list(challenge_cases() if use_model or args.expanded else cases())
        if args.expanded:
            selected.extend(expanded_cases())

        provider = None
        rules = []
        if use_model:
            from graph_runtime import GraphProvider

            model = None
            if args.chatgpt:
                from server import configure_chatgpt

                auth = argparse.Namespace(login=False, logout=False, list_models=False,
                                          chatgpt_model=args.chatgpt_model)
                try:
                    model = configure_chatgpt(stack, auth)
                except SystemExit as error:
                    print(error, file=sys.stderr)
                    return 2
            rules = run_cases(knowledge, selected)
            provider = GraphProvider(knowledge, model=model)

        rounds = []
        for number in range(1, args.repeat + 1):
            results = run_cases(knowledge, selected, provider)
            rounds.append(results)
            for index, result in enumerate(results):
                comparison = (dict(case=result["case"], rules=rules[index], model=result)
                              if use_model else result)
                print(json.dumps(dict(comparison, round=number), ensure_ascii=False), flush=True)

        results = [result for one_round in rounds for result in one_round]
        stability = stability_summary(rounds)
        if use_model:
            summary = model_summary(results)
            print(json.dumps(dict(rules_quality=sum(result["pass_"] for result in rules),
                                  model_quality=sum(result["pass_"] for result in results),
                                  disagreements=sum((a["fact"], a["source"]) != (b["fact"], b["source"])
                                                    for one_round in rounds for a, b in zip(rules, one_round)),
                                  cases=len(selected), trials=len(results), **stability, **summary)))
            if not summary["model_gate"]:
                return 2
        elif args.repeat > 1:
            print(json.dumps(dict(cases=len(selected), trials=len(results), **stability)))
        passed = sum(result["pass_"] for result in results)
        print(f"Answer quality {passed}/{len(results)} ({passed / len(results):.0%})")
        return int(passed / len(results) < .85)


if __name__ == "__main__":
    raise SystemExit(main())
