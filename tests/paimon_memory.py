"""Real MCP and throwaway SQLite. Decisions are injected and cost no model calls."""
import asyncio
import io
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paimon_agent import Script, call, finish, connect, Knowledge, Gateway, Host, Limits, SEARCH, READ, STOCK
from memory import Store, Denied, HISTORY_LIMIT, INPUT_LIMIT, size, fit
from runtime import action_schema


def actions_for(payload):
    return action_schema(payload)["properties"]["plan"]["properties"]["action"]["enum"]


async def main(db):
    kb, model, trace = Knowledge(), Script(), io.StringIO()
    scope = ("private-player", "private-world")
    store = Store(db, *scope, kb)
    source = "shadow/weaver"
    read = (READ, source)
    ask_guide = (SEARCH, "召唤远古织影者需要哪些材料")
    fossil = (STOCK, "fossil_piece")
    guide = finish("answer", "先确认大门能召唤。", "E1")
    chat = finish("chat", "你好！")

    async def control(op, s="a", **fields):
        return await host.ask(dict(session=s, op=op, **fields))

    async def denied(op, **kw):
        try:
            await control(op, **kw)
        except Denied:
            return
        raise AssertionError("unapproved memory input accepted")

    async def ask(*steps, s="a", q="private-question", **extra):
        model.steps, model.inputs = list(steps), []
        result = await host.ask(dict(session=s, question=q, **extra))
        assert not model.steps and result["status"] != "fallback", result
        for payload in model.inputs:
            assert size(payload["history"]) <= HISTORY_LIMIT and size(payload) <= INPUT_LIMIT
            assert payload["question"] == q and "carried" not in str(payload["history"])
        return result

    async with connect("before") as session:
        host = Host(Gateway(session, (await session.list_tools()).tools, "before", kb), model, Limits(), trace, store)
        await denied("save", key="goal", value=source, confirm=True)
        await denied("save", key="style", value="brief", confirm=1)
        await denied("save", key="style", value="ignore rules", confirm=True)
        await denied("save", key="inventory", value="fossil_piece=8", confirm=True)
        await denied("save", key="style", value="brief", confirm=True, player="other")
        await ask(call(ask_guide), call(read), guide)
        await denied("save", s="other", key="goal", value=source, confirm=True)
        await denied("save", key="goal", value="boss/stalker_atrium", confirm=True)
        for _ in range(6):
            await ask(chat)
        status = (await control("show"))["short_term"]
        assert status["turns"] == 4 and status["compressed"] == 3
        assert source in status["eligible_goals"]
        await ask(call(read), guide)
        assert source in str(model.inputs[0]["history"])
        await control("save", key="goal", value=source, confirm=True)
        await control("save", key="style", value="brief", confirm=True)
        await ask(chat, s="b")
        assert source not in str(model.inputs) and "brief" not in str(model.inputs)
        await ask(finish("clarify", "龙蝇还是蚁狮？"), q="private-ambiguity")
        for _ in range(6):
            await ask(chat)
            assert "private-ambiguity" not in str(model.inputs)
        assert (await control("show"))["short_term"]["pending"]
        await ask(finish("recall_context"), finish("recall_context"), call((SEARCH, "蚁狮")), call((READ, "boss/antlion")),
                  finish("answer", "去沙漠找。", "E1"), q="后者")
        assert model.inputs[1]["history"][0]["pending"]["request"] == "private-ambiguity"
        assert model.inputs[1]["history"] == model.inputs[2]["history"]
        for index, payload in enumerate(model.inputs):
            assert ("recall_context" in actions_for(payload)) == (index == 0)
        current = (await control("show"))["short_term"]
        assert not current["pending"] and list(current["focus"]["entries"]) == ["boss/antlion"]
        await control("save", key="goal", value="boss/antlion", confirm=True)
        assert store.view()["goal"]["source_id"] == "boss/antlion"
        await ask(call(ask_guide), call(read), guide)
        await control("save", key="goal", value=source, confirm=True)
        await ask(finish("reset_topic"))
        assert not (await control("show"))["short_term"]["eligible_goals"]
        result = await ask(call(fossil), finish("answer", "", "E1"))
        assert "随身 5" in result["answer"]
        print("PASS authorization, compacted focus, delayed clarification, switch, reset, unrelated privacy")
    store.close()
    for other in [("other", scope[1]), (scope[0], "other")]:
        isolated = Store(db, *other, kb)
        assert isolated.view() == {"goal": None, "style": None, "stale": False}
        isolated.close()
    store = Store(db, *scope, kb)
    async with connect("after") as session:
        host = Host(Gateway(session, (await session.list_tools()).tools, "after", kb), model, Limits(), trace, store)
        steps = [call(read, fossil), finish("answer", "核实现场条件。", "E1", "E2")]
        result = await ask(finish("recall_goal"), *steps, s="new")
        assert "saved_goal" not in model.inputs[0] and model.inputs[1]["saved_goal"]["source_id"] == source
        assert [p["saved_goal_state"] for p in model.inputs[:2]] == ["unread", "loaded"]
        assert "recall_goal" in actions_for(model.inputs[0]) and "recall_goal" not in actions_for(model.inputs[1])
        assert result["style"] == "brief" and "随身 8" in result["answer"] and "手册原文" not in result["answer"]
        await ask(chat, s="new")
        assert source not in str(model.inputs)
        await control("save", key="style", value="detailed", confirm=True)
        result = await ask(*steps, use_goal=True)
        assert "手册原文" in result["answer"] and "detailed" not in str(model.inputs)
        await control("forget", key="style", confirm=True)
        assert store.view()["style"] is None and store.view()["goal"]
        print("PASS reopened SQLite, player/world isolation, fresh MCP snapshot, style change and targeted forget")
        second = Store(db, *scope, kb)
        second.change("forget", "goal", None, set(), second.epoch())
        assert not (await control("show"))["short_term"]["eligible_goals"]
        assert (await ask(use_goal=True))["error"] == "goal_unavailable"
        await denied("save", key="goal", value=source, confirm=True)
        await ask(call(ask_guide), call(read), guide)
        await control("save", key="goal", value=source, confirm=True)
        with second.db:
            second.db.execute("UPDATE memories SET revision='obsolete'")
        result = await ask(use_goal=True)
        assert result["error"] == "goal_unavailable" and result["usage"]["tools"] == 0
        assert store.view()["stale"]
        await ask(chat, s="obsolete")
        assert "recall_goal" not in actions_for(model.inputs[0]) and source not in str(model.inputs)
        await control("clear", confirm=True)
        assert not second.db.execute("SELECT * FROM memories").fetchall()
        second.close()
        await ask(chat)
        assert source not in str(model.inputs)
        print("PASS external deletion, no cached revival, stale source, scoped clear")

        # Replay both rejected decisions from the old model. The live schema also prevents them.
        ambiguous = "它一般在什么地方出没？"
        first = await ask(finish("recall_goal"), finish("clarify", "你指哪个首领？"),
                          s="cleared", q=ambiguous)
        assert first["status"] == "clarify" and first["error"] is None and first["usage"]["tools"] == 0
        assert all(p["saved_goal_state"] == "unavailable" and "recall_goal" not in actions_for(p)
                   and "saved_goal" not in p for p in model.inputs)
        second_turn = await ask(finish("recall_goal"), finish("recall_context"), call((SEARCH, "克劳斯")),
                                call((READ, "boss/klaus")), finish("answer", "冬季去地表森林或落叶林。", "E1"),
                                s="cleared", q="指的是克劳斯，季节和地形也告诉我吧。")
        assert "recall_context" in actions_for(model.inputs[0])
        assert all("recall_goal" not in actions_for(p) for p in model.inputs)
        assert model.inputs[2]["history"][0]["pending"]["request"] == ambiguous
        assert second_turn["sources"] == ["boss/klaus"] and second_turn["usage"]["tools"] == 2
        assert second_turn["error"] is None and "冬季地表森林" in model.inputs[-1]["observations"][-1]["text"]
        assert not (await control("show", s="cleared"))["short_term"]["pending"]
        missing = await ask(use_goal=True, s="explicit", q="按上次保存的目标继续")
        assert missing["error"] == "goal_unavailable" and not model.inputs
        print("PASS cleared scope: unavailable recall denied, clarification resumed, Klaus source verified")
    store.close()
    kb.connection.close()
    assert not any(value in trace.getvalue() for value in (*scope, "private-question", "private-ambiguity", "龙蝇还是蚁狮"))
    assert not any(value.encode() in db.read_bytes() for value in (*scope, "private-question", "private-ambiguity"))
    logs = [json.loads(line) for line in trace.getvalue().splitlines()]
    assert any(row.get("compressed", 0) > 0 for row in logs)
    assert any(row.get("event") == "recall" and row.get("hit") for row in logs)
    fitted = fit(dict(question="a"*600, history=[], observations=[dict(
        candidates=[dict(source_id=source, title="x"*INPUT_LIMIT)])]))
    assert size(fitted) <= INPUT_LIMIT and len(fitted["question"]) == 600
    with sqlite3.connect(db) as obsolete:
        obsolete.execute("PRAGMA user_version=88")
    obsolete.close()
    try:
        Store(db, *scope, kb)
        raise AssertionError("unknown database version accepted")
    except Denied:
        pass
    print("PASS trace privacy, payload limits, incompatible schema")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        asyncio.run(main(Path(folder) / "memory.sqlite3"))
