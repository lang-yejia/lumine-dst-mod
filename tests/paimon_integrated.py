"""Offline v6 test. Real graph, stdio MCP and index. No game, account or HTTP listener."""
import json
from pathlib import Path
import site
import sys
import tempfile
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/paimon-guide"))
for folder in ("paimon-mcp", "paimon-chatgpt"):
    site.addsitedir(str(ROOT / ".tools" / folder))
from bridge import BridgeError
from knowledge import Knowledge
from integrated import Integrated, Luna, READ, SEARCH, STOCK


class Script:
    model = "offline-fixture"

    def __init__(self):
        self.steps = []
        self.inputs = []

    def invoke_plan_bounded(self, messages, schema, timeout):
        payload = json.loads(messages[-1].content)
        actions = schema["properties"]["plan"]["properties"]["action"]["enum"]
        self.inputs.append((payload, actions))
        action, calls, refs, text = self.steps.pop(0)
        assert action in actions
        return SimpleNamespace(content=json.dumps(dict(plan=dict(
            action=action, calls=[dict(name=k, argument=v) for k, v in calls], refs=refs, answer=text))))


def call(*args):
    return "call", args, [], ""


def check(service, script):
    def turn(question, steps, expected=(), scope="shard.window", goal="", cancel=False):
        script.steps, script.inputs = list(steps), []
        base = dict(protocol_version=6, mod_version=service.kb.mod_version, content_rev=service.kb.revision,
                    scope=scope, request_id="turn")
        start = service.exchange(dict(base, kind="start", question=question, goal=goal, style=""))
        base["token"] = start["token"]
        for wrong in (dict(scope="someone.else"), dict(token="invalid"), dict(kind="ack")):
            try:
                service.exchange({**base, "kind": "poll", **wrong})
            except BridgeError:
                continue
            raise AssertionError("accepted invalid scope, token or premature acknowledgement")
        calls = []
        deadline = time.monotonic()+20
        while time.monotonic() < deadline:
            time.sleep(.03)
            out = service.exchange(dict(base, kind="poll"))
            if out["kind"] == "waiting":
                continue
            if out["kind"] == "inventory":
                item = out["item_id"]
                calls.append(item)
                if cancel:
                    assert service.exchange(dict(base, kind="cancel"))["kind"] == "closed"
                    return
                service.exchange(dict(base, kind="observe", call_id=out["call_id"], item_id=item,
                                      carried=0 if item=="atrium_key" else 5, camp="unknown",
                                      applied=int(item=="atrium_key")))
                continue
            assert out["kind"] == "final" and not script.steps and calls == list(expected), out
            assert service.exchange(dict(base, kind="ack"))["kind"] == "closed"
            return out
        raise AssertionError("timeout")

    gold = call((STOCK, "goldnugget"))
    turn("金块", [gold, ("answer", [], ["E1"], "")], ["goldnugget"])
    assert script.inputs[-1][0]["observations"][0]["camp"] is None
    material = ["atrium_key", "fossil_piece", "shadowheart"]
    answer = turn("远古织影者准备清单", [
        call((SEARCH, "召唤远古织影者")), call((READ, "shadow/weaver")),
        call(*[(STOCK, item) for item in material]),
        ("answer", [], ["E1","E2","E3","E4"], "仍需核实现场。")], material)
    assert answer["docs"][0]["source_id"] == "shadow/weaver" and answer["items"] == material
    assert script.inputs[0][0]["history"][0]["items"] == ["goldnugget"]
    assert "answer" not in script.inputs[1][1] and "answer" in script.inputs[2][1]
    gaps = script.inputs[-1][0]["gaps"]
    assert gaps["atrium_key"]["carried_shortfall"] == 0 and gaps["fossil_piece"]["take_from_camp"] is None
    turn("取消", [gold], scope="fresh", cancel=True)
    assert "fresh" not in service.windows
    answer = turn("接着上次保存的目标", [("recall_goal", [], [], ""), call((READ, "boss/klaus")),
                  ("answer", [], ["E1"], "去森林找。")], scope="new", goal="boss/klaus")
    assert answer["docs"][0]["source_id"] == "boss/klaus"
    assert "boss/klaus" not in str(script.inputs[0]) and not script.inputs[0][0]["history"]
    answer = turn("保存的目标叫什么？", [("insufficient", [], [], "当前没有可用的已保存目标。")], scope="clear")
    payload, actions = script.inputs[0]
    assert payload["saved_goal_state"] == "unavailable" and not {"answer","recall_goal"}.intersection(actions)
    assert answer["status"] == "insufficient" and "没有" in answer["answer"] and not answer["items"]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        script = Script()
        model = Luna(script)
        model.provider = "simulation"
        service = Integrated(Knowledge(), model, Path(tmp) / "trace.jsonl")
        try:
            check(service, script)
        finally:
            service.close()
    print("PASS v6 graph, MCP, inventory, scope, cancellation, recall and empty memory schema")
