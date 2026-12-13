import unittest

from agent import Agent, ScriptedProvider
from bridge import BridgeError
from knowledge import Knowledge


LUNAR, SHADOW = "journey_lunar", "journey_shadow"


class AnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.knowledge = Knowledge()

    @classmethod
    def tearDownClass(cls):
        cls.knowledge.connection.close()

    def setUp(self):
        self.now = 0
        self.agent = Agent(self.knowledge, lambda: self.now)
        self.number = 0
        self.goal = SHADOW

    def request(self, kind, **overrides):
        body = {"protocol_version": 3, "mod_version": self.knowledge.mod_version,
                "content_rev": self.knowledge.revision, "scope": {"load": "analysis", "shard": "2", "window": 1},
                "request_id": f"q{self.number}", "fact_rev": 3, "kind": kind}
        if kind == "start":
            body.update(goal=self.goal, question="下一步", compare=False, previous_topic="")
        body.update(overrides)
        return self.agent.exchange(body)

    def start(self, tool, **fields):
        self.number += 1
        self.assertEqual(self.request("start", **fields)["kind"], "pending")
        first = self.request("poll")
        self.assertEqual(first["tool"], tool)
        self.assertEqual(self.request("poll"), first)
        return first

    def feed(self, call, result, **fields):
        return self.request("tool_result", call_id=call["call_id"], result=result, observed_rev=fields.pop("rev", 3), **fields)

    def progress(self, **fields):
        return {"goal": self.goal, "title": "准备远古大门", "step": "journey",
                "confirmed": False, "guide_source": "shadow/repair", **fields}

    def test_scripted_planning_uses_live_state_to_decide_the_second_read(self):
        cases = (
            ("下一步", "", False, "journey", "get_preconditions"),
            ("我还缺什么", "", False, "journey", "get_inventory"),
            ("然后呢", "materials", False, "journey", "get_inventory"),
            ("然后呢", "", False, "journey", "get_preconditions"),
            ("为什么要启动仪式", "", False, "journey", None),
            ("然后呢", "materials", True, "complete", None),
            ("还缺什么", "", True, "complete", None),
            ("查攻略", "", False, "retrieve_camp", "get_inventory"),
            ("查攻略", "", False, "ready", None),
            ("下一步", "", True, "journey", None),
        )
        for question, previous, confirmed, step, second in cases:
            with self.subTest(question=question, previous=previous, confirmed=confirmed, step=step):
                call = self.start("get_progress", question=question, previous_topic=previous)
                result = self.progress()
                result.update(confirmed=confirmed, step=step)
                response = self.feed(call, result)
                if second:
                    self.assertEqual(response["tool"], second)
                    self.assertEqual(response["call_id"], "read-2")
                    facts = {"goal": self.goal}
                    if second == "get_preconditions":
                        facts["progress"] = result
                    response = self.feed(response, facts)
                self.assertEqual(response["kind"], "answer")
                self.assertEqual(response["used_calls"], ["read-1", "read-2"] if second else ["read-1"])

    def test_verified_route_intent_controls_the_required_read(self):
        for intent, tool in (("progress", "get_preconditions"), ("materials", "get_inventory")):
            # The text alone would suggest a static guide. Lua already bound this
            # question to a route and supplied its evidence intent.
            first = self.start("get_progress", question="怎么打", route_intent=intent)
            progress = self.progress()
            second = self.feed(first, progress)
            self.assertEqual(second["tool"], tool)
            data = {"goal": self.goal}
            if tool == "get_preconditions":
                data["progress"] = progress
            reply = self.feed(second, data)
            self.assertEqual(reply["topic"], intent)
            self.assertEqual(reply["used_calls"], ["read-1", "read-2"])
            self.assertEqual(reply["references"][0]["source_id"], "shadow/repair")
            self.assertNotIn("track_goal", reply)

    def test_material_evidence_cases(self):
        cases = (
            ({"camp": 2}, "从营地取回", "answer"),
            ({"camp": 1}, "再补齐", "answer"),
            ({"camp": 0}, "先补齐", "answer"),
            ({}, "先核实营地", "insufficient_evidence"),
            ({"declared": 8}, "登记的数量为自报", "insufficient_evidence"),
            ({"last_seen": 8, "last_day": 9}, "上次营地记录只供参考", "insufficient_evidence"),
            ({"equipped": 2}, "卸回背包", "answer"),
            ({"equipped": 1, "camp": 1}, "卸回背包，再从营地取回钥石 ×1", "answer"),
            ({"carried": 2}, "准备远古大门", "answer"),
        )
        for override, expected, outcome in cases:
            with self.subTest(override=override):
                first = self.start("get_progress", question="背包还缺什么")
                second = self.feed(first, self.progress())
                row = {"item": "vault_key", "name": "钥石", "required": 2, "carried": 0, "equipped": 0} | override
                payload = {"goal": self.goal, "materials": [row]}
                answer = self.feed(second, payload, rev=4)
                self.assertIn(expected, answer["fact"])
                self.assertEqual(answer["outcome"], outcome)
                self.assertEqual(self.feed(second, payload, rev=4), answer)

    def test_recipe_completion_possession_and_readiness_override_ingredient_counts(self):
        self.goal = "upgrade"
        for step, expected in (("complete", "制作目标已完成"), ("owned", "已持有"), ("ready", "现在可以制作"),
                               ("technology", "先到炼金引擎旁")):
            with self.subTest(step=step):
                first = self.start("get_recipe_path", question="精制折叠工具的配方")
                result = {"goal": "upgrade", "step": step, "station": "炼金引擎",
                          "recipe_action": {"step": step, "name": "精制旅人折叠工具", "station": "炼金引擎"},
                          "materials": [{"item": "goldenaxe", "name": "黄金斧", "required": 2,
                                         "carried": 0, "equipped": 0, "camp": 0}]}
                answer = self.feed(first, result)
                self.assertIn(expected, answer["fact"])
                self.assertNotIn("补齐", answer["fact"])
                self.assertNotIn("还差", answer["fact"])

    def test_recipe_uses_native_selected_item_and_non_overlapping_stock(self):
        self.goal = "upgrade"
        first = self.start("get_recipe_path", question="精制旅人折叠工具配方")
        rows = [
            {"item": "marble", "name": "大理石", "required": 1, "carried": 0, "equipped": 0},
            {"item": "goldenaxe", "name": "黄金斧", "required": 3, "carried": 0, "equipped": 1, "camp": 2,
             "need": {"missing": 2, "unequip": 1, "fetch": 1, "remaining": 0, "camp_known": True}},
        ]
        answer = self.feed(first, {"goal": self.goal, "step": "equipped", "materials": rows,
                                  "recipe_action": {"step": "equipped", "item": "goldenaxe"}})
        self.assertIn("黄金斧 ×1 卸回背包，再从营地取回黄金斧 ×1", answer["fact"])
        self.assertNotIn("大理石", answer["fact"])
        self.assertNotIn("补齐", answer["fact"])

    def test_inventory_followup_on_owned_recipe_stops_after_progress(self):
        self.goal = "upgrade"
        first = self.start("get_progress", question="身上还缺什么")
        answer = self.feed(first, self.progress(step="owned"))
        self.assertEqual(answer["fact"], "已持有成品。")
        self.assertEqual(answer["used_calls"], ["read-1"])

    def test_comparison_projects_both_states_and_only_proposes_a_live_alternative(self):
        cases = (
            ("complete", "active", "暗影线已结算", LUNAR),
            ("complete", "complete", "两条主线均已结算", None),
            ("complete", "remote", "需到地表核实", None),
            ("remote", "active", "需到洞穴核实", None),
            ("remote", "remote", "需到洞穴核实", None),
            ("aftermath", "remote", "天体后裔前置", None),
        )
        for home, other, expected, target in cases:
            with self.subTest(home=home, other=other):
                first = self.start("get_route_summary", compare=True, question="两条线先做哪个")
                answer = self.feed(first, {"routes": [
                    {"goal": LUNAR, "state": other, "title": "瓦器人"},
                    {"goal": SHADOW, "state": home, "title": "天体后裔前置"},
                ]})
                self.assertEqual(answer["kind"], "answer")
                self.assertEqual(answer.get("track_goal"), target)
                self.assertIn(expected, answer["fact"])
        first = self.start("get_route_summary", compare=True, question="我手里的材料能推进哪条线，今天先做哪一件事")
        lunar = {"goal": LUNAR, "state": "active", "title": "开启月亮裂隙", "guide_source": "lunar/rift",
                 "materials": [{"item": "alterguardianhatshard", "name": "启迪碎片", "required": 1,
                                "carried": 1, "equipped": 0}]}
        shadow = {"goal": SHADOW, "state": "active", "title": "修复大门",
                  "materials": [{"item": "dreadstone", "name": "绝望石", "required": 5, "carried": 2, "equipped": 0}]}
        with self.assertRaisesRegex(BridgeError, "invalid_routes"):
            self.feed(first, {"routes": [dict(lunar, state="remote"), shadow]})
        answer = self.feed(first, {"routes": [lunar, shadow]})
        self.assertTrue(answer["fact"].startswith("先推进月亮线：开启月亮裂隙"))
        self.assertIn("暗影线随身缺绝望石 ×3", answer["fact"])
        self.assertEqual(answer["references"][0]["source_id"], "lunar/rift")
        self.assertNotIn("track_goal", answer)

    def test_comparison_uses_local_preparation_without_treating_remote_as_verified(self):
        first = self.start("get_route_summary", compare=True, question="今天不回地表，两条主线能准备什么")
        lunar = {"goal": LUNAR, "state": "remote", "title": "在档案馆准备星象探测仪",
                 "guide_source": "lunar/detector", "preparation": "detector_cave"}
        shadow = {"goal": SHADOW, "state": "active", "title": "找到档案与暗影中庭"}
        with self.assertRaisesRegex(BridgeError, "invalid_routes"):
            self.feed(first, {"routes": [dict(lunar, preparation="shadowheart_surface"), shadow]})
        answer = self.feed(first, {"routes": [lunar, shadow]})
        self.assertTrue(answer["fact"].startswith("先在档案馆准备星象探测仪。月亮线需到地表核实。"))
        self.assertEqual(answer["references"][0]["source_id"], "lunar/detector")
        self.assertNotIn("track_goal", answer)

    def test_invalid_calls_replays_scope_expiry_and_cancel(self):
        first = self.start("get_progress")
        with self.assertRaisesRegex(BridgeError, "unexpected_tool_result"):
            self.feed({"call_id": "read-2"}, self.progress())
        with self.assertRaisesRegex(BridgeError, "invalid_fact_revision"):
            self.feed(first, self.progress(), rev=2)
        with self.assertRaisesRegex(BridgeError, "invalid_tool_result"):
            self.feed(first, self.progress(shell="do something"))
        with self.assertRaisesRegex(BridgeError, "unknown_or_expired"):
            self.request("poll", scope={"load": "analysis", "shard": "1", "window": 1})
        with self.assertRaisesRegex(BridgeError, "stale_facts"):
            self.request("poll", fact_rev=7)
        second = self.feed(first, self.progress())
        self.assertEqual(self.feed(first, self.progress()), second)
        with self.assertRaisesRegex(BridgeError, "duplicate_conflict"):
            self.feed(first, self.progress(), rev=5)
        self.assertEqual(self.request("cancel")["code"], "cancelled")
        self.assertEqual(self.feed(second, {})["code"], "cancelled")
        self.assertEqual(self.agent.diagnostics(), {"started": 1, "tool_reads": 1, "cancelled": 1})
        self.number += 1
        self.request("cancel")
        self.assertEqual(self.request("start")["code"], "cancelled")
        self.now = 13
        with self.assertRaisesRegex(BridgeError, "unknown_or_expired"):
            self.request("poll")
        self.agent = Agent(self.knowledge, lambda: self.now)
        with self.assertRaisesRegex(BridgeError, "unknown_or_expired"):
            self.request("poll")
        first = self.start("get_progress", question="为什么")
        self.assertEqual(self.feed(first, self.progress())["kind"], "answer")

    def test_out_of_scope_provider_requests_are_rejected(self):
        for tool in ("write_save", "get_recipe_path", "get_route_summary", "search_guide"):
            with self.subTest(tool=tool):
                class Provider(ScriptedProvider):
                    def next_tool(self, topic, observed, goal):
                        return tool
                self.agent = Agent(self.knowledge, provider=Provider())
                self.request("start")
                self.assertEqual(self.request("poll")["code"], "tool_scope_or_budget")

    def test_old_day_and_guide_reference_remain_qualified(self):
        first = self.start("get_progress", question="下一步")
        result = self.progress(route_state="remote", previous_day=12)
        second = self.feed(first, result)
        answer = self.feed(second, {"goal": SHADOW, "progress": result})
        self.assertIn("历史进度", answer["fact"])
        self.assertEqual(answer["outcome"], "insufficient_evidence")
        self.assertEqual(answer["references"][0]["source_id"], "shadow/repair")
