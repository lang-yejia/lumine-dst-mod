"""Compare clause order, exclusions, compound evidence and scoped route choices."""

from time import monotonic

from eval_intent import main
from eval_query import Client, LUNAR, SHADOW, text


BEAR = "boss_mutatedbearger"
WARG = "boss_mutatedwarg"
QUEEN = "boss_charlie_boss"
FOSSIL = "item_fossil_piece"
SHARD = "item_alterguardianhatshard"
KEYSTONE = "item_vault_key"
SINGLE = ("get_query_evidence",)
BUNDLE = ("get_question_evidence",)


def run(port, agent, enter_scenario, analysis, model):
    rows = []

    def create():
        enter_scenario()
        return Client(port, model=model and analysis)

    def ask(c, case, question, *, plan, parts=(), need=(), forbid=(), check=None,
            tools=SINGLE, citations=(), offline=False, skip_engine=()):
        f = c.fixture
        f.ResetReads()
        before, started = agent.diagnostics(), monotonic()
        first, final = c.ask(question, analysis=analysis, unavailable=offline)
        elapsed = round((monotonic() - started) * 1000)
        after = agent.diagnostics()
        engine = c.unpack(f.Reads())
        payload = final or first
        body = text(payload)
        actual = c.unpack(f.advisor.query_memory)
        actual = actual.get("query", {}) if actual else {}
        intent = actual.get("intent", "compare" if first.get("comparison") else "clarify")
        observed = [row["result"] for row in c.sent if row["kind"] == "tool_result"]
        actual_tools = tuple(row["tool"] for row in c.received if row["kind"] == "tool_request")
        children = (tuple((p["goal"], p["intent"]) for p in actual.get("parts", ())))
        transport = bool(final and not final.get("unavailable"))
        assertions = {
            "plan": (actual.get("goal"), intent) == plan,
            "parts": children == parts,
            "tools": actual_tools == tools and len(observed) == len(tools),
            "transport": transport == bool(tools),
            "tracking": f.advisor.goal == LUNAR,
            "snapshot": check is None or check(observed),
            "excluded_engine_reads": not any(engine.get(kind) for kind in skip_engine),
        }
        for slot, source in citations:
            f.Call("bridge_source", str(slot))
            assertions[f"source-{slot}"] = f.Source() == source
        errors = [key for key, passed in assertions.items() if not passed]
        errors.extend(f"missing:{word}" for word in need if word not in body)
        errors.extend(f"unexpected:{word}" for word in forbid if word in body)
        rows.append({"case": case, "entry": "analyze" if analysis else "ask", "question": question,
                     "plan": actual, "intent": intent, "tools": actual_tools, "facts": observed, "engine_reads": engine,
                     "response": body,
                     "pages": payload.get("query_answer", {}).get("pages", []), "mode": payload.get("mode", "offline"),
                     "model_attempts": after.get("model_attempts", 0) - before.get("model_attempts", 0), "ms": elapsed,
                     "fallback": {key: after[key] - before.get(key, 0) for key in after
                                  if key.startswith("fallback_") and after[key] > before.get(key, 0)},
                     "errors": errors})

    def live(active, day=None):
        return lambda observed: bool(observed) and observed[0].get("boss_world", {}).get("active") == active and (
            observed[0]["boss_world"].get("history", {}).get("day") == day)

    def static(observed):
        return bool(observed) and not ({"boss_world", "site", "item", "progress"} & observed[0].keys())

    def item_fields(required=(), denied=()):
        return lambda observed: bool(observed and "item" in observed[0] and set(required) <= observed[0]["item"].keys()
                                     and not set(denied) & observed[0]["item"].keys())

    def bundle(observed):
        return observed[0]["parts"] if observed else ()

    c = create()
    f = c.fixture
    f.Cave(False)
    for present in (True, False):
        f.Rift(True, present, True)
        expected = "当前有活跃" if present else "当前没有活跃"
        for order, question in (
            ("place-first", "装甲熊獾通常在哪儿出没？另外核实一下我这档的裂隙。"),
            ("world-first", "核实一下我这档的裂隙。装甲熊獾平时在哪儿出没？"),
        ):
            ask(c, f"{order}-{present}", question, plan=(BEAR, "world"), check=live("yes" if present else "no"),
                need=(expected, "普通熊獾死亡的位置"))
    ask(c, "bear-travel-inverted", "会不会白跑？这趟我想去地表等装甲熊獾。", plan=(BEAR, "world"),
        check=live("no"), need=("当前没有活跃",))
    ask(c, "bear-no-world", "装甲熊獾平时在哪儿？别核实这档的裂隙。", plan=(BEAR, "guide"),
        check=static, skip_engine=("rift", "inventory"), need=("普通熊獾死亡的位置",), forbid=("地表当前没有活跃",))
    ask(c, "bear-no-guide", "不看攻略。只核实装甲熊獾今天能不能刷出来。", plan=(BEAR, "world"),
        check=live("no"), need=("当前没有活跃",), forbid=("避免点燃尸体", "备用护甲"))

    c = create()
    f = c.fixture
    f.Cave(False)
    f.SetDay(14)
    f.Rift(True, True, True)
    c.ask("核实一下附身座狼现在的出现条件", analysis=False)
    f.SetDay(16)
    f.Reload(True)
    ask(c, "warg-pure-assumption", "如果今晚地表有活跃月亮裂隙，附身座狼会怎么出现？",
        plan=(WARG, "guide"), check=static, need=("沿足迹",), forbid=("第 14 天", "出发前再核实"))
    ask(c, "warg-plan-with-check", "假如今晚回地面，能碰到附身座狼吗？请核实一下我存档。",
        plan=(WARG, "world"), check=live("unknown", 14), need=("第 14 天", "回地表复查", "出发前再核实"),
        forbid=("地表当前有活跃",))
    f.SetDay(12)
    f.Reload(True)
    ask(c, "warg-rewind", "假如今晚回地面，能碰到附身座狼吗？请核实一下我存档。",
        plan=(WARG, "world"), check=live("unknown"), need=("先到地表核实",), forbid=("第 14 天",))

    c = create()
    f = c.fixture
    ask(c, "weaver-opt-out-first", "别用我的存档，只说织影者怎么召唤。", plan=("stalker_atrium", "guide"),
        check=static, skip_engine=("inventory", "entities", "rift"), need=("八块化石碎片",), forbid=("钥匙已插入",))
    ask(c, "weaver-opt-out-last", "织影者怎么召唤？只想知道做法，不用核实现场。", plan=("stalker_atrium", "guide"),
        check=static, need=("八块化石碎片",), forbid=("钥匙已插入",))
    route_tools = ("get_progress", "get_inventory") if analysis else ("get_preconditions",)
    ask(c, "queen-no-mechanism", "不问召唤条件。暗影女王开打前我包里还短什么？",
        plan=(QUEEN, "materials"), tools=route_tools, need=("化石碎片还差 ×3",), forbid=("三个圆圈",))
    ask(c, "queen-combat-only", "暗影女王怎么打？不用查本档进度。", plan=(QUEEN, "guide"),
        check=static, need=("藤蔓",), forbid=("钥匙已插入",))
    ask(c, "combat-and-mechanism", "暗影女王怎么打？顺便说说她通常如何出现。", plan=("question_bundle", "compound"),
        parts=((QUEEN, "guide"), (QUEEN, "guide")), tools=BUNDLE, need=("藤蔓", "三个圆圈"),
        citations=((1, "boss/charlie_boss"), (2, "boss/charlie_boss")))

    c = create()
    f = c.fixture
    f.bag.alterguardianhatshard = 2
    ask(c, "bag-only", "别读营地的化石库存，化石片我包里还剩多少？", plan=(FOSSIL, "materials"),
        check=item_fields(("carried",), ("camp", "last_seen")), need=("随身 ×5",), forbid=("营地 ×", "营地待核实"))
    ask(c, "camp-only", "营地启迪碎片还剩多少？别查背包。", plan=(SHARD, "materials"),
        check=item_fields(("camp",), ("carried",)), skip_engine=("inventory",), need=("营地 ×1",), forbid=("随身 ×2",))
    ask(c, "two-requests", "钥石交给谁？另外看化石片背包数量。", plan=("question_bundle", "compound"),
        parts=((KEYSTONE, "handoff"), (FOSSIL, "materials")), tools=BUNDLE,
        need=("第二只召唤之手", "随身 ×5"), citations=((1, "shadow/ritual"), (2, "shadow/weaver")))
    ask(c, "list-with-shared-read", "启迪碎片、化石片分别查一下随身数量。", plan=("question_bundle", "compound"),
        parts=((SHARD, "materials"), (FOSSIL, "materials")), tools=BUNDLE,
        check=lambda r: [p["item"]["carried"] for p in bundle(r)] == [2, 5],
        need=("启迪碎片随身 ×2", "化石碎片随身 ×5"))
    compare_stock = "我包里，启迪碎片和化石片哪个更多？"
    ask(c, "stock-comparison-more-fossils", compare_stock, plan=("question_bundle", "compound"),
        parts=((SHARD, "materials"), (FOSSIL, "materials")), tools=BUNDLE,
        need=("随身数量最高的是化石碎片 ×5",))
    f.bag.alterguardianhatshard = 8
    ask(c, "stock-comparison-more-shards", compare_stock, plan=("question_bundle", "compound"),
        parts=((SHARD, "materials"), (FOSSIL, "materials")), tools=BUNDLE,
        need=("随身数量最高的是启迪碎片 ×8",), forbid=("最高的是化石碎片",))
    f.bag.alterguardianhatshard, f.bag.fossil_piece = 0, 7
    ask(c, "two-requests-after-change", "另外看化石片背包数量。钥石交给谁？", plan=("question_bundle", "compound"),
        parts=((FOSSIL, "materials"), (KEYSTONE, "handoff")), tools=BUNDLE, need=("随身 ×7", "第二只召唤之手"),
        forbid=("随身 ×5",))
    ask(c, "two-requests-offline", "钥石交给谁？另外看化石片背包数量。", plan=("question_bundle", "compound"),
        parts=((KEYSTONE, "handoff"), (FOSSIL, "materials")), tools=(), offline=True,
        need=("第二只召唤之手", "随身 ×7"))

    c = create()
    f = c.fixture
    decision = "我该先推进天体英雄还是暗影女王？"
    for done in (False, True):
        f.CompleteShadow(done)
        expected = "暗影线已结算" if done else "化石碎片"
        ask(c, f"compare-boss-destinations-{done}", decision, plan=(None, "compare"),
            tools=("get_route_summary",) if analysis else (), need=("地表", expected))
    ask(c, "compare-plus-fight", decision + "顺便说说暗影女王怎么打。", plan=("question_bundle", "compound"),
        parts=(("routes", "compare"), (QUEEN, "guide")), tools=BUNDLE, need=("暗影线已结算", "藤蔓"),
        check=lambda r: bundle(r)[0]["routes"][1]["state"] == "complete")
    ask(c, "comparison-missing-permission", decision + "不要查月亮线的进度。顺便说说暗影女王怎么打。",
        plan=(QUEEN, "guide"), check=static, need=("藤蔓", "比较当前两条路线需要两条线的进度"),
        forbid=("暗影线已结算",))
    ask(c, "routes-individually", "月亮线和暗影线分别做到哪一步了？", plan=("question_bundle", "compound"),
        parts=(("query_" + LUNAR, "progress"), ("query_" + SHADOW, "progress")), tools=BUNDLE,
        need=("地表", "原版终局记录已确认"))

    c = create()
    ask(c, "partial-ambiguous", "蜂后怎么引出来？克劳斯怎么召唤？顺便查查我存档的裂隙。",
        plan=("question_bundle", "compound"), parts=(("boss_beequeen", "guide"), ("boss_klaus", "guide")), tools=BUNDLE,
        need=("巨大蜂巢", "赃物袋", "你想核实哪个"), forbid=("地表当前有活跃",))

    c = create()
    first, release = c.ask("钥石交给谁？化石片我包里有几块？", analysis=analysis, hold=True)
    assert "第二只召唤之手" in text(first)
    reads = [row["result"] for row in c.sent if row["kind"] == "tool_result"]
    tools = tuple(row["tool"] for row in c.received if row["kind"] == "tool_request")
    c.ask("蜂后怎么召唤？", analysis=analysis)
    current = text(c.unpack(c.fixture.notes.bridge))
    release()
    errors = [] if "巨大蜂巢" in current and text(c.unpack(c.fixture.notes.bridge)) == current else ["stale_overwrite"]
    rows.append({"case": "stale-compound", "entry": "analyze" if analysis else "ask", "plan": {},
                 "intent": "cancellation", "tools": tools, "facts": reads, "response": current, "mode": "offline",
                 "errors": errors})
    return rows


if __name__ == "__main__":
    raise SystemExit(main(run))
