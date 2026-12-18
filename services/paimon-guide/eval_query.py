"""Replay the Mod's complete named-query path through Lua and loopback HTTP."""

import argparse
from contextlib import ExitStack
import json
import re
from http.client import HTTPConnection
from pathlib import Path
import sys
from time import monotonic, sleep

from agent import Agent
from bridge import Bridge
from knowledge import Knowledge
from server import configure_chatgpt
from test_bridge import host_for


ROOT = Path(__file__).resolve().parents[2]
LUNAR, SHADOW = "journey_lunar", "journey_shadow"


class Client:
    def __init__(self, port, model):
        sys.path.insert(0, str(ROOT / ".tools/journey-lua"))
        from lupa.lua51 import LuaRuntime, lua_type
        self.lua = lua = LuaRuntime(unpack_returned_tuples=True)
        self.port, self.model, self.sent, self.received = port, model, [], []
        self.drafts, self.draft_ms = [], []

        def pack(value):
            if isinstance(value, dict):
                return lua.table_from({key: pack(item) for key, item in value.items()})
            if isinstance(value, list):
                return lua.table_from([pack(item) for item in value])
            return value

        def unpack(value):
            if lua_type(value) != "table":
                return value
            items = dict(value.items())
            if items and set(items) == set(range(1, len(items) + 1)):
                return [unpack(items[i]) for i in range(1, len(items) + 1)]
            return {key: unpack(item) for key, item in items.items()}

        self.unpack = unpack
        globals_ = lua.globals()
        globals_.read_module = lambda name: (ROOT / "mod/lumine/scripts" / (name + ".lua")).read_text(encoding="utf-8")
        globals_.json_encode = lambda value: json.dumps(unpack(value), ensure_ascii=False)
        globals_.json_decode = lambda value: pack(json.loads(value))
        modmain = (ROOT / "mod/lumine/modmain.lua").read_text(encoding="utf-8-sig")
        recipe = re.search(r'AddCharacterRecipe\("lumine_travel_multitool_refined", \{(.*?)\}, TECH\.SCIENCE_TWO,',
                           modmain, re.S)
        assert recipe, "Update the fixture technology if the registered recipe changes"
        ingredients = re.findall(r'Ingredient\("([^"]+)",\s*(\d+)', recipe[1])
        assert ingredients
        globals_.fixture_ingredients = pack([dict(type=item, amount=int(amount)) for item, amount in ingredients])
        lua.execute("""table.insert(package.loaders, 1, function(name) return assert(loadstring(read_module(name))) end)
                       package.loaded.json = {encode = json_encode, decode = json_decode}""")
        self.fixture = lua.execute((ROOT / "tests/paimon_query_fixture.lua").read_text(encoding="utf-8"))

    def exchange(self, url, callback, body, unavailable=False, hold=False, hold_answer=False):
        data = json.loads(body)
        self.sent.append(data)
        if unavailable:
            callback("", False, 0)
            return
        connection = HTTPConnection("127.0.0.1", self.port, timeout=12 if url.endswith(("/v4/prepare", "/v5/handbook")) else 3)
        try:
            connection.request("POST", "/" + url.split("/", 3)[-1], body=body.encode("utf-8"))
            response = connection.getresponse()
            payload = response.read().decode("utf-8")
            if response.status != 200:
                raise AssertionError(f"HTTP {response.status}: {payload}")
            reply = json.loads(payload)
            self.received.append(reply)
            if hold and data["kind"] == "tool_result" or hold_answer and reply.get("paragraphs"):
                return lambda: callback(payload, True, 200)
            callback(payload, True, 200)
            if reply["kind"] == "draft" and self.fixture.notes.bridge:
                self.drafts.append(self.unpack(self.fixture.notes.bridge))
                self.draft_ms.append(round((monotonic() - self.started) * 1000))
        finally:
            connection.close()

    def collect(self, **options):
        # A poll consumes one iteration to schedule and another to send. Leave
        # time for the actual Lua deadline even when a provider uses its full window.
        for _ in range(48):
            request = self.fixture.Next()
            if request:
                held = self.exchange(*request, **options)
                if held:
                    return held
            elif self.fixture.notes.bridge and self.fixture.notes.bridge.answer_status != "draft":
                return self.unpack(self.fixture.notes.bridge)
            elif self.fixture.advisor.bridge and self.fixture.advisor.bridge.job:
                if self.model:
                    sleep(.75)
                self.fixture.Tick()
            else:
                return None
        raise AssertionError("Lua query did not complete")

    def ask(self, question, analysis=True, **options):
        self.sent.clear()
        self.received.clear()
        self.drafts.clear()
        self.draft_ms.clear()
        self.started = monotonic()
        first = self.unpack(self.fixture.Call("analyze" if analysis else "ask", question))
        return first, self.collect(**options)


def text(reply):
    if reply.get("query_answer"):
        answer = reply["query_answer"]
        if answer.get("pages"):
            return " ".join(filter(None, [*(page["text"] for page in answer["pages"]), answer.get("clarify")]))
        return " ".join(filter(None, (answer["text"], answer.get("detail"), answer.get("clarify"))))
    return reply.get("fact", reply.get("text", ""))


def replay_case(agent, case):
    """Use the full Mod RPC for named questions in the existing quality suite."""
    with host_for(Bridge(agent.knowledge), agent) as port:
        client = Client(port, model=False)
        if case.name == "other-route-item":
            client.fixture.Call("preview", SHADOW)
        start = monotonic()
        first, final = client.ask(case.question)
        elapsed = round((monotonic() - start) * 1000)
        answer = final or first
        body = text(answer)
        client.fixture.Call("bridge_source")
        source = client.fixture.Source()
        facts = [request for request in client.sent if request["kind"] == "tool_result"]
        return dict(case=case.name, pass_=bool(final and not final.get("unavailable") and facts)
                    and all(expected in body for expected in case.expected)
                    and not any(forbidden in body for forbidden in case.forbidden)
                    and (case.source is None or source == case.source),
                    mode=answer.get("mode"), ms=elapsed, reads=["get_query_evidence"] if facts else [],
                    model_attempts=agent.diagnostics().get("model_attempts", 0), fallback=[], fact=body,
                    source=source, outcome="answer", error=None)


def verify(port, mode):
    client = Client(port, model=mode in {"chatgpt", "model-failure"})
    f = client.fixture

    def check(name, question, expected, *, analysis=True, source=None, forbid=(), unavailable=False):
        first, last = client.ask(question, analysis=analysis, unavailable=unavailable)
        actual = last or first
        for part in expected:
            assert part in text(actual), (name, part, actual)
        for part in forbid:
            assert part not in text(actual), (name, part, actual)
        assert f.advisor.goal == LUNAR, name
        reads = [m["result"] for m in client.sent if m["kind"] == "tool_result"]
        if source:
            f.Call("bridge_source")
            assert f.Source() == source, (name, f.Source())
        print(json.dumps(dict(case=name, pass_=True, mode=mode,
                              path=actual.get("mode", "offline"), text=text(actual)), ensure_ascii=False), flush=True)
        return reads

    conditions = ("洞穴暗影中庭", "八块化石碎片", "原版判定入夜", "普通暗影中庭")
    check("weaver-alias-from-lunar", "暗影编织者的召唤前置是什么", conditions,
          analysis=False, source="shadow/weaver")
    assert f.advisor.context == LUNAR
    check("weaver-official-from-lunar", "远古织影者的召唤前置是什么", conditions, source="shadow/weaver")
    check("weaver-english", "Ancient Fuelweaver requirements", conditions, source="shadow/weaver")
    check("bee-queen", "蜂后怎么召唤", ("锤子", "巨大蜂巢"), analysis=False, source="boss/beequeen")
    f.Call("preview", SHADOW)
    f.CompleteShadow(True)
    check("weaver-after-completion", "暗影主线的远古织影者怎么召唤", conditions, source="shadow/weaver")
    f.advisor.checkpoints[SHADOW] = None
    f.advisor.journey_cache = None
    check("named-item-only", "化石碎片我还差几块", ("化石碎片随身 ×5", "还差 3", "营地取回 ×3"),
          forbid=("远古钥匙",), analysis=False, source="shadow/weaver")
    f.bag.fossil_piece, f.counts.fossil_piece = 7, 1
    check("follow-up-after-withdrawal", "那还差几个", ("化石碎片随身 ×7", "还差 1", "营地取回 ×1"),
          forbid=("远古钥匙", "还差 3"), source="shadow/weaver")
    f.ElsewhereCamp(True)
    check("historical-and-declared-stock", "化石碎片还差多少",
          ("第3日历史 ×4", "自报 ×9", "还差 1"), forbid=("取回 ×4", "取回 ×9"))
    f.ElsewhereCamp(False)
    check("foreign-route-item", "营地启迪碎片有多少", ("启迪碎片随身 ×0", "营地 ×1", "地表核实"),
          forbid=("绝望石",), source="lunar/rift")
    check("handoff", "钥石交给谁", ("修复后的远古大门", "第二只召唤之手"),
          analysis=False, source="shadow/ritual")
    check("recipe", "精制旅人折叠工具的制作条件", ("炼金引擎", "当前可以"), analysis=False)
    reads = check("installed-key", "远古织影者准备好了吗", ("钥匙已插入", "正确骨架待核实"),
                  forbid=("随身缺远古钥匙", "已满足召唤条件"))
    assert all(row["item"] != "atrium_key" for row in reads[0]["materials"])
    check("installed-key-item", "远古钥匙还差几个", ("无需再找一把",), analysis=False)
    f.Mound(True)
    check("ready-at-night", "织影者准备好了吗？远古织影者", ("已满足召唤条件",),
          forbid=("随身缺远古钥匙",))
    f.Night(False)
    check("daylight-block", "远古织影者现在可召唤吗", ("等到夜间",), forbid=("已满足召唤条件",))
    f.Night(None)
    f.gate.blocked = True
    check("unknown-night-and-blocked-gate", "远古织影者可以召唤吗",
          ("钥匙已插入", "夜间判定待核实", "大门当前不可召唤"), forbid=("已满足召唤条件",))
    f.gate.blocked = False
    f.Night(True)
    f.Mound(True, 2)
    check("wrong-skeleton", "远古织影者的骨架准备好没有", ("附近骨架形态不对",), forbid=("已满足召唤条件",))
    f.gate.removed = True
    check("cave-unverified-gate", "远古织影者现在可以召唤吗", ("大门及插钥匙状态待核实",),
          forbid=("已满足召唤条件", "随身缺远古钥匙"))
    f.gate.removed = False
    f.Cave(False)
    check("surface-gate-unknown", "远古织影者的门现在能召唤吗", ("地表无法核实洞穴大门",),
          forbid=("钥匙已插入", "已满足召唤条件"))
    check("explicit-route-evidence", "月亮主线下一步", ("备船", "月岛"), source="lunar/find_island")
    f.Cave(True)
    check("bridge-unavailable", "远古织影者怎么召唤", conditions,
          source="shadow/weaver", unavailable=True)

    f.Mound(False)
    first, held = client.ask("化石碎片还差几块", analysis=False, hold=True)
    assert "还差 1" in text(first)
    client.ask("蜂后怎么召唤", analysis=False)
    held()
    assert "巨大蜂巢" in text(client.unpack(f.notes.bridge))
    print(json.dumps(dict(case="stale-reply", pass_=True, mode=mode), ensure_ascii=False), flush=True)
    first, held = client.ask("化石碎片还差几块", analysis=False, hold=True)
    assert "还差 1" in text(first)
    f.bag.fossil_piece = 6
    held()
    assert "还差 2" in text(client.unpack(f.notes.bridge))
    assert f.notes.bridge.unavailable
    print(json.dumps(dict(case="changed-facts-rechecked", pass_=True, mode=mode), ensure_ascii=False), flush=True)
    # A material question without a named target uses the current route and keeps
    # its required read even if the configured model is unavailable.
    f.advisor.journey_cache = None
    f.CompleteShadow(False)
    f.Cave(True)
    f.gate.components.pickable.caninteractwith = True
    f.Call("preview", SHADOW)
    f.advisor.query_memory = None
    f.bag.fossil_piece = 4
    if mode in {"model-failure", "chatgpt"}:
        first, last = client.ask("我身上还缺什么材料", analysis=True)
        assert last["mode"] == "rule_analysis", last
        reads = [row["result"] for row in client.sent if row["kind"] == "tool_result"]
        assert len(reads) == 2 and reads[1].get("materials"), reads
        assert "化石碎片" in text(last), last
        print(json.dumps(dict(case="generic-model-inventory", pass_=True, mode=mode,
                              path=last["mode"], text=text(last)), ensure_ascii=False))
    f.Offline()
    check("offline-installed-key", "远古钥匙还差多少", ("无需再找一把",), analysis=False)
    f.Call("close")
    f.Call("open")
    check("closed-window-forgets-object", "那还差几个", ("要核对哪件物品",), analysis=False)
    check("unregistered-inventory-subject", "我背包有几块石头", ("要核对哪件物品",),
          forbid=("绝望石", "启迪碎片随身"), analysis=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chatgpt", action="store_true", help="Use the already authorized ChatGPT plan")
    parser.add_argument("--chatgpt-model", default=None)
    parser.add_argument("--model-failure", action="store_true", help="Exercise provider failure and Lua fallback")
    args = parser.parse_args()
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        provider, mode = None, "rules"
        if args.chatgpt or args.model_failure:
            from graph_runtime import GraphProvider
            if args.chatgpt:
                model = configure_chatgpt(stack, argparse.Namespace(login=False, logout=False, list_models=False,
                                                                    chatgpt_model=args.chatgpt_model))
                mode = "chatgpt"
            else:
                class Offline:
                    def invoke(self, _):
                        raise ConnectionError("simulated provider outage")
                model, mode = Offline(), "model-failure"
            provider = GraphProvider(knowledge, model=model)
        agent = Agent(knowledge, provider=provider)
        if agent.executor:
            stack.callback(agent.executor.shutdown, cancel_futures=True)
        port = stack.enter_context(host_for(Bridge(knowledge), agent))
        verify(port, mode)
        print(json.dumps(dict(mode=mode, metrics=agent.diagnostics())))


if __name__ == "__main__":
    main()
