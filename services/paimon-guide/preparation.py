"""Single-player preparation graph. Only Lua can read the world or change tracking."""

import hashlib
import json
import operator
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time
from typing import Annotated, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from bridge import Bridge, BridgeError, MAX_JOBS, count, string
from graph_runtime import unique_fields
from intent_plan import object_schema


TARGET, ROUTE = "stalker_atrium", "journey_shadow"
PLAN_SECONDS, CONFIRM_SECONDS = 20, 60
SKILL = Path(__file__).with_name("skills") / "prepare-boss" / "SKILL.md"
BASE = {"protocol_version", "mod_version", "content_rev", "scope", "request_id", "kind"}
FIELDS = {"start": {"target"}, "tool_result": {"run_id", "tool", "evidence"},
          "confirm": {"run_id", "approved", "evidence"}}


def database_path():
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LuminePaimon"
    return Path(os.environ.get("PAIMON_PREPARE_DB") or root / "preparation.sqlite3")


class State(TypedDict, total=False):
    deadline: float
    tool: str
    used: list[str]
    evidence: dict
    site: dict
    shortages: list
    allowed: list[str]
    first: str
    next: str
    status: str
    trace: Annotated[list[str], operator.add]


def initial(evidence):
    """Compare the second observation with the first, ignoring only newly requested camp counts."""
    data = json.loads(json.dumps(evidence))
    for row in data["bundle"]["parts"][0].get("materials", []):
        row.pop("camp", None)
    return data


class Preparation:
    def __init__(self, knowledge, path=None, model=None, *, clock=time.time):
        self.bridge, self.model, self.clock = Bridge(knowledge), model, clock
        self.skill = SKILL.read_text(encoding="utf-8")
        path = Path(path or database_path())
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.saver = SqliteSaver(self.conn)
        self.saver.setup()
        # A separate atomic claim makes even simultaneous HTTP resumes single-use.
        self.claims = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.claims.execute("""CREATE TABLE IF NOT EXISTS prep_runs (
            id TEXT PRIMARY KEY, scope TEXT NOT NULL, phase TEXT NOT NULL, expires REAL NOT NULL)""")
        graph = StateGraph(State)
        graph.add_node("plan", self.plan)
        graph.add_node("read", self.read)
        graph.add_node("site", self.site)
        graph.add_node("inventory", self.inventory)
        graph.add_node("observe", self.observe)
        graph.add_node("decide", self.decide)
        graph.add_node("confirm", self.confirm)
        graph.add_edge(START, "plan")
        graph.add_edge("plan", "read")
        graph.add_edge("read", "site")
        graph.add_edge("read", "inventory")
        graph.add_edge(["site", "inventory"], "observe")
        graph.add_edge("observe", "decide")
        graph.add_conditional_edges("decide", lambda state: state["next"],
                                    {"camp": "read", "finish": "confirm", "stop": END})
        graph.add_edge("confirm", END)
        self.graph = graph.compile(checkpointer=self.saver)

    def close(self):
        self.conn.close()
        self.claims.close()

    @staticmethod
    def plan(state):
        return {"tool": "world", "used": [], "trace": ["plan:stalker_atrium"]}

    def read(self, state):
        tool, used = state["tool"], state["used"]
        if tool in used or len(used) >= 2 or self.clock() >= state["deadline"]:
            raise BridgeError("read_budget")
        evidence = interrupt({"kind": "tool_request", "tool": tool})
        if used and initial(evidence) != state["evidence"]:
            raise BridgeError("facts_changed")
        return {"evidence": evidence, "used": [*used, tool], "trace": ["read:" + tool]}

    @staticmethod
    def site(state):
        site = state["evidence"]["bundle"]["parts"][0]["site"]
        return {"site": site, "trace": ["site:" + site["gate"]]}

    @staticmethod
    def inventory(state):
        rows = state["evidence"]["bundle"]["parts"][0].get("materials", [])
        gaps = [{"item": row["item"], "missing": row["required"] - row["carried"], "camp": row.get("camp")}
                for row in rows if row["required"] > row["carried"]]
        return {"shortages": gaps, "trace": ["inventory:" + str(len(gaps))]}

    @staticmethod
    def observe(state):
        allowed = ["finish"]
        if (state["shortages"] and state["evidence"]["camp_available"] and state["site"]["stalker"] != "yes"
                and "camp" not in state["used"]):
            allowed.append("camp")
        return {"allowed": allowed, "trace": ["observe:" + ",".join(allowed)]}

    def decide(self, state):
        remaining = min(8, state["deadline"] - self.clock())
        if remaining <= 0:
            return {"next": "stop", "status": "timeout", "trace": ["timeout"]}
        allowed = state["allowed"]
        packet = {key: state[key] for key in ("site", "shortages", "allowed", "used")}
        mode = "model" if self.model is not None else "mock"
        try:
            if self.model is None:
                choice = {"next": "camp" if "camp" in allowed else "finish",
                          "first": "supplies" if state["shortages"] else "site"}
            else:
                schema = object_schema({"plan": object_schema({"next": {"type": "string", "enum": allowed},
                    "first": {"type": "string", "enum": ["site", "supplies"]}})})
                messages = [SystemMessage(content=self.skill), HumanMessage(content=json.dumps(packet))]
                if hasattr(self.model, "invoke_plan_bounded"):
                    response = self.model.invoke_plan_bounded(messages, schema, remaining)
                elif hasattr(self.model, "invoke_plan"):
                    response = self.model.invoke_plan(messages, schema)
                else:
                    response = self.model.bind(timeout=remaining, response_format={"type": "json_schema",
                        "json_schema": {"name": "prepare", "schema": schema, "strict": True}}).invoke(messages)
                envelope = json.loads(response.content, object_pairs_hook=unique_fields)
                if envelope.keys() != {"plan"}:
                    raise ValueError
                choice = envelope["plan"]
            if (choice.keys() != {"next", "first"} or choice["next"] not in allowed
                    or choice["first"] not in ("site", "supplies")):
                raise ValueError
        except Exception:
            return {"next": "stop", "status": "model_error", "trace": [mode + ":error"]}
        if self.clock() >= state["deadline"]:
            return {"next": "stop", "status": "timeout", "trace": ["timeout"]}
        return {**choice, "tool": "camp", "trace": [mode + ":" + choice["next"] + ":" + choice["first"]]}

    @staticmethod
    def confirm(state):
        evidence = state["evidence"]
        tracking = evidence["bundle"]["parts"][1]
        if evidence["complete"] or tracking.get("tracked") == ROUTE and not tracking["paused"]:
            return {"status": "plan_only", "trace": ["no_change"]}
        fresh = interrupt({"kind": "candidate", "goal": ROUTE})
        status = "approved" if fresh == evidence else "facts_changed"
        return {"status": status, "trace": ["resume:" + status]}

    def validate_evidence(self, evidence, tool):
        if (not isinstance(evidence, dict) or evidence.keys() != {"bundle", "camp_available", "complete"}
                or type(evidence["camp_available"]) is not bool or type(evidence["complete"]) is not bool):
            raise BridgeError("invalid_preparation")
        self.bridge.validate_bundle(evidence["bundle"], self.bridge.knowledge.bundle_goal)
        parts = evidence["bundle"]["parts"]
        if (len(parts) != 2 or parts[0]["goal"] != TARGET or parts[0]["intent"] != "world"
                or parts[1]["intent"] != "tracking" or not parts[0].get("materials")
                or any(("camp" in row) != (tool == "camp" and evidence["camp_available"])
                       for row in parts[0]["materials"])):
            raise BridgeError("invalid_preparation")

    def exchange(self, data):
        knowledge = self.bridge.knowledge
        if not isinstance(data, dict) or not isinstance(data.get("kind"), str) or data["kind"] not in FIELDS:
            raise BridgeError("invalid_message")
        kind, scope = data["kind"], data.get("scope")
        if (data.keys() != BASE | FIELDS[kind] or data["protocol_version"] != 4
                or data["mod_version"] != knowledge.mod_version or data["content_rev"] != knowledge.revision
                or not string(data["request_id"], 96, True) or not isinstance(scope, dict)
                or scope.keys() != {"actor", "load", "shard", "window"} or not count(scope["window"])
                or not all(string(scope[key], 96, True) for key in ("actor", "load", "shard"))):
            raise BridgeError("invalid_scope")
        base = {key: data[key] for key in BASE - {"kind"}}
        digest = hashlib.sha256(json.dumps(base, sort_keys=True).encode()).hexdigest()
        run = secrets.token_hex(16) if kind == "start" else data["run_id"]
        if not string(run, 32, True) or len(run) != 32:
            raise BridgeError("invalid_run")
        now = self.clock()
        with self.lock, self.claims:
            db = self.claims
            for (expired,) in db.execute("SELECT id FROM prep_runs WHERE expires<=?", (now,)).fetchall():
                self.saver.delete_thread(expired)
            db.execute("DELETE FROM prep_runs WHERE expires<=?", (now,))
            if kind == "start":
                if data["target"] != TARGET or db.execute("SELECT count(*) FROM prep_runs").fetchone()[0] >= MAX_JOBS:
                    raise BridgeError("invalid_target_or_busy")
                db.execute("INSERT INTO prep_runs VALUES(?,?,?,?)", (run, digest, "running", now + PLAN_SECONDS))
                payload = {"deadline": now + PLAN_SECONDS}
            else:
                row = db.execute("SELECT phase FROM prep_runs WHERE id=? AND scope=?", (run, digest)).fetchone()
                if not row or row[0] not in ("world", "camp", "confirm:world", "confirm:camp"):
                    raise BridgeError("stale_run")
                phase = row[0]
                if (kind == "confirm" and (not phase.startswith("confirm:") or data["approved"] is not True)
                        or kind == "tool_result" and (phase.startswith("confirm:") or data["tool"] != phase)):
                    raise BridgeError("invalid_phase")
                self.validate_evidence(data["evidence"], phase.split(":")[-1])
                if db.execute("UPDATE prep_runs SET phase='running' WHERE id=? AND phase=?", (run, phase)).rowcount != 1:
                    raise BridgeError("stale_run")
                payload = Command(resume=data["evidence"])
        config = {"configurable": {"thread_id": run}, "recursion_limit": 16}
        try:
            result = self.graph.invoke(payload, config, durability="sync")
        except BridgeError as error:
            return {**base, "run_id": run, "kind": "error", "status": str(error)}
        except Exception:
            return {**base, "run_id": run, "kind": "error", "status": "graph_error"}
        wait = result.get("__interrupt__")
        reply = {**base, "run_id": run, "trace": result["trace"]}
        phase = "done"
        if wait:
            event = wait[0].value
            reply.update(event)
            if event["kind"] == "candidate":
                phase = "confirm:" + result["used"][-1]
                reply.update(first=result["first"], trace=result["trace"] + ["interrupt:confirm"])
            else:
                phase = event["tool"]
        else:
            reply.update(kind="result", status=result["status"], first=result.get("first"))
        with self.lock, self.claims:
            now = self.clock()
            expires = now + (CONFIRM_SECONDS if phase.startswith("confirm:") else 0)
            if self.claims.execute("""UPDATE prep_runs SET phase=?, expires=CASE WHEN ? THEN expires ELSE ? END
                    WHERE id=? AND phase='running' AND expires>?""",
                    (phase, phase in ("world", "camp"), expires, run, now)).rowcount != 1:
                raise BridgeError("stale_run")
        return reply
