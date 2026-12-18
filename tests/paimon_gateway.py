"""Offline v6 gateway examples. No server, network, game, account or model required."""
import asyncio
import json
from pathlib import Path
import site
import sys
from threading import Event
from time import monotonic
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
for name in ("paimon-mcp", "paimon-chatgpt"):
    site.addsitedir(str(ROOT / ".tools" / name))
sys.path[:0] = [str(ROOT / "services" / name) for name in ("paimon-guide", "paimon-agent")]
import httpx
from agent_ops import Settings
from evidence import Rejected
from model_gateway import ModelGateway
from runtime import Limits


CONFIG = Settings(1, 20, 7, 8, 65, 18, 10, 48, 4, False)
PAYLOAD = {"observations": [], "saved_goal_state": "unavailable"}
CHAT = json.dumps({"plan": {"action": "chat", "calls": [], "answer": "你好", "refs": []}})


def turn():
    events = []
    return SimpleNamespace(start=monotonic(), limits=Limits(), model_usage={}, events=events,
                           log=lambda key, **row: events.append((key, row)))


def gateway(ask):
    return ModelGateway(SimpleNamespace(model="fixture", provider="compatible", invoke_result=ask), CONFIG)


class GatewayExamples(unittest.IsolatedAsyncioTestCase):
    async def test_preconnect_retry_and_post_usage_gate(self):
        calls = []
        def ask(payload, timeout):
            calls.append(timeout)
            if len(calls) == 1:
                raise httpx.ConnectError("offline") from ConnectionRefusedError()
            return SimpleNamespace(content=CHAT, usage={"prompt_tokens": 3, "completion_tokens": 2})

        model, run = gateway(ask), turn()
        for _ in range(2):
            self.assertEqual((await model.complete(run, PAYLOAD))["action"], "chat")
        with self.assertRaisesRegex(Rejected, "token_budget"):
            await model.complete(run, PAYLOAD)
        self.assertEqual(len(calls), 3)
        self.assertEqual(run.events[0][1]["usage_state"], "not_sent")
        self.assertEqual(run.model_usage["input_tokens"], 6)

    async def test_timeout_no_retry_breaker_and_half_open(self):
        def ask(*args):
            raise httpx.ReadTimeout("offline")
        model = gateway(ask)
        for _ in range(3):
            run = turn()
            with self.assertRaisesRegex(Rejected, "model_timeout"):
                await model.complete(run, PAYLOAD)
            self.assertEqual(run.model_usage["attempts"], 1)
        with self.assertRaisesRegex(Rejected, "circuit_open"):
            await model.complete(turn(), PAYLOAD)
        model.open_until = monotonic() - .1
        model.backend.invoke_result = lambda *_: SimpleNamespace(content=CHAT)
        run = turn()
        await model.complete(run, PAYLOAD)
        self.assertEqual(model.state(), "closed")
        with self.assertRaisesRegex(Rejected, "usage_unknown"):
            await model.complete(run, PAYLOAD)

    async def test_cancel_keeps_real_slot(self):
        entered, release = Event(), Event()
        def blocked(*args):
            entered.set()
            release.wait(3)
            return SimpleNamespace(content=CHAT)
        model = gateway(blocked)
        task = asyncio.create_task(model.complete(turn(), PAYLOAD))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            with self.assertRaisesRegex(Rejected, "model_busy"):
                await model.complete(turn(), PAYLOAD)
        finally:
            release.set()
        async with asyncio.timeout(2):
            while model.active:
                await asyncio.sleep(.01)

    async def test_invalid_dynamic_action(self):
        model = gateway(lambda *_: SimpleNamespace(content=CHAT.replace('"chat"', '"answer"')))
        with self.assertRaisesRegex(Rejected, "invalid_plan"):
            await model.complete(turn(), PAYLOAD)
        self.assertEqual(model.failures, 1)


if __name__ == "__main__":
    unittest.main()
