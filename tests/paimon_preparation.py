"""No client or account needed. Exercise Lua RPC, ephemeral HTTP, LangGraph and real SQLite."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "services/paimon-guide"), str(ROOT / ".tools/paimon-chatgpt")]

from bridge import Bridge, BridgeError
from eval_query import Client, text
from knowledge import Knowledge
from preparation import Preparation
from test_bridge import host_for


class PreparationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.sqlite3"
        self.knowledge = Knowledge()
        self.addCleanup(self.knowledge.connection.close)
        self.now = 100
        self.start()
        self.addCleanup(self.stop)
        self.client = Client(self.port, False)
        self.f = self.client.fixture
        self.f.EnableAI()
        self.f.Call("preview", "journey_shadow")

    def start(self):
        self.graph = Preparation(self.knowledge, self.path, clock=lambda: self.now)
        self.host = host_for(Bridge(self.knowledge), preparation=self.graph)
        self.port = self.host.__enter__()

    def stop(self):
        self.host.__exit__(None, None, None)
        self.graph.close()

    def plan(self):
        self.f.Call("prepare", "stalker_atrium")
        answer = self.client.collect()
        self.assertEqual(self.f.advisor.goal, "journey_lunar")
        return answer

    def test_camp_then_restart_and_confirm_once(self):
        answer = self.plan()
        self.assertIn("从营地取回 ×3", text(answer))
        tools = [m["tool"] for m in self.client.sent if m["kind"] == "tool_result"]
        self.assertEqual(tools, ["world", "camp"])
        run = answer["candidate"]["id"]
        self.stop()
        self.start()
        self.client.port = self.port
        state = self.graph.graph.get_state({"configurable": {"thread_id": run}})
        self.assertEqual(state.next, ("confirm",))
        self.f.Call("prepare_confirm", run)
        self.assertEqual(self.client.collect()["preparation"], "approved")
        self.assertEqual(self.f.advisor.goal, "journey_shadow")
        self.assertEqual(self.client.received[-1]["trace"][-1], "resume:approved")
        print(" → ".join(self.client.received[-1]["trace"]))
        with self.assertRaisesRegex(BridgeError, "stale_run"):
            self.graph.exchange(self.client.sent[-1])

    def test_ready_skips_camp_and_changed_night_invalidates(self):
        self.f.Mound(True)
        answer = self.plan()
        self.assertIn("已满足召唤条件", text(answer))
        self.assertEqual([m.get("tool") for m in self.client.sent[1:]], ["world"])
        self.f.Night(False)
        self.f.Call("prepare_confirm", answer["candidate"]["id"])
        self.assertEqual(self.client.collect()["preparation"], "facts_changed")
        self.assertEqual(self.f.advisor.goal, "journey_lunar")

    def test_scope_and_expiry(self):
        self.f.Call("prepare_confirm", self.plan()["candidate"]["id"])
        _, _, encoded = self.f.Next()
        confirmation = json.loads(encoded)
        for field in ("actor", "load", "shard", "window"):
            wrong = {**confirmation["scope"], field: 999 if field == "window" else "other"}
            with self.subTest(field=field), self.assertRaisesRegex(BridgeError, "stale_run"):
                self.graph.exchange(confirmation | {"scope": wrong})
        self.now += 61
        with self.assertRaisesRegex(BridgeError, "stale_run"):
            self.graph.exchange(confirmation)
        self.assertEqual(self.f.advisor.goal, "journey_lunar")

    def test_repeated_camp_decision_cannot_read_twice_or_authorize(self):
        def repeat(messages, schema, timeout):
            return SimpleNamespace(content='{"plan":{"first":"supplies","next":"camp"}}')

        self.graph.model = SimpleNamespace(invoke_plan_bounded=repeat)
        answer = self.plan()
        self.assertEqual(answer["preparation"], "unavailable")
        self.assertNotIn("candidate", answer)
        self.assertEqual(self.client.received[-1]["status"], "model_error")
        self.assertEqual([m.get("tool") for m in self.client.sent[1:]], ["world", "camp"])


if __name__ == "__main__":
    unittest.main()
