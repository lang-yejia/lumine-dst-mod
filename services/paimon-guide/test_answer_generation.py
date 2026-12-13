import unittest

from answer_generation import build_input, compose_layout, validate_paragraphs
from knowledge import Knowledge


class AnswerGenerationTests(unittest.TestCase):
    def setUp(self):
        knowledge = Knowledge()
        self.addCleanup(knowledge.connection.close)
        self.config = knowledge.answer_generation
        self.cards = [
            {"part": 1, "kind": "unknown", "text": "身在洞穴，地表月亮裂隙待核实。", "required": True},
            {"part": 1, "kind": "history", "text": "第 11 天在地表核实有活跃裂隙。", "required": True},
            {"part": 2, "kind": "live", "text": "化石碎片随身 ×5。", "required": True},
        ]

    def test_composition_orders_verified_claims_and_requires_all_parts(self):
        paragraphs = ["目前核实到的是：{3}", "{1}至于过去的记录，{2}"]
        self.assertEqual(validate_paragraphs({"paragraphs": paragraphs}, self.cards, self.config), (paragraphs, None))
        invalid = [
            (["{1}{2}"], "incomplete_evidence"),
            (["{1}{2}{3}"], "invalid_evidence_reference"),
            (["{1}{1}{2}", "{3}"], "invalid_evidence_reference"),
            (["{1}{2}", "{99}"], "invalid_evidence_reference"),
            (["{1}目前核实到的是：{2}", "{3}"], "invalid_model_output"),
            (["{1}{2}", "可以马上进洞找首领{3}"], "invalid_model_output"),
            (["{1}{2}", "目前{3}核实到的是："], "invalid_model_output"),
            (["{1}{2}", "{3}\ud800"], "invalid_model_output"),
        ]
        for paragraphs, error in invalid:
            with self.subTest(paragraphs=paragraphs):
                self.assertEqual(validate_paragraphs({"paragraphs": paragraphs}, self.cards, self.config), (None, error))

    def test_cloud_input_uses_only_bound_evidence_and_no_scope_identifiers(self):
        start = {"question": "我背包有多少化石片？", "scope": {"load": "private", "window": 2, "shard": "7"},
                 "ai_previous": [{"tool": "world", "target": "boss_mutatedbearger"}]}
        read = {"tool": "materials", "target": "item_fossil_piece", "scope": "carried"}
        part = {"goal": read["target"], "intent": "materials"}
        card = self.cards[2] | {"part": 1}
        packet = build_input(start, {"reads": [read]}, {"parts": [part]}, [card], self.config)
        self.assertEqual(packet["evidence"], [{"id": 1, **card}])
        self.assertNotIn("scope", packet)
        self.assertNotIn("ai_previous", packet)
        for invalid in (card | {"kind": "reported"}, card | {"kind": "history"}, card | {"part": 2}):
            self.assertIsNone(build_input(start, {"reads": [read]}, {"parts": [part]}, [invalid], self.config))
        self.assertIsNone(build_input(start, {"reads": [read]},
                                      {"parts": [part | {"goal": "item_atrium_key"}]}, [card], self.config))

    def test_layout_restores_required_evidence_and_preserves_model_order(self):
        packet = {"evidence": self.cards, "available_links": ["另外，"], "scoped_links": {}}
        layout = {"paragraphs": [{"lead": "另外，", "refs": [3, 1]}]}
        self.assertEqual(compose_layout(layout, packet, self.config), (["另外，{3}", "{1}", "{2}"], None))

    def test_model_can_front_a_verified_fact_without_repeating_it(self):
        packet = {"evidence": self.cards, "available_links": ["另外，"], "scoped_links": {}}
        layout = {"first_ref": 3, "paragraphs": [{"lead": None, "refs": [1, 2, 3]}]}
        self.assertEqual(compose_layout(layout, packet, self.config), (["{3}", "{1} {2}"], None))
        self.assertEqual(compose_layout(layout | {"first_ref": 4}, packet, self.config),
                         (None, "invalid_evidence_reference"))
        self.assertEqual(compose_layout(layout | {"first_ref": 2}, packet, self.config),
                         (["{2} {1}", "{3}"], None))
