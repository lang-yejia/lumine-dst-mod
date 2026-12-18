import json
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from agent import Agent
from bridge import Bridge, BridgeError, MAX_BYTES, MAX_JOBS
from knowledge import Knowledge
from server import GuideService, Handler


ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def host_for(bridge, agent=None, preparation=None, handbook=None):
    handler = Handler(GuideService(), bridge, agent, preparation=preparation, handbook=handbook)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as host:
        thread = Thread(target=host.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        try:
            yield host.server_port
        finally:
            host.shutdown()
            thread.join()


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.knowledge = Knowledge()

    @classmethod
    def tearDownClass(cls):
        cls.knowledge.connection.close()

    def setUp(self):
        self.now = 0
        self.bridge = Bridge(self.knowledge, lambda: self.now)

    def test_boss_world_rejects_cave_live_values_and_misplaced_history(self):
        boss = "boss_mutateddeerclops"
        reference = {"source_id": "boss/mutateddeerclops", "jump": {"kind": "boss", "id": "mutateddeerclops"}}
        history = {"scope": "surface", "day": 6, "shard": "1", "active": "yes"}
        for live in (
            {"scope": "cave", "enabled": "yes", "active": "yes", "mutation": "yes"},
            {"scope": "surface", "enabled": "yes", "active": "no", "mutation": "yes", "history": history},
            {"scope": "cave", "enabled": "unknown", "active": "unknown", "mutation": "unknown",
             "history": {**history, "scope": "cave"}},
        ):
            with self.subTest(live=live), self.assertRaises(BridgeError):
                self.bridge.validate_tool_result("get_query_evidence",
                                                 {"goal": boss, "reference": reference, "boss_world": live}, boss)

    def test_named_query_checks_that_its_payload_matches_the_intent(self):
        boss = "boss_mutateddeerclops"
        reference = {"source_id": "boss/mutateddeerclops", "jump": {"kind": "boss", "id": "mutateddeerclops"}}
        guide = {"goal": boss, "reference": reference, "intent": "guide"}
        live = {"scope": "surface", "enabled": "yes", "active": "yes", "mutation": "no"}
        self.bridge.validate_tool_result("get_query_evidence", guide, boss)
        self.bridge.validate_tool_result("get_query_evidence", {**guide, "intent": "world", "boss_world": live}, boss)
        for evidence in ({**guide, "intent": "world"}, {**guide, "boss_world": live}, {**guide, "intent": "materials"}):
            with self.subTest(evidence=evidence), self.assertRaises(BridgeError):
                self.bridge.validate_tool_result("get_query_evidence", evidence, boss)

    def test_scoped_route_intent_is_available_only_for_registered_routes(self):
        self.bridge.validate(self.message("start", route_intent="materials"))
        with self.assertRaisesRegex(BridgeError, "invalid_route_intent"):
            self.bridge.validate(self.message("start", route_intent="materials", goal="boss_shrouden"))
        with self.assertRaisesRegex(BridgeError, "invalid_route_intent"):
            self.bridge.validate(self.message("start", route_intent="write"))

    def test_compound_read_validates_each_registered_scope(self):
        goal = self.knowledge.bundle_goal
        tool = "get_question_evidence"
        guide = {"goal": "boss_beequeen", "intent": "guide",
                 "reference": {"source_id": "boss/beequeen", "jump": {"kind": "boss", "id": "beequeen"}}}
        handoff = {"goal": "item_vault_key", "intent": "handoff",
                   "reference": {"source_id": "shadow/ritual", "jump": {"kind": "shadow", "id": "ritual"}}}
        evidence = {"goal": goal, "parts": [guide, handoff]}
        self.assertEqual(self.bridge.select_tool(self.message("start", goal=goal)), tool)
        self.bridge.validate_tool_result(tool, evidence, goal)
        for parts in ([], [guide, handoff] * 2, [evidence], [guide, {**handoff, "intent": "materials"}],
                      [guide, {**handoff, "reference": guide["reference"]}]):
            with self.subTest(parts=parts), self.assertRaises(BridgeError):
                self.bridge.validate_tool_result(tool, {"goal": goal, "parts": parts}, goal)

    def message(self, kind, **fields):
        value = {"protocol_version": 2, "mod_version": self.knowledge.mod_version,
                 "content_rev": self.knowledge.revision, "scope": {"load": "test", "shard": "1", "window": 1},
                 "request_id": "q1", "fact_rev": 3, "kind": kind}
        if kind == "start":
            value.update(question="暗影憎恶什么时候踩眼睛", goal="journey_shadow")
        value.update(fields)
        return value

    def test_source_ids_and_chinese_alias_recall(self):
        gold = {
            "战争瓦气人怎么打": "boss/wagboss_robot",
            "暗影憎恶什么时候踩眼睛": "boss/shrouden",
            "暗影中庭要几个化石": "shadow/weaver",
            "怎么获得钥石": "shadow/sanctum_key",
            "远古钥匙": "shadow/key",
            "如何打开月亮裂隙": "lunar/rift",
            "gestalt_cage": "lunar/cages",
            "巨鹿眼球": "boss/deerclops",
            "lunar/revenant": "lunar/revenant",
        }
        for query, expected in gold.items():
            with self.subTest(query=query):
                self.assertIn(expected, [row["id"] for row in self.knowledge.search(query)])
        self.assertFalse(self.knowledge.search("unknownzzzzz"))
        self.assertEqual(self.knowledge.search("lunar/revenant")[0]["id"], "lunar/revenant")

    def test_knowledge_rejects_content_with_the_wrong_hash(self):
        original = Path(__file__).with_name("knowledge.json")
        data = json.loads(original.read_text(encoding="utf-8"))
        data["documents"][0]["title"] = "发生变更"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "handbook revision"):
                Knowledge(path)

    def test_static_lookup_replays_citations_and_does_not_request_game_data(self):
        self.assertEqual(self.bridge.exchange(self.message("start"))["kind"], "pending")
        answer = self.bridge.exchange(self.message("poll"))
        self.assertEqual(answer["kind"], "answer")
        self.assertEqual(answer["references"][0]["source_id"], "boss/shrouden")
        self.assertEqual(self.bridge.exchange(self.message("poll")), answer)
        self.assertEqual(answer["fact"], "")

    def test_each_live_tool_has_a_scoped_round_trip(self):
        goal = "journey_shadow"
        row = {"item": "vault_key", "name": "钥石", "required": 1, "carried": 0,
               "equipped": 0, "camp": 0, "declared": 1}
        progress = {"goal": goal, "title": "踩下眼睛", "step": "journey", "confirmed": False,
                    "guide_source": "shadow/abomination"}
        cases = (
            ("我下一步做什么", goal, "get_progress", progress, "踩下眼睛"),
            ("营地有哪些材料", goal, "get_inventory", {"goal": goal, "materials": [row]}, "自报1"),
            ("要满足什么前置", goal, "get_preconditions", {"goal": goal, "progress": progress}, "踩下眼睛"),
            ("精制折叠工具的配方", "upgrade", "get_recipe_path", {
                "goal": "upgrade", "step": "ready", "station": "炼金引擎", "materials": [row],
                "parents": ["lumine_travel_multitool"], "recipe": "lumine_travel_multitool_refined"}, "现在可以制作"),
        )
        for index, (question, goal, name, result, expected) in enumerate(cases):
            with self.subTest(tool=name):
                request_id = f"q{index}"
                self.bridge.exchange(self.message("start", request_id=request_id, goal=goal, question=question))
                call = self.bridge.exchange(self.message("poll", request_id=request_id))
                self.assertEqual((call["tool"], call["args"]), (name, {"goal": goal}))
                submission = self.message("tool_result", request_id=request_id, call_id=call["call_id"], result=result)
                answer = self.bridge.exchange(submission)
                self.assertIn(expected, answer["fact"])
                self.assertEqual(self.bridge.exchange(submission), answer)
                if name == "get_progress":
                    self.assertEqual(answer["references"][0]["source_id"], "shadow/abomination")

    def test_rejects_version_scope_and_unknown_writes(self):
        for payload in (self.message("start", protocol_version=99), self.message("start", content_rev="wrong"),
                        self.message("start", goal={"unknown": True}),
                        self.message("start", scope={"load": "scope", "shard": "1", "window": 1, "userid": "test"}),
                        {**self.message("start"), "kind": "give_item"}):
            with self.subTest(payload=payload), self.assertRaises(BridgeError):
                self.bridge.exchange(payload)
        self.bridge.exchange(self.message("start", question="现在的进度"))
        call = self.bridge.exchange(self.message("poll"))
        mismatched = {"goal": "journey_lunar", "title": "测试", "step": "journey", "confirmed": False}
        for result in (mismatched, {**mismatched, "goal": "journey_shadow", "inventory": []}):
            with self.assertRaisesRegex(BridgeError, "invalid_tool_result"):
                self.bridge.exchange(self.message("tool_result", call_id=call["call_id"], result=result))
        with self.assertRaisesRegex(BridgeError, "stale_facts"):
            self.bridge.exchange(self.message("poll", fact_rev=4))

    def test_pending_conflicts_cancel_expiry_and_restart(self):
        start = self.message("start")
        self.assertEqual(self.bridge.exchange(start), self.bridge.exchange(start))
        with self.assertRaisesRegex(BridgeError, "duplicate_conflict"):
            self.bridge.exchange(self.message("start", question="另一题"))
        with self.assertRaisesRegex(BridgeError, "busy"):
            self.bridge.exchange(self.message("start", request_id="q2"))
        self.assertEqual(self.bridge.exchange(self.message("cancel"))["code"], "cancelled")
        self.assertEqual(self.bridge.exchange(self.message("poll"))["code"], "cancelled")
        self.bridge.exchange(self.message("cancel", request_id="cancelled-before-start"))
        late_start = self.bridge.exchange(self.message("start", request_id="cancelled-before-start"))
        self.assertEqual(late_start["code"], "cancelled")
        self.bridge.exchange(self.message("start", request_id="q2"))
        self.now = 15
        with self.assertRaisesRegex(BridgeError, "expired"):
            self.bridge.exchange(self.message("poll", request_id="q2"))
        restarted = Bridge(self.knowledge)
        with self.assertRaisesRegex(BridgeError, "expired"):
            restarted.exchange(self.message("poll", request_id="q2"))
        restarted.exchange(self.message("start", request_id="q3"))
        self.assertEqual(restarted.exchange(self.message("poll", request_id="q3"))["kind"], "answer")

    def test_global_work_limit(self):
        for window in range(MAX_JOBS):
            self.bridge.exchange(self.message("start", scope={"load": "capped", "shard": "1", "window": window}))
        with self.assertRaisesRegex(BridgeError, "busy"):
            self.bridge.exchange(self.message("start"))

    def test_http_v2_and_origin_framing_validation(self):
        body = json.dumps(self.message("start")).encode()
        with host_for(self.bridge) as port:
            def post(payload, headers=None, path="/v2/exchange"):
                client = HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    client.request("POST", path, body=payload, headers=headers or {})
                    response = client.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    client.close()

            self.assertEqual(post(body, {"Content-Type": "application/x-www-form-urlencoded"})[0], 200)
            self.assertEqual(post(json.dumps(self.message("poll")).encode())[1]["kind"], "answer")
            self.assertEqual(post(b"", {"Origin": "http://localhost:1111"})[0], 403)
            self.assertEqual(post(b"", {"Host": "example.invalid"})[0], 403)
            self.assertEqual(post(b"", {"Content-Type": "application/octet-stream"})[0], 415)
            self.assertEqual(post(b"", {"Content-Length": str(MAX_BYTES + 1)})[0], 413)
            self.assertEqual(post(b'{"kind":1,"kind":2}')[1]["error"], "duplicate_field")
            self.assertEqual(post(b"{broken")[0], 400)
            self.assertEqual(post(body, path="/v2/exchange?anything=1")[0], 404)

    def test_lua_client_round_trips_over_real_loopback_http(self):
        for version, recipe in ((2, False), (3, False), (2, True), (3, True)):
            with self.subTest(version=version, recipe=recipe):
                self.exercise_lua_client(version, recipe)

    def exercise_lua_client(self, version, recipe):
        sys.path.insert(0, str(ROOT / ".tools/journey-lua"))
        try:
            from lupa.lua51 import LuaRuntime, lua_type
        except ImportError:
            self.skipTest("Install the project Lua test dependency for this integration check")
        lua = LuaRuntime()
        pending = []

        def unpack(value):
            if lua_type(value) != "table":
                return value
            data = dict(value.items())
            if data and set(data) == set(range(1, len(data) + 1)):
                return [unpack(data[index]) for index in range(1, len(data) + 1)]
            return {key: unpack(item) for key, item in data.items()}

        def pack(value):
            if isinstance(value, dict):
                return lua.table_from({key: pack(item) for key, item in value.items()})
            if isinstance(value, list):
                return lua.table_from([pack(item) for item in value])
            return value

        lua.globals().read_module = lambda name: (ROOT / "mod/lumine/scripts" / f"{name}.lua").read_text(encoding="utf-8")
        lua.globals().query_mock = lambda body, callback, protocol: pending.append((body, callback, protocol))
        lua.globals().encode_mock = lambda value: json.dumps(unpack(value), ensure_ascii=False)
        lua.globals().decode_mock = lambda body: pack(json.loads(body))
        lua.globals().want_analysis = version == 3
        lua.globals().test_recipe = recipe
        lua.execute("""
            table.insert(package.loaders, 1, function(name) return assert(loadstring(read_module(name))) end)
            clock = 0
            local view = {id = 'journey_shadow', title = '暗影憎恶', step = 'journey', revision = 7,
                guide_kind = 'shadow', guide = 'abomination', facts = {ingredients = {}},
                journey = {title = '踩下眼睛', text = '完成原版战斗收尾。'}}
            if test_recipe then
                view = {id = 'upgrade', title = '工具升级', step = 'equipped', revision = 7, hint_item = 'goldenaxe',
                    facts = {name = '测试配方', recipe = 'lumine_travel_multitool_refined', ingredients = {
                        {id = 'goldenaxe', name = '黄金斧', required = 3, usable = 1, carried = 0,
                            held = 1, camp = 2, camp_fetch = 1},
                    }}}
            end
            client = require('paimon/bridge').New({
                query = query_mock, clock = function() return clock end,
                json = {encode = encode_mock, decode = decode_mock},
                current = function() return view end,
                resolve = function(reference)
                    if reference.source_id == 'shadow/abomination' then return {title = '暗影憎恶战斗', body = '手册说明'} end
                end,
                publish = function(reply) answer = reply end,
            })
            client:Start({load = test_recipe and 'lua-recipe' or 'lua-qa', shard = '2', window = 1}, 7, view.id,
                test_recipe and '精制折叠工具的配方' or '下一步',
                want_analysis and {compare = false} or nil)
        """)
        with host_for(self.bridge, Agent(self.knowledge)) as port:
            def exchange(expected_kind):
                body, callback, protocol = pending.pop(0)
                self.assertEqual(protocol, version)
                self.assertEqual(json.loads(body)["kind"], expected_kind)
                connection = HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    connection.request("POST", f"/v{protocol}/exchange", body=body.encode("utf-8"))
                    response = connection.getresponse()
                    self.assertEqual(response.status, 200)
                    callback(response.read().decode("utf-8"), True, response.status)
                finally:
                    connection.close()

            exchange("start")
            lua.execute("clock = 1; client:Tick()")
            exchange("poll")
            exchange("tool_result")
            if version == 3 and not recipe:
                exchange("tool_result")
        if recipe:
            self.assertIn("黄金斧 ×1 卸回背包，再从营地取回黄金斧 ×1", lua.globals().answer.fact)
            self.assertNotIn("补齐", lua.globals().answer.fact)
        else:
            self.assertIn("踩下眼睛", lua.globals().answer.fact)
            self.assertEqual(lua.globals().answer.source, "暗影憎恶战斗")
        self.assertFalse(pending)
