"""v6 loopback adapter. One event loop owns MCP, graph tasks and window-local context."""
import asyncio
from collections import OrderedDict
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from time import monotonic

from bridge import BridgeError

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "services/paimon-agent"), str(ROOT / "services/paimon-mcp")]
from client import connect
from evidence import Gateway, READ, SEARCH, STOCK, Rejected
from memory import Working
from runtime import Turn, Limits, Luna


BASE = {"kind", "protocol_version", "content_rev", "mod_version", "scope", "request_id"}
FIELDS = {"start": {"question", "goal", "style"}, "poll": {"token"}, "cancel": {"token"},
          "observe": {"token", "call_id", "item_id", "carried", "camp", "applied"}, "ack": {"token"}}


def check(condition):
    if not condition:
        raise BridgeError("invalid_agent_request")


class Saved:
    """Already validated, player-confirmed fields supplied by the Lua component."""
    def __init__(self, data, kb):
        self.goal = data["goal"]
        self.style = data["style"]
        self.kb = kb

    def view(self):
        goal = None
        if self.goal:
            goal = dict(source_id=self.goal, title=self.kb.documents[self.goal]["title"])
        return dict(goal=goal, style=self.style or None)


class GameGateway(Gateway):
    def __init__(self, session, tools, kb):
        super().__init__(session, tools, "game", kb)
        self.items = {s["item"]: s["aliases"][0] for s in kb.query_targets.values() if s["kind"] == "item"}
        self.items.update(shadowheart="普通暗影中庭", nightmarefuel="噩梦燃料", goldnugget="金块",
                          gears="齿轮", flint="燧石", log="木头", boards="木板", cutstone="石砖")
        self.contract[STOCK] = dict(description="只查玩家点名的物品或本轮已读原文 requirements 所列物品。综合准备先读清单，再盘点随身与可查营地。",
                                    argument="item_id", allowed_items=self.items)
        self.pending = None
        self.counts = {}

    def bind(self, name, argument, readable, timeout_ms):
        if name != STOCK:
            return super().bind(name, argument, readable, timeout_ms)
        if argument not in self.items:
            raise Rejected("invalid_arguments")
        return dict(item_id=argument, snapshot_id="game")

    async def invoke(self, name, args, timeout):
        if name != STOCK:
            return await super().invoke(name, args, timeout)
        item = args["item_id"]
        future = asyncio.get_running_loop().create_future()
        self.pending = (secrets.token_hex(8), item, future)
        try:
            data = await asyncio.wait_for(future, timeout)
        except TimeoutError:
            raise Rejected("timeout") from None
        finally:
            self.pending = None
        self.counts[item] = data
        return dict(source_id="game/" + item, live=True, item_id=item, **data)

    def observe(self, data):
        check(self.pending is not None)
        call, item, future = self.pending
        check(not future.done() and call == data["call_id"] and item == data["item_id"])
        counts = {key: data[key] for key in ("carried", "camp", "applied")}
        check(all(type(v) is int and 0 <= v <= 1000000 for k, v in counts.items()
                  if not (k == "camp" and v == "unknown")))
        check(counts["applied"] <= {"atrium_key": 1, "fossil_piece": 8}.get(item, 0))
        if counts["camp"] == "unknown":
            counts["camp"] = None
        future.set_result(counts)


class Demo:
    """Deterministic MCP integration exercise for --mode mock, never a model fallback."""
    model, provider = "scripted", "simulation"

    def invoke(self, payload, timeout):
        rows = payload["observations"]
        docs = [r for r in rows if r.get("tool") == READ and r.get("ref")]
        calls = []
        if not rows:
            calls = [(SEARCH, payload["question"][:200])]
        elif not docs and rows[-1].get("candidates"):
            calls = [(READ, rows[-1]["candidates"][0]["source_id"])]
        elif docs and rows[-1] == docs[-1]:
            calls = [(STOCK, r["item_id"]) for r in docs[0]["requirements"]]
        return json.dumps(dict(plan=dict(
            action="call" if calls else "answer" if docs else "insufficient",
            calls=[dict(name=n, argument=a) for n, a in calls],
            refs=[] if calls else [r["ref"] for r in rows if "ref" in r],
            answer="" if calls else "请核对手册与现场条件。" if docs else "未查到可用出处。")))


class Job:
    def __init__(self, service, data):
        self.base = {k: data[k] for k in BASE - {"kind"}}
        self.token = secrets.token_hex(16)
        self.gate = GameGateway(service.session, service.tools, service.kb)
        self.memory = Saved(data, service.kb)
        self.context = deepcopy(service.windows.get(data["scope"], Working()))
        self.turn = Turn(self.gate, service.model, Limits(timeout_s=65, tool_timeout_ms=7000),
                         service.trace, data["scope"], data["question"], self.context, self.memory)
        self.task = asyncio.create_task(self.turn.run())
        self.expires = monotonic() + 75
        self.delivered = False

    def reply(self, kind, **fields):
        return dict(self.base, kind=kind, token=self.token, **fields)

    def poll(self):
        pending = self.gate.pending
        if pending and not pending[2].done():
            return self.reply("inventory", call_id=pending[0], item_id=pending[1])
        if not self.task.done():
            return self.reply("waiting")
        if self.task.cancelled() or self.task.exception():
            return self.reply("unavailable")
        result = self.task.result()
        docs, items = [], []
        for row in self.turn.evidence.values():
            if row["source_id"] in result["sources"]:
                if "text" in row:
                    docs.append(dict(source_id=row["source_id"], text=row["text"]))
                else:
                    items.append(row["item_id"])
        origin = result["answer_origin"]
        status = result["status"]
        if status == "fallback" and not (items or docs):
            return self.reply("unavailable")
        self.delivered = True
        return self.reply("final", docs=docs, items=items, status=status, origin=origin,
                          answer="" if status == "fallback" else result["answer"], run_id=result["run_id"])


class Integrated:
    def __init__(self, kb, model, trace_path=None):
        self.kb, self.model = kb, model
        self.jobs, self.windows = {}, OrderedDict()
        root = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "LuminePaimon"
        path = Path(trace_path or root / "game-agent.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.ready = threading.Event()
        self.worker = threading.Thread(target=self._main, daemon=True)
        self.worker.start()
        if not self.ready.wait(40) or not hasattr(self, "session"):
            self.close()
            raise RuntimeError("handbook MCP unavailable")

    def _main(self):
        try:
            asyncio.run(self._serve())
        finally:
            self.ready.set()

    async def _serve(self):
        self.loop = asyncio.get_running_loop()
        self.stop = asyncio.Event()
        with self.path.open("a", encoding="utf-8") as self.trace:
            async with connect(handbook_only=True) as session:
                self.tools = (await session.list_tools()).tools
                GameGateway(session, self.tools, self.kb)
                self.session = session
                self.ready.set()
                await self.stop.wait()
                for job in self.jobs.values():
                    job.task.cancel()
                await asyncio.gather(*(j.task for j in self.jobs.values()), return_exceptions=True)

    def close(self):
        if hasattr(self, "stop") and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.stop.set)
        self.worker.join(6)

    def exchange(self, data):
        check(isinstance(data, dict))
        kind = data.get("kind")
        check(isinstance(kind, str) and kind in FIELDS and set(data) == BASE | FIELDS[kind])
        check(data["protocol_version"] == 6 and data["mod_version"] == self.kb.mod_version
              and data["content_rev"] == self.kb.revision)
        for key in ("scope", "request_id"):
            check(isinstance(data[key], str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,120}", data[key]))
        if kind == "start":
            q = data["question"]
            check(isinstance(q, str) and q.strip() and len(q.encode()) <= 600)
            check(isinstance(data["goal"], str) and (not data["goal"] or data["goal"] in self.kb.documents))
            check(data["style"] in ("", "brief", "detailed"))
        return asyncio.run_coroutine_threadsafe(self._step(data), self.loop).result(2)

    def discard(self, scope, job):
        if self.jobs.get(scope) is job:
            del self.jobs[scope]
            job.timer.cancel()
            job.task.cancel()

    async def _step(self, data):
        scope, kind = data["scope"], data["kind"]
        job = self.jobs.get(scope)
        if kind == "start":
            if job:
                check(job.base["request_id"] != data["request_id"])
                self.discard(scope, job)
            if len(self.jobs) >= 4:
                raise BridgeError("busy")
            job = self.jobs[scope] = Job(self, data)
            job.timer = self.loop.call_later(75, self.discard, scope, job)
            return job.reply("waiting")
        check(job and job.expires > monotonic() and job.token == data["token"]
              and all(data[k] == v for k, v in job.base.items()))
        if kind == "observe":
            job.gate.observe(data)
        if kind in ("ack", "cancel"):
            if kind == "ack":
                check(job.delivered)
                self.windows[scope] = job.context
                self.windows.move_to_end(scope)
                if len(self.windows) > 16:
                    self.windows.popitem(last=False)
            job.turn.log("delivery", outcome=kind)
            self.discard(scope, job)
            return job.reply("closed")
        return job.poll()
