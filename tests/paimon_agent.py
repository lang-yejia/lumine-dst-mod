"""Scripted decisions over real LangGraph + MCP stdio, without network or login."""
import asyncio
import io
import json
from pathlib import Path
import sys
from time import sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/paimon-agent"))
from cli import Gateway, Host, Knowledge, Limits, connect
from evidence import READ, SEARCH, STOCK, Rejected, fingerprint, quantities


class Script:
    provider = "simulation"
    model = "scripted"

    def __init__(self):
        self.steps = []
        self.inputs = []

    def invoke(self, payload, timeout):
        self.inputs.append(payload)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        if step == "slow":
            sleep(.4)
        return json.dumps({"plan": step}, ensure_ascii=False)


def finish(status, text="", *refs):
    return dict(action=status, calls=[], refs=list(refs), answer=text)


def call(*pairs):
    return dict(action="call", calls=[dict(name=k, argument=v) for k, v in pairs], answer="", refs=[])


async def check(snapshot):
    kb = Knowledge()
    model, trace = Script(), io.StringIO()
    async with connect(snapshot) as mcp:
        tools = (await mcp.list_tools()).tools
        gate = Gateway(mcp, tools, snapshot, kb)
        host = Host(gate, model, Limits(), trace)

        async def ask(*steps, session="p", **limits):
            host.limits = Limits(**limits)
            model.steps = list(steps)
            model.inputs = []
            result = await host.ask(dict(session=session, question="private-test-body"))
            assert not model.steps, result
            events = [json.loads(line) for line in trace.getvalue().splitlines()]
            assert events[-1]["answer_sha256"] == fingerprint(result["answer"])
            assert events[-1]["run_id"] == result["run_id"] and result["provider"] == "simulation"
            assert "private-test-body" not in trace.getvalue()
            return result

        fossil = (STOCK, "fossil_piece")
        read = (READ, "shadow/weaver")
        search = (SEARCH, "召唤远古织影者需要哪些材料")
        # Independent new calls must survive duplicate proposals. The last batch is entirely redundant.
        result = await ask(call(search, fossil), call(read, fossil), call(read, fossil),
                           finish("answer", "先核实大门和骨架。", "E1", "E2"))
        assert result["status"] == "answer" and result["usage"]["tools"] == 3, result
        assert model.inputs[-1]["observations"][0]["mode"] == "rerank"
        assert "shadow/weaver" in result["sources"]
        assert result["assessment"] is None
        assert model.inputs[-1]["gaps"]["fossil_piece"]["take_from_camp"] == (3 if snapshot == "before" else 0)
        assert ("可先回营地取 3" if snapshot == "before" else "随身数量足够") in result["answer"]
        print("PASS", snapshot, "rerank + mixed and pure duplicate + evidence")
        stock = [fossil, (STOCK, "atrium_key"), (STOCK, "shadowheart")]
        full = finish("answer", "虚构随身 999 块。", "E1", "E2", "E3", "E4", "E5")
        result = await ask(call(search, *stock), call((READ, "boss/stalker_atrium"), read), full)
        assert result["answer_origin"] == "verified_evidence" and result["error"] == "unverified_quantity", result
        assert "999" not in result["answer"] and "boss/stalker_atrium" not in result["sources"]
        assert result["assessment"]["outcome"] == ("collect" if snapshot == "before" else "ready")
        assert ("先回营地" if snapshot == "before" else "无需回营地") in result["answer"]
        result = await ask(call(read, *stock), finish("answer", "现场还要检查骨架。", "E1", "E2", "E3", "E4"))
        assert result["answer_origin"] == "simulation" and result["error"] is None
        assert "现场还要检查骨架" in result["answer"]
        print("PASS", snapshot, "complete checklist / numerical rejection / verified conclusion")
        if snapshot == "before":
            result = await ask(call(fossil), finish("answer", "随身五块，营地 3 块。", "E1"))
            assert result["usage"]["rounds"] == 2 and "随身 5" in result["answer"]
            assert "carried" not in str(model.inputs[0]["history"]) and "shadow/weaver" in str(model.inputs[0]["history"])
            assert quantities("六只") == quantities("6只")
            result = await ask(finish("clarify", "你是指哪个首领？"), session="other")
            assert result["status"] == "clarify" and not model.inputs[0]["history"]
            result = await ask(call(read), session="other")
            assert result["error"] == "unseen_source" and not result["usage"]["tools"]
            assert (await ask(finish("chat", "嗨！")))["usage"]["tools"] == 0
            print("PASS reference isolation / corrected counts / chat")
            for step, error in [(call(("write_save", "x")), "invalid_plan"),
                                (call((STOCK, "../after")), "invalid_arguments"),
                                (OSError("private-test-body"), "model_unavailable")]:
                result = await ask(step)
                assert result["error"] == error and result["usage"]["tools"] == 0, result
            try:
                await host.ask(dict(session="p", question="x", snapshot="after"))
                raise AssertionError("snapshot override accepted")
            except ValueError:
                pass
            unsafe = tools[0].model_copy(deep=True)
            unsafe.annotations.readOnlyHint = False
            try:
                Gateway(mcp, [unsafe, *tools[1:]], snapshot, kb)
                raise AssertionError("unsafe tool accepted")
            except Rejected:
                pass
            print("PASS denied override / invalid tool, arguments and annotations / model error")
            wrong = finish("answer", "随身有九十九块。", "E1")
            result = await ask(call(fossil), wrong, wrong)
            assert result["error"] == "unverified_quantity" and "九十九" not in result["answer"]
            bad = finish("answer", "伪造引用。", "E99")
            assert (await ask(bad, bad))["error"] == "invalid_reference"
            assert (await ask(call(fossil), max_tools=0))["error"] == "tool_budget"
            assert (await ask(call(fossil), max_rounds=1))["error"] == "round_budget"
            result = await ask(call(fossil), call(fossil), call(fossil))
            assert result["error"] == "duplicate_tool" and result["usage"]["tools"] == 1
            assert (await ask("slow", model_timeout_s=.15))["error"] == "model_timeout"
            assert (await ask("slow", timeout_s=.15))["error"] == "total_timeout"
            result = await ask(call(search), finish("insufficient", "未查到原文。"), tool_timeout_ms=1)
            assert result["error"] == "timeout" and not result["sources"]
            result = await ask(call(fossil), finish("answer", "", "E1"))
            assert result["status"] == "answer" and "随身 5" in result["answer"]
            print("PASS references / quantities / budgets / repeated calls / timeouts / recovery")
    kb.connection.close()


async def main():
    for snapshot in ("before", "after"):
        await check(snapshot)


if __name__ == "__main__":
    asyncio.run(main())
