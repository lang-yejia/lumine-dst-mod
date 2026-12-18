"""Paimon sandbox, one input line per turn. No game, HTTP guide or external MCP host."""
import argparse
import asyncio
from collections import OrderedDict
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from time import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for var in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
    os.environ[var] = "false"
sys.path[:0] = [str(HERE), str(ROOT / "services/paimon-mcp"), str(ROOT / "services/paimon-guide")]
from client import connect
sys.path.append(str(ROOT / ".tools/paimon-chatgpt"))
from knowledge import Knowledge
from evidence import Gateway, fingerprint
from runtime import Limits, Luna, Turn
from memory import Denied, Store, Working


def valid_id(value):
    return isinstance(value, str) and re.fullmatch("[a-zA-Z0-9_-]{1,64}", value)


class Host:
    def __init__(self, gate, model, limits, trace, store=None):
        self.gate, self.model, self.limits, self.trace = gate, model, limits, trace
        self.store = store
        self.epoch = store.epoch() if store else None
        self.sessions = OrderedDict()

    def control(self, request, session):
        op, key = request["op"], request.get("key")
        fields = {"show": set(), "save": {"key", "value", "confirm"}, "forget": {"key", "confirm"},
                  "clear": {"confirm"}, "reset": {"confirm"}}
        if not isinstance(op, str) or op not in fields or set(request) != {"session", "op"} | fields[op]:
            raise Denied("invalid_operation")
        if op != "show" and request["confirm"] is not True:
            raise Denied("confirmation_required")
        if op == "reset":
            self.sessions.pop(session, None)
        elif not self.store:
            raise Denied("memory_disabled")
        elif op != "show":
            active = self.sessions.get(session, Working())
            self.store.change(op, key, request.get("value"), active.approved(), self.epoch)
            self.epoch = self.store.epoch()
            if key == "goal" or op == "clear":
                self.sessions.clear()
                if op == "save":
                    active.private = True
                    self.sessions[session] = active
        working = self.sessions.get(session, Working())
        view = self.store.view() if self.store else None
        result = dict(run_id=uuid4().hex, session=session, status="memory", op=op,
                      long_term=view, short_term=dict(turns=len(working.recent), compressed=working.compressed,
                      focus=working.focus, pending=bool(working.pending), eligible_goals=sorted(working.approved())),
                      usage=dict(rounds=0, tools=0), error=None)
        event = dict(event="memory", op=op, key=key, run_id=result["run_id"], ts_ms=int(time()*1000),
                     session=fingerprint(session)[:16], source_id=request.get("value") if key == "goal" else None)
        self.trace.write(json.dumps(event) + "\n")
        self.trace.flush()
        return result

    async def ask(self, request):
        if not isinstance(request, dict) or not valid_id(request.get("session")):
            raise ValueError
        if self.store and self.epoch != self.store.epoch():
            self.sessions.clear()
            self.epoch = self.store.epoch()
        if "op" in request:
            return self.control(request, request["session"])
        if set(request) not in ({"session", "question"}, {"session", "question", "use_goal"}):
            raise ValueError
        use_goal = request.get("use_goal", False)
        session, question = request["session"], request["question"]
        if (not isinstance(use_goal, bool) or not isinstance(question, str) or not question.strip() or len(question) > 600):
            raise ValueError
        question.encode("utf-8")
        history = self.sessions.setdefault(session, Working())
        self.sessions.move_to_end(session)
        if len(self.sessions) > 64:
            self.sessions.popitem(last=False)
        return await Turn(self.gate, self.model, self.limits, self.trace, session, question, history,
                          self.store, use_goal).run()


def options():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--question")
    mode.add_argument("--jsonl", action="store_true", help="stdin JSON lines containing session and question")
    parser.add_argument("--session", default="default")
    parser.add_argument("--player")
    parser.add_argument("--world")
    parser.add_argument("--memory-db", type=Path)
    parser.add_argument("--use-goal", action="store_true", help="Use the saved goal for --question")
    parser.add_argument("--snapshot", choices=("before", "after"), default="before")
    parser.add_argument("--trace", type=Path, default=Path(tempfile.gettempdir()) / "paimon-agent" / "trace.jsonl")
    bounds = {"max_rounds": (1, 12), "max_tools": (0, 16), "timeout_s": (.01, 180),
              "model_timeout_s": (.01, 45), "tool_timeout_ms": (1, 15000)}
    for name, (low, high) in bounds.items():
        parser.add_argument("--" + name.replace("_", "-"), type=float if name.endswith("_s") else int,
                            default=getattr(Limits, name), metavar=f"{low}..{high}")
    args = parser.parse_args()
    for name, (low, high) in bounds.items():
        if not low <= getattr(args, name) <= high:
            parser.error("out of range: " + name)
    if args.trace.suffix.lower() != ".jsonl":
        parser.error("trace path must end in .jsonl")
    if args.use_goal and args.jsonl:
        parser.error("Use the per-line use_goal flag in JSONL mode")
    if any(value is not None for value in (args.player, args.world, args.memory_db)):
        if not valid_id(args.player) or not valid_id(args.world):
            parser.error("Set both --player and --world to opaque IDs (1-64 letters, digits, _ or -)")
        if not args.memory_db:
            args.memory_db = Path(os.getenv("LOCALAPPDATA", Path.home())) / "LuminePaimon/AgentLab/memory.sqlite3"
        if args.memory_db.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
            parser.error("Choose a separate SQLite database")
    if (ROOT / "agent-manifest.json").exists() and any(
            p and p.resolve().is_relative_to(ROOT) for p in (args.trace, args.memory_db)):
        parser.error("Keep memory and trace outside the package")
    return args


async def main(args):
    limits = Limits(args.max_rounds, args.max_tools, args.timeout_s, args.model_timeout_s, args.tool_timeout_ms)
    args.trace.parent.mkdir(parents=True, exist_ok=True)
    kb, model, store = Knowledge(), Luna(), None
    try:
        if args.memory_db:
            store = Store(args.memory_db, args.player, args.world, kb)
        with args.trace.open("a", encoding="utf-8") as trace, model.http:
            async with connect(args.snapshot) as session:
                gate = Gateway(session, (await session.list_tools()).tools, args.snapshot, kb)
                host = Host(gate, model, limits, trace, store)
                lines = sys.stdin if args.jsonl else [json.dumps(dict(session=args.session, question=args.question,
                                                                       use_goal=args.use_goal))]
                for line in lines:
                    try:
                        result = await host.ask(json.loads(line.lstrip("\ufeff")))
                    except (Denied, ValueError, RecursionError, sqlite3.Error) as exc:
                        code = str(exc) if isinstance(exc, Denied) else (
                            "memory_unavailable" if isinstance(exc, sqlite3.Error) else "invalid_input")
                        result = dict(run_id=uuid4().hex, session=None, provider=model.provider, model=model.model,
                                      snapshot=args.snapshot, status="rejected", error=code, sources=[],
                                      usage=dict(rounds=0, tools=0, elapsed_ms=0),
                                      answer="本次输入或记忆操作未获准，请检查参数、已读出处和确认标记。")
                        trace.write(json.dumps(dict(event="rejected", ts_ms=int(time()*1000),
                                                    run_id=result["run_id"], error=code)) + "\n")
                        trace.flush()
                    print(json.dumps(result, ensure_ascii=False), flush=True)
    finally:
        if store:
            store.close()
        kb.connection.close()


if __name__ == "__main__":
    args = options()
    try:
        asyncio.run(main(args))
    except (Denied, sqlite3.Error):
        sys.exit("记忆库无法安全打开，请核对版本或选用新的 SQLite 文件。")
    except Exception:
        sys.exit("无法启动或继续本机智能体，请核对依赖、手册、MCP 子进程和日志路径。")
