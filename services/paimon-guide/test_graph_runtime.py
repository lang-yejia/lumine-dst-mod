import time
import unittest
import json
import os
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

from agent import Agent, Decision
from eval_agent import challenge_cases, model_summary, replay, run_cases, stability_summary
from graph_runtime import GraphProvider
from intent_plan import validate_plan
from knowledge import Knowledge


class FakeResponse:
    def __init__(self, content):
        self.content = content


class FakeModel:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        return FakeResponse(self.content)


class GraphRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.knowledge = Knowledge()

    @classmethod
    def tearDownClass(cls):
        cls.knowledge.connection.close()

    def make_provider(self, content):
        try:
            return GraphProvider(self.knowledge, FakeModel(content))
        except RuntimeError as error:
            if "requirements-model.txt" in str(error):
                self.skipTest(str(error))
            raise

    def start(self):
        return {"protocol_version": 3, "mod_version": self.knowledge.mod_version,
                "content_rev": self.knowledge.revision, "scope": {"load": "graph", "shard": "1", "window": 1},
                "request_id": "q1", "fact_rev": 3, "kind": "start", "question": "我还缺什么材料",
                "goal": "journey_shadow", "compare": False, "previous_topic": ""}

    def exchange(self, agent, start, kind, **fields):
        base = {key: value for key, value in start.items()
                if key not in {"question", "goal", "compare", "previous_topic", "ai_context", "ai_previous", "ai_followup"}}
        return agent.exchange({**base, "kind": kind, **fields})

    def poll(self, agent, start):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            result = self.exchange(agent, start, "poll")
            if result["kind"] != "pending":
                return result
            time.sleep(.01)
        self.fail("planner did not deliver a result")

    def test_graph_uses_model_for_second_read_and_falls_back_on_invalid_output(self):
        start = self.start()
        progress = {"goal": "journey_shadow", "title": "修复大门", "step": "journey", "confirmed": False}
        provider = self.make_provider('{"tool":"get_inventory"}')
        self.assertEqual(provider.plan(start, "materials", [], set()), Decision("get_progress"))
        self.assertEqual(provider.plan(start, "materials", [progress], {"get_progress"}),
                         Decision("get_inventory", "model_analysis"))
        self.assertEqual(len(provider.model.calls), 1)
        provider.model.content = '{"tool":"delete_save"}'
        self.assertEqual(provider.plan(start, "materials", [progress], {"get_progress"}),
                         Decision("get_inventory", "rule_fallback", "invalid_model_output"))
        provider.model.content = '{"tool":"finish"}'
        self.assertEqual(provider.plan(start, "materials", [progress], {"get_progress"}),
                         Decision(None, "model_analysis"))

    def test_ai_binds_model_plan_before_first_read(self):
        provider = self.make_provider('{"reads":[{"tool":"world","target":"boss_mutatedbearger","view":"where"}]}')
        agent = Agent(self.knowledge, provider=provider)
        self.addCleanup(agent.executor.shutdown, cancel_futures=True)
        start = self.start()
        previous = [{"tool": "guide", "target": "boss_mutatedbearger"}]
        start.update(goal=self.knowledge.bundle_goal, ai_context="journey_shadow", ai_previous=previous,
                     question="那它出没的地方，我过去会不会扑空？")
        self.assertEqual(agent.exchange(start)["kind"], "pending")
        tool = self.poll(agent, start)
        self.assertEqual(tool["tool"], "get_question_evidence")
        self.assertEqual(tool["args"]["plan"], json.loads(provider.model.content))
        self.assertEqual(agent.diagnostics().get("tool_reads", 0), 0)
        prompt = json.loads(provider.model.calls[0][1].content)
        self.assertEqual(prompt["question"], start["question"])
        self.assertEqual(prompt["previous_reads"], previous)
        self.assertNotIn("observations", prompt)

    def test_ai_rejects_invalid_plans_and_can_clarify(self):
        provider = self.make_provider('')
        start = self.start()
        start.update(goal=self.knowledge.bundle_goal, ai_context="journey_shadow")
        for content in (
            '{"reads":[{"tool":"delete_save","target":"journey_shadow"}]}',
            '{"reads":[{"tool":"progress","target":"boss_shrouden"}]}',
            '{"reads":[{"tool":"compare_routes","target":"journey_shadow"}]}',
            '{"reads":[{"tool":"compare_routes"}],"reads":[{"tool":"compare_routes"}]}',
        ):
            with self.subTest(content=content):
                provider.model.content = content
                self.assertEqual(provider.plan_question(start), (None, "invalid_model_output"))
        provider.model.content = '{"clarify":"你想查哪种首领？"}'
        agent = Agent(self.knowledge, provider=provider)
        self.addCleanup(agent.executor.shutdown, cancel_futures=True)
        self.assertEqual(agent.exchange(start)["kind"], "pending")
        result = self.poll(agent, start)
        self.assertEqual((result["kind"], result["text"]), ("clarify", "你想查哪种首领？"))
        self.assertEqual(agent.diagnostics().get("tool_reads", 0), 0)

    def test_ai_clarification_options_are_ordered_alternatives_without_reads(self):
        start = self.start()
        start.update(goal=self.knowledge.bundle_goal, ai_context="journey_lunar", question="我想问龙蝇或蚁狮的位置。")
        dragon = {"tool": "guide", "target": "boss_dragonfly", "view": "where"}
        antlion = {**dragon, "target": "boss_antlion"}
        plan = {"clarify": "你想先查哪一个？", "options": [dragon, antlion]}
        provider = self.make_provider(json.dumps(plan))
        agent = Agent(self.knowledge, provider=provider)
        self.addCleanup(agent.executor.shutdown, cancel_futures=True)
        agent.exchange(start)
        reply = self.poll(agent, start)
        self.assertEqual(reply["kind"], "clarify")
        self.assertEqual(reply["options"], plan["options"])
        self.assertEqual(agent.diagnostics().get("tool_reads", 0), 0)
        for options in ([dragon], [dragon, dragon], [dragon, {**antlion, "view": "fight"}],
                        [dragon, {"tool": "compare_routes"}], [dragon, {**antlion, "target": "boss_unknown"}]):
            with self.subTest(options=options):
                self.assertFalse(validate_plan({**plan, "options": options}, self.knowledge))

    def test_ai_binding_cannot_infer_a_boss_from_the_current_page(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        start = self.start() | {"question": "它的召唤前置是什么？", "ai_context": "journey_lunar"}
        boss = {"tool": "guide", "target": "boss_wagboss_robot", "view": "mechanism"}
        for source, quote in (("browser", None), ("question", "它"), ("question", "战争瓦器人"),
                              ("previous", None), ("pending", None)):
            with self.subTest(source=source, quote=quote):
                provider.model.content = json.dumps({"plan": {"reads": [boss]},
                                                      "bindings": [{"source": source, "quote": quote}]})
                self.assertEqual(provider.plan_question(start), ({"clarify": "你想查哪个首领？"}, None))
        route = {"reads": [{"tool": "progress", "target": "journey_lunar"}]}
        provider.model.content = json.dumps({"plan": route, "bindings": [{"source": "browser", "quote": None}]})
        with patch.object(provider, "browser_relation", return_value="route"):
            self.assertEqual(provider.plan_question(start | {"question": "接下来做什么？"}), (route, None))
        with patch.object(provider, "browser_relation", return_value="boss"):
            self.assertEqual(provider.plan_question(start), ({"clarify": "你指的是哪个首领？"}, None))

    def test_browser_progress_title_still_requires_route_review(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        start = self.start() | {"question": "根据我现在的情况，下一步应该干什么？", "ai_context": "journey_lunar"}
        read = dict(tool="progress", target="journey_lunar")
        proof = dict(source="browser", anchor="下一步应该干什么？", quote="月亮主线", after=None)
        for decision in ("route", "boss", "unresolved", None):
            provider.model.content = json.dumps({"plan": {"reads": [read]}, "bindings": [proof]})
            with self.subTest(decision=decision), patch.object(provider, "browser_relation", return_value=decision) as review:
                plan, error = provider.plan_question(start)
                review.assert_called_once()
                self.assertEqual(review.call_args.args, (start["question"],))
                if decision == "route":
                    self.assertEqual((plan, error), ({"reads": [read]}, None))
                elif decision is None:
                    self.assertEqual((plan, error), (None, "model_unavailable"))
                else:
                    self.assertIn("clarify", plan)
        for action, binding in ((read, proof | {"quote": "暗影主线"}), (read, proof | {"quote": "战争瓦器人"}),
                                (read, proof | {"anchor": "月亮主线"}), (read | {"tool": "materials"}, proof),
                                (read | {"target": "journey_shadow"}, proof | {"quote": "暗影主线"})):
            provider.model.content = json.dumps({"plan": {"reads": [action]}, "bindings": [binding]})
            with patch.object(provider, "browser_relation", return_value="route") as review:
                self.assertIn("clarify", provider.plan_question(start)[0])
                review.assert_not_called()

    def test_slow_browser_plan_reviews_with_remaining_time_or_reports_unavailable(self):
        route = {"reads": [{"tool": "progress", "target": "journey_lunar"}]}
        start = self.start() | {"question": "根据我现在的情况，下一步应该干什么？", "ai_context": "journey_lunar"}
        unavailable = (None, "model_unavailable")
        for budget, elapsed, relation, expected in (
                (12, 6.938, "route", (route, None)), (9, 6.938, "route", (route, None)),
                (12, 6.938, "boss", ({"clarify": "你指的是哪个首领？"}, None)),
                (12, 6.938, "unresolved", ({"clarify": "你想查哪个首领、物品或路线？"}, None)),
                (12, 6.938, "timeout", unavailable), (12, 6.938, "late", unavailable), (7, 6.938, "route", unavailable)):
            now, timeouts = [0], []

            def plan(messages, schema):
                now[0] += elapsed
                return FakeResponse(json.dumps({"plan": route, "bindings": [
                    dict(source="browser", anchor=None, quote=None, after=None)]}))

            def review(messages, schema, timeout):
                timeouts.append(timeout)
                if relation == "timeout":
                    raise TimeoutError
                if relation == "late":
                    now[0] += timeout + .1
                return FakeResponse(json.dumps({"plan": {"relation": "route" if relation == "late" else relation}}))

            with self.subTest(budget=budget, relation=relation), patch("graph_runtime.monotonic", lambda: now[0]):
                model = SimpleNamespace(invoke_plan=plan, invoke_plan_bounded=review)
                provider = GraphProvider(self.knowledge, model)
                question = "它的召唤前置是什么？" if relation == "boss" else start["question"]
                self.assertEqual(provider.plan_question(start | {"question": question}, budget=budget), expected)
                self.assertEqual(timeouts, [budget - 1 - elapsed] if elapsed < budget - 1 else [])

    def test_ai_checks_literal_anchor_separately_from_registered_alias(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        start = self.start() | {"question": "附身版的独眼巨鹿怎么出现？", "ai_context": "journey_lunar"}
        mutated = {"tool": "guide", "target": "boss_mutateddeerclops", "view": "mechanism"}
        ordinary = {**mutated, "target": "boss_deerclops"}
        for read, quote, anchor, allowed in (
                (mutated, "附身独眼巨鹿", None, True),
                (mutated, "附身独眼巨鹿", "附身版的独眼巨鹿", True),
                (mutated, "附身巨鹿", "附身版的独眼巨鹿", True),
                (mutated, None, "附身版的独眼巨鹿", True),
                (mutated, "附身独眼巨鹿", "附身且非独眼巨鹿", False),
                (mutated, "附身独眼巨鹿", "独眼巨鹿", False),
                (ordinary, "独眼巨鹿", "附身版的独眼巨鹿", False)):
            with self.subTest(read=read, quote=quote, anchor=anchor):
                provider.model.content = json.dumps({"plan": {"reads": [read]},
                    "bindings": [{"source": "question", "quote": quote, "anchor": anchor}]})
                plan, error = provider.plan_question(start)
                self.assertIsNone(error)
                self.assertEqual(plan.get("reads"), [read] if allowed else None)

    def test_ai_grounds_explicit_comparison_and_named_repeat_without_guessing(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        comparison = {"reads": [{"tool": "compare_routes"}]}
        proofs = [{"source": "question", "anchor": name, "quote": None} for name in ("月亮主线", "暗影主线")]
        provider.model.content = json.dumps({"plan": comparison, "bindings": proofs})
        start = self.start() | {"ai_context": "journey_lunar"}
        self.assertEqual(provider.plan_question(start | {"question": "月亮主线和暗影主线先做哪边？"}),
                         (comparison, None))
        plan, _ = provider.plan_question(start | {"question": "只查月亮主线。"})
        self.assertNotIn("reads", plan)
        recipe = {"reads": [{"tool": "recipe", "target": "recipe_upgrade"}]}
        provider.model.content = json.dumps({"plan": recipe, "bindings": [
            {"source": "previous", "anchor": "精制旅人折叠工具", "quote": "精制旅人折叠工具"}]})
        start |= {"question": "精制旅人折叠工具现在能做了吗？"}
        self.assertEqual(provider.plan_question(start | {"ai_previous": recipe["reads"]}), (recipe, None))
        plan, _ = provider.plan_question(start)
        self.assertNotIn("reads", plan)

    def test_context_binding_requires_confirmed_object_or_named_recipe_page(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        start = self.start() | {"question": "那我应该去哪里找它？", "ai_context": "journey_lunar"}
        deer = {"tool": "guide", "target": "boss_mutateddeerclops", "view": "where"}
        proof = dict(source="previous", anchor="它", quote="晶体独眼巨鹿", after=None)

        def accepted(read, binding, **fields):
            provider.model.content = json.dumps({"plan": {"reads": [read]}, "bindings": [binding]})
            plan, _ = provider.plan_question(start | fields)
            return plan == {"reads": [read]}

        self.assertTrue(accepted(deer, proof, ai_previous=[deer]))
        self.assertFalse(accepted(deer, proof))
        self.assertFalse(accepted(deer, proof, ai_previous=[deer, dict(tool="guide", target="boss_antlion")]))
        self.assertFalse(accepted(deer, proof | {"quote": "蚁狮"}, ai_previous=[deer]))
        self.assertFalse(accepted(deer, proof | {"anchor": "上一只"}, ai_previous=[deer]))
        recipe = dict(tool="recipe", target="recipe_upgrade")
        proof = dict(source="question", anchor="升级工具", quote="精制旅人折叠工具", after=None)
        start["question"] = "我现在还缺什么才能升级工具？"
        self.assertTrue(accepted(recipe, proof, ai_context="upgrade"))
        page = json.loads(provider.model.calls[-1][1].content)["browser"]["recipe"]
        self.assertEqual(page, {"target": "recipe_upgrade", "tab": "工具升级",
                                "title": "精制旅人折叠工具", "mention": "升级工具"})
        for anchor, quote in (("才能升级工具", "工具升级"), ("升级工具", "升级工具"),
                              ("工具升级", None), (None, None)):
            binding = dict(source="browser", anchor=anchor, quote=quote, after=None)
            self.assertTrue(accepted(recipe, binding, ai_context="upgrade"))
            self.assertFalse(accepted(recipe, binding, ai_context="upgrade", question="我还缺什么？"))
            self.assertFalse(accepted(recipe, binding))
        self.assertFalse(accepted(recipe, proof | {"quote": "蚁狮"}, ai_context="upgrade"))
        self.assertFalse(accepted(recipe, proof | {"after": "等过了冬天"}, ai_context="upgrade"))
        self.assertFalse(accepted(recipe, proof))
        self.assertFalse(accepted(recipe, proof, ai_context="upgrade", question="它呢？"))
        self.assertFalse(validate_plan({"reads": [dict(tool="tracking", target="journey_lunar")]}, self.knowledge))

    def test_guide_followup_keeps_target_and_changes_view(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        start = self.start() | {"ai_context": "journey_lunar"}
        for question, view, source, anchor in (("附身巨鹿怎么才能碰到？", "mechanism", "question", "附身巨鹿"),
                                               ("那我应该去哪里找它？", "where", "previous", "它")):
            read = dict(tool="guide", target="boss_mutateddeerclops", view=view)
            binding = dict(source=source, anchor=anchor, quote="晶体独眼巨鹿", after=None)
            provider.model.content = json.dumps({"plan": {"reads": [read]}, "bindings": [binding]})
            plan, error = provider.plan_question(start | {"question": question})
            self.assertEqual((plan, error), ({"reads": [read]}, None))
            start["ai_previous"] = plan["reads"]

    def test_ai_reviews_browser_scope_and_independence_in_one_pass(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        world = {"tool": "world", "target": "boss_mutatedwarg", "guide": False}
        browser = {"tool": "progress", "target": "journey_lunar"}
        provider.model.content = json.dumps({"plan": {"reads": [world, browser]}, "bindings": [
            {"source": "question", "quote": "附身座狼"}, {"source": "browser", "quote": None}]})
        for question, reply, expected in (
                ("我现在能去找附身座狼吗？", {"keep": [1], "needs_clarification": False}, [world]),
                ("核实附身座狼，再说当前浏览路线走到哪一步。", {"keep": [1, 2], "needs_clarification": False}, [world, browser]),
                ("只有这条线完成了我才问附身座狼。", {"keep": [2], "needs_clarification": True}, [browser]),
                ("如果它能办到才查附身座狼。", {"keep": [], "needs_clarification": True}, None),
                ("核实附身座狼。", {"keep": [3], "needs_clarification": False}, None)):
            with self.subTest(question=question), patch.object(provider, "read_check", return_value=reply) as check:
                plan, error = provider.plan_question(self.start() | {"question": question, "ai_context": "journey_lunar"})
                self.assertIsNone(error)
                self.assertEqual(plan.get("reads"), expected)
                self.assertEqual(check.call_count, 1)
                self.assertEqual([row["source"] for row in check.call_args.args[1]["reads_to_review"]],
                                 ["bound", "browser"])

    def test_independent_bound_read_survives_optional_browser_review(self):
        provider = self.make_provider("")
        world = {"tool": "world", "target": "boss_mutatedwarg", "guide": False}
        route = {"tool": "progress", "target": "journey_lunar"}
        question = "核实附身座狼。当前路线现在走到哪里？"
        request = {"question": question, "browser": {"route": "journey_lunar"},
                   "referents": {"targets": []}, "pending_clarification": None}
        bindings = [{"source": "question", "anchor": "附身座狼", "quote": None, "after": None},
                    {"source": "browser", "anchor": "当前路线现在走到哪里", "quote": None, "after": None}]
        for elapsed, review in ((2, {"keep": [], "needs_clarification": True}),
                                (2, {"keep": [1], "needs_clarification": False}), (2, None), (8, None)):
            with (self.subTest(elapsed=elapsed, review=review),
                  patch("graph_runtime.monotonic", return_value=elapsed),
                  patch.object(provider, "read_check", return_value=review) as check):
                expected = [world, route] if review and review["keep"] else [world]
                self.assertEqual(provider.ground_question_plan({"reads": [world, route]}, bindings, request, 0),
                                 {"reads": expected})
                if elapsed < 5:
                    self.assertEqual([row["read"] for row in check.call_args.args[1]["reads_to_review"]], [route])
                else:
                    check.assert_not_called()
        request["question"] = "只有这条路线已经完成，才核实附身座狼。"
        bindings[0]["after"] = "这条路线已经完成"
        bindings[1]["anchor"] = None
        with patch("graph_runtime.monotonic", return_value=2), patch.object(provider, "browser_relation", return_value="route"):
            plan = provider.ground_question_plan({"reads": [world, route]}, bindings, request, 0)
        self.assertNotIn(world, plan.get("reads", []))

    def test_described_boss_form_can_only_confirm_bounded_literal_candidate(self):
        provider = self.make_provider("")
        bear = {"tool": "guide", "target": "boss_mutatedbearger", "view": "mechanism"}
        anchor = "熊獾被月能幻灵附身后的形态"
        request = {"question": anchor + "如何出现？普通熊獾的攻略先不用。", "browser": {"route": "journey_shadow"},
                   "referents": {"targets": []}, "pending_clarification": None}
        for quoted, decision, accepted, invoked in (
                (anchor, "boss_mutatedbearger", True, True),
                (anchor, "boss_bearger", False, True),
                (anchor, "unclear", False, True),
                ("普通熊獾", "boss_mutatedbearger", False, False),
                ("附身形态熊獾出现在火山", "boss_mutatedbearger", False, False)):
            with self.subTest(quoted=quoted, decision=decision), patch.object(
                    provider, "read_check", return_value={"target": decision}) as review:
                binding = {"source": "question", "anchor": quoted, "quote": "装甲熊獾", "after": None}
                result = provider.ground_question_plan({"reads": [bear]}, [binding], request, 0)
                self.assertEqual(result.get("reads"), [bear] if accepted else None)
                self.assertEqual(review.called, invoked)

    def test_inventory_anchor_may_cover_a_clause_for_one_registered_item(self):
        provider = self.make_provider("")
        read = {"tool": "materials", "target": "item_dreadstone", "scope": "carried"}
        for anchor, allowed in (("背包里有几块绝望石", True), ("背包里有绝望石和化石片", False)):
            with self.subTest(anchor=anchor):
                request = {"question": "请数一下" + anchor, "browser": {"route": "journey_shadow"},
                           "referents": {"targets": []}, "pending_clarification": None}
                proof = {"source": "question", "anchor": anchor, "quote": "绝望石", "after": None}
                result = provider.ground_question_plan({"reads": [read]}, [proof], request, 0)
                self.assertEqual(result.get("reads"), [read] if allowed else None)

    def test_ai_select_copies_only_the_validated_option(self):
        provider = self.make_provider('{"select":2}')
        beast = {"tool": "guide", "target": "boss_dragonfly", "view": "where"}
        other = {**beast, "target": "boss_antlion"}
        start = self.start() | {"question": "后面那位。", "ai_context": "journey_lunar", "ai_followup": {
            "question": "巨鹿不问了，我想问龙蝇或蚁狮。", "clarify": "你想先查哪一个？", "options": [beast, other]}}
        self.assertEqual(provider.plan_question(start), ({"reads": [other]}, None))
        provider.model.content = '{"select":2,"view":"fight"}'
        self.assertEqual(provider.plan_question(start), ({"reads": [{**other, "view": "fight"}]}, None))
        start["ai_followup"]["options"][1] = {**other, "tool": "delete_save"}
        plan, error = provider.plan_question(start)
        self.assertIsNone(error)
        self.assertEqual(set(plan), {"clarify"})

    def test_ai_salvages_only_independently_bound_reads(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        start = self.start() | {"question": "它平时在哪？再数一下背包的化石片。", "ai_context": "journey_lunar"}
        task = {"tool": "guide", "view": "where"}
        guess = {**task, "target": "boss_wagboss_robot"}
        carried = {"tool": "materials", "target": "item_fossil_piece", "scope": "carried"}
        provider.model.content = json.dumps({"plan": {"reads": [guess, carried]}, "bindings": [
            {"source": "browser", "quote": None}, {"source": "question", "quote": "化石片"}]})
        for check in ({"keep": [1]}, {"keep": []}, {"keep": [2]}, None):
            with self.subTest(check=check), patch.object(provider, "read_check", return_value=check) as verify:
                plan, error = provider.plan_question(start)
                self.assertIsNone(error)
                self.assertEqual(verify.call_args.args[1]["candidates"], [{"position": 1, "read": carried}])
                if check == {"keep": [1]}:
                    self.assertEqual(plan["reads"], [carried])
                    self.assertEqual(plan["pending"]["task"], task)
                else:
                    self.assertNotIn("reads", plan)
                    self.assertEqual(plan["task"], task)

    def test_ai_ordered_options_use_validated_scope(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        start = self.start() | {"question": "克劳斯和龙蝇先查一个，我还没选。", "ai_context": "journey_lunar"}
        pending = {"clarify": "你想先查哪一个？", "options": [
            {"tool": "world", "target": target, "view": "where", "forecast": True}
            for target in ("boss_dragonfly", "boss_klaus")]}
        redundant = {"tool": "world", "view": "where", "forecast": True}
        provider.model.content = json.dumps({"plan": {**pending, "task": redundant}, "bindings": None})
        for relation in ("guide", "world", "unresolved"):
            with self.subTest(relation=relation), patch.object(provider, "read_check", return_value={"relation": relation}):
                plan, error = provider.plan_question(start)
                self.assertIsNone(error)
                self.assertNotIn("reads", plan)
                if relation == "unresolved":
                    self.assertNotIn("options", plan)
                elif relation == "world":
                    self.assertEqual(plan["options"], pending["options"][::-1])
                else:
                    self.assertEqual(plan["options"], [{"tool": "guide", "target": read["target"], "view": "where"}
                                                       for read in pending["options"][::-1]])

    def test_ai_checks_relation_before_reading_multiple_alternative_targets(self):
        provider = self.make_provider("")
        provider.check_bindings = True
        dragon = {"tool": "guide", "target": "boss_dragonfly", "view": "where"}
        antlion = {**dragon, "target": "boss_antlion"}
        start = self.start() | {"question": "想查龙蝇或蚁狮在哪里。", "ai_context": "journey_lunar"}
        provider.model.content = json.dumps({"plan": {"reads": [antlion, dragon]}, "bindings": [
            {"source": "question", "quote": "蚁狮"}, {"source": "question", "quote": "龙蝇"}]})
        with patch.object(provider, "confirm_parallel", return_value=False):
            plan, error = provider.plan_question(start)
        self.assertIsNone(error)
        self.assertEqual(plan["options"], [dragon, antlion])
        self.assertNotIn("reads", plan)
        with patch.object(provider, "confirm_parallel", return_value=True):
            self.assertEqual(provider.plan_question(start), ({"reads": [antlion, dragon]}, None))
        provider.model.content = json.dumps({"plan": {"clarify": "先查哪一个？", "options": [antlion, dragon]},
                                              "bindings": None})
        self.assertEqual(provider.plan_question(start)[0]["options"], [dragon, antlion])
        no_antecedent = start | {"question": "它的召唤前置是什么？"}
        self.assertEqual(provider.plan_question(no_antecedent), ({"clarify": "你想查哪个首领？"}, None))

    def test_chatgpt_uses_completed_text_when_stream_repeats_the_plan(self):
        try:
            from chatgpt_model import ChatGPTPlanModel
        except ImportError as error:
            self.skipTest(str(error))
        content = '{"plan":{"reads":[{"tool":"compare_routes"}],"rank":null}}'
        output = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": content}]}
        events = [("response.output_text.delta", {"delta": content + "4" + content}),
                  ("response.completed", {"response": {"output": [output]}})]
        stream = SimpleNamespace(response=SimpleNamespace(raise_for_status=lambda: None, headers={}),
                                 iter_sse=lambda: (SimpleNamespace(event=kind, json=lambda data=data: data)
                                                   for kind, data in events))
        account = SimpleNamespace(access_token=lambda _: "local-test-token")
        with patch("chatgpt_model.list_models", return_value={"gpt-6-luna": "Luna"}), \
                patch("chatgpt_model.connect_sse", return_value=nullcontext(stream)):
            model = ChatGPTPlanModel(account, None)
            messages = [SimpleNamespace(content="规划"), SimpleNamespace(content="两条线怎么选")]
            self.assertEqual(model.invoke_plan(messages, {}).content, content)

    def test_boss_focus_uses_the_bound_source_and_cannot_add_facts(self):
        start = self.start()
        start.update(goal="boss_mutateddeerclops", question="那它现在能出现吗")
        provider = self.make_provider('{"focus":"next_step"}')
        reference = {"source_id": "boss/mutateddeerclops", "jump": {"kind": "boss", "id": "mutateddeerclops"}}
        live = {"scope": "cave", "active": "unknown", "enabled": "unknown", "mutation": "unknown",
                "history": {"scope": "surface", "active": "yes", "shard": "1", "day": 6}}
        evidence = {"goal": start["goal"], "reference": reference}
        self.assertEqual(provider.plan(start, "query", [evidence], {"get_query_evidence"}), Decision(None))
        self.assertFalse(provider.model.calls)
        evidence["boss_world"] = live
        self.assertEqual(provider.plan(start, "query", [evidence], {"get_query_evidence"}),
                         Decision(None, "model_analysis", focus="next_step"))
        prompt = json.loads(provider.model.calls[-1][1].content)
        self.assertEqual([source["id"] for source in prompt["sources"]], ["boss/mutateddeerclops"])
        self.assertEqual(prompt["observations"], live)
        provider.model.content = '{"focus":"world","active":"yes"}'
        self.assertEqual(provider.plan(start, "query", [evidence], {"get_query_evidence"}),
                         Decision(None, "rule_fallback", "invalid_model_output"))

    def test_model_planning_does_not_block_http_exchange(self):
        provider = self.make_provider('{"tool":"finish"}')
        entered, release = Event(), Event()
        original = provider.plan

        def slow_plan(*args):
            entered.set()
            release.wait(2)
            return original(*args)

        provider.plan = slow_plan
        agent = Agent(self.knowledge, provider=provider)
        start = self.start()
        began = time.monotonic()
        self.assertEqual(agent.exchange(start)["kind"], "pending")
        self.assertLess(time.monotonic() - began, .5)
        self.assertTrue(entered.wait(1))
        poll = {key: value for key, value in start.items() if key not in
                {"question", "goal", "compare", "previous_topic"}}
        poll["kind"] = "poll"
        self.assertEqual(agent.exchange(poll)["kind"], "pending")
        release.set()
        for _ in range(100):
            result = agent.exchange(poll)
            if result["kind"] != "pending":
                break
            time.sleep(.01)
        self.assertEqual(result["tool"], "get_progress")
        agent.executor.shutdown(wait=True)

    def test_finish_cannot_skip_required_inventory_and_marks_fallback(self):
        for question, step, parts, expected, outcome in (
            ("我还缺什么材料", "journey", [], "缺少可核实的材料清单", "insufficient_evidence"),
            ("暗影线修远古大门能直接交了么，先去取点什么？", "journey",
             [dict(item="dreadstone", name="绝望石", required=5, carried=2, equipped=0, camp=3)],
             "从营地取回绝望石 ×3", "answer"),
            ("接下来做什么", "retrieve_camp",
             [dict(item="dreadstone", name="绝望石", required=5, carried=2, equipped=0, camp=3)],
             "从营地取回绝望石 ×3", "answer"),
        ):
            with self.subTest(question=question, step=step):
                agent = Agent(self.knowledge, provider=self.make_provider('{"tool":"finish"}'))
                self.addCleanup(agent.executor.shutdown)
                start = self.start() | {"question": question}
                agent.exchange(start)
                first = self.poll(agent, start)
                progress = {"goal": start["goal"], "title": "修复大门", "step": step, "confirmed": False}
                self.exchange(agent, start, "tool_result", call_id=first["call_id"], observed_rev=3, result=progress)
                second = self.poll(agent, start)
                self.assertEqual(second["tool"], "get_inventory")
                self.exchange(agent, start, "tool_result", call_id=second["call_id"], observed_rev=3,
                              result={"goal": start["goal"], "materials": parts})
                answer = self.poll(agent, start)
                self.assertEqual((answer["mode"], answer["outcome"]), ("rule_fallback", outcome))
                self.assertIn(expected, answer["fact"])
                self.assertEqual(agent.diagnostics()["fallback_missing_required_read"], 1)

    def test_preconditions_can_answer_inventory_when_it_carries_the_required_facts(self):
        provider = self.make_provider('{"tool":"get_preconditions"}')
        for index, materials in enumerate(([dict(item="dreadstone", name="绝望石", required=5,
                                                  carried=2, equipped=0, camp=3)], [])):
            agent = Agent(self.knowledge, provider=provider)
            self.addCleanup(agent.executor.shutdown)
            start = self.start() | {"request_id": f"alternate-{index}", "question": "我还缺什么材料"}
            agent.exchange(start)
            first = self.poll(agent, start)
            progress = {"goal": start["goal"], "title": "修复大门", "step": "journey", "confirmed": False}
            self.exchange(agent, start, "tool_result", call_id=first["call_id"], observed_rev=3, result=progress)
            second = self.poll(agent, start)
            self.assertEqual(second["tool"], "get_preconditions")
            self.exchange(agent, start, "tool_result", call_id=second["call_id"], observed_rev=3,
                          result={"goal": start["goal"], "progress": progress, "materials": materials})
            answer = self.poll(agent, start)
            self.assertEqual(answer["mode"], "model_analysis")
            self.assertEqual(answer["outcome"], "answer" if materials else "insufficient_evidence")
            self.assertIn("取回绝望石 ×3" if materials else "缺少可核实的材料清单", answer["fact"])

    def test_cancelled_and_expired_queue_entries_never_enter_planner(self):
        now = [0]
        provider = self.make_provider('{"tool":"get_inventory"}')
        agent = Agent(self.knowledge, lambda: now[0], provider=provider)
        release = Event()
        try:
            starts = [dict(self.start(), request_id=f"q{i}", scope={"load": "graph", "shard": "1", "window": i})
                      for i in range(2)]
            progress = {"goal": "journey_shadow", "title": "修复大门", "step": "journey", "confirmed": False}
            for start in starts:
                agent.exchange(start)
                self.poll(agent, start)
            for _ in range(4):
                agent.executor.submit(release.wait, 3)
            for start in starts:
                self.exchange(agent, start, "tool_result", call_id="read-1", observed_rev=3, result=progress)
            self.assertEqual(self.exchange(agent, starts[0], "cancel")["code"], "cancelled")
            now[0] = 13
        finally:
            release.set()
            agent.executor.shutdown(wait=True)
        self.assertEqual(provider.model.calls, [])

    def test_model_eval_fails_when_correct_fallback_masks_an_unavailable_endpoint(self):
        class OfflineModel:
            def invoke(self, messages):
                raise ConnectionError("offline")

        provider = self.make_provider("")
        provider.model = OfflineModel()
        cases = [case for case in challenge_cases() if case.name in {"verified-only", "detector_cave-preferred"}]
        results = run_cases(self.knowledge, cases, provider)
        self.assertTrue(all(result["pass_"] for result in results))
        summary = model_summary(results)
        self.assertEqual((summary["accepted"], summary["unavailable"], summary["rule_only"]), (0, 1, 1))
        self.assertFalse(summary["model_gate"])

    def test_timeout_and_invalid_model_response_recover_on_same_agent(self):
        provider = self.make_provider("")
        agent = Agent(self.knowledge, provider=provider)
        self.addCleanup(agent.executor.shutdown)
        case = next(case for case in challenge_cases() if case.name == "verified-only")
        with patch.object(provider.model, "invoke", side_effect=[
            TimeoutError("test timeout"), FakeResponse("invalid JSON"), FakeResponse('{"tool":"get_inventory"}'),
        ]):
            results = [replay(agent, case, index) for index in range(3)]
        self.assertTrue(all(result["pass_"] for result in results))
        self.assertEqual([result["fallback"] for result in results],
                         [["model_unavailable"], ["invalid_model_output"], []])
        self.assertEqual([result["mode"] for result in results],
                         ["rule_fallback", "rule_fallback", "model_analysis"])
        summary = stability_summary([[result] for result in results])
        self.assertEqual(summary["always_correct"], 1)
        self.assertEqual(summary["path_changes"], [case.name])
        self.assertEqual(summary["unstable"], [])

    def test_expired_case_is_reported_and_next_case_can_run(self):
        now = iter((0, 13))
        agent = Agent(self.knowledge, clock=lambda: next(now, 13))
        case = next(case for case in challenge_cases() if case.name == "verified-only")
        expired = replay(agent, case, 0)
        self.assertEqual(expired["error"], "unknown_or_expired")
        completed = replay(agent, case, 1)
        self.assertTrue(completed["pass_"])
        summary = stability_summary([[expired], [completed]])
        self.assertEqual(summary["protocol_errors"], 1)
        self.assertEqual(summary["unstable"], [case.name])

    def test_langchain_calls_a_local_chat_completions_endpoint(self):
        try:
            import langchain_openai  # noqa: F401
        except ImportError:
            self.skipTest("Install requirements-model.txt")

        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers["Content-Length"])
                received.append((self.path, json.loads(self.rfile.read(length))))
                answer = {"id": "chatcmpl-test", "object": "chat.completion", "created": 1,
                          "model": "test-model", "choices": [{"index": 0, "finish_reason": "stop",
                          "message": {"role": "assistant", "content": '{"tool":"get_inventory"}'}}],
                          "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}}
                body = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                config = {"PAIMON_AI_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                          "PAIMON_AI_MODEL": "test-model", "PAIMON_AI_API_KEY": "test-key"}
                with patch.dict(os.environ, config):
                    provider = GraphProvider(self.knowledge)
                progress = {"goal": "journey_shadow", "title": "修复大门", "step": "journey", "confirmed": False}
                self.assertEqual(provider.plan(self.start(), "materials", [progress], {"get_progress"}),
                                 Decision("get_inventory", "model_analysis"))
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(received[0][0], "/v1/chat/completions")
        self.assertIn("allowed_tools", received[0][1]["messages"][1]["content"])
