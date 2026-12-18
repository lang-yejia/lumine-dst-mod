"""Replay captured planner bindings through the Lua RPC and loopback service."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "services/paimon-guide"), str(ROOT / ".tools/paimon-chatgpt")]

from agent import Agent
from bridge import Bridge
from eval_query import Client, text
from graph_runtime import GraphProvider
from knowledge import Knowledge
from test_bridge import host_for


class FixtureModel:
    def invoke_plan(self, messages, schema):
        request = json.loads(messages[1].content)
        if "evidence" in request:
            ids = [card["id"] for card in request["evidence"] if card["required"]]
            result = {"plan": {"first_ref": ids[0], "paragraphs": [{"lead": None, "refs": ids}]}}
        else:
            self.request = request
            result = {"plan": {"reads": [self.read]}, "bindings": [self.binding]}
        return SimpleNamespace(content=json.dumps(result))


def replay(port, model):
    def setup():
        client = Client(port, True)
        client.fixture.EnableAI()
        client.fixture.Cave(False)
        client.lua.globals().STRINGS.NAMES.NIGHTMAREFUEL = "噩梦燃料"
        return client

    def ask(question, read, source="none", anchor=None, quote=None):
        model.read = read
        model.binding = dict(source=source, anchor=anchor, quote=quote, after=None)
        first, reply = client.ask(question)
        print(question, text(reply or first), flush=True)
        assert first["answer_status"] == "planning"
        assert reply and reply.get("answer_status") == "generated", (reply, client.received)
        assert [msg["args"]["plan"] for msg in client.received if msg["kind"] == "tool_request"] == [{"reads": [read]}]
        assert client.drafts
        return text(reply)

    client = setup()
    deer = dict(tool="guide", target="boss_mutateddeerclops")
    ask("附身巨鹿怎么才能碰到？", deer, "question", "附身巨鹿")
    ask("那我应该去哪里找它？", deer | {"view": "where"}, "previous", "它", "晶体独眼巨鹿")
    assert model.request["referents"] == {"state": "confirmed", "targets": [deer["target"]]}

    client = setup()
    client.fixture.bag.nightmarefuel = 0
    client.fixture.Call("preview", "upgrade")
    answer = ask("我现在还缺什么才能升级工具？", dict(tool="recipe", target="recipe_upgrade"),
                 "question", "升级工具", "精制旅人折叠工具")
    assert "缺噩梦燃料 ×1" in answer and "不能直接制作" in answer

    client = setup()
    f = client.fixture
    f.Call("preview", "journey_shadow")
    assert f.advisor.Track(f.advisor, "journey_shadow")
    f.Call("pause", "on")
    f.Reload(False)
    f.Call("preview", "journey_lunar")
    for goal, paused, expected in (("journey_shadow", True, "已暂停"),
                                   ("journey_shadow", False, "正在追踪"), (None, False, "没有已设定")):
        assert f.advisor.goal == goal and f.advisor.pause == paused
        answer = ask("我之前准备做什么来着？", {"tool": "tracking"})
        assert expected in answer and ("暗影主线" in answer) == bool(goal) and "月亮主线" not in answer
        assert f.advisor.goal == goal and f.advisor.pause == paused and f.advisor.context == "journey_lunar"
        if paused:
            f.Call("pause", "off")
        else:
            f.advisor.goal = None


if __name__ == "__main__":
    knowledge, model = Knowledge(), FixtureModel()
    agent = Agent(knowledge, provider=GraphProvider(knowledge, model=model))
    try:
        with host_for(Bridge(knowledge), agent) as port:
            replay(port, model)
    finally:
        agent.executor.shutdown(cancel_futures=True)
        knowledge.connection.close()
