"""Host-only SQLite preferences and bounded, process-local conversational references."""
from collections import deque
from hashlib import sha256
import json
import sqlite3
from uuid import uuid4

HISTORY_LIMIT = 1600
INPUT_LIMIT = 12000
APP_ID = 0x5041494D


def size(data):
    return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")))


class Denied(Exception):
    """Public codes only. Never echo user-supplied values into a trace."""


class Store:
    def __init__(self, path, player, world, kb):
        self.kb = kb
        self.scope = sha256(json.dumps([player, world]).encode()).hexdigest()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=2)
        try:
            self.db.execute("PRAGMA trusted_schema=OFF")
            self.db.execute("PRAGMA secure_delete=ON")
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                app = self.db.execute("PRAGMA application_id").fetchone()[0]
                if not app and not version and not self.db.execute("SELECT 1 FROM sqlite_master").fetchone():
                    self.db.execute("""CREATE TABLE memories(
                        scope TEXT PRIMARY KEY, epoch TEXT NOT NULL,
                        goal TEXT, revision TEXT, style TEXT CHECK(style IN ('brief','detailed')))""")
                    self.db.execute(f"PRAGMA application_id={APP_ID}")
                    self.db.execute("PRAGMA user_version=1")
                elif (app, version) != (APP_ID, 1):
                    raise Denied("incompatible_database")
                self.db.execute("SELECT scope, epoch, goal, revision, style FROM memories LIMIT 0")
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def epoch(self):
        row = self.db.execute("SELECT epoch FROM memories WHERE scope=?", (self.scope,)).fetchone()
        return row[0] if row else None

    def view(self):
        row = self.db.execute("SELECT goal, revision, style FROM memories WHERE scope=?", (self.scope,)).fetchone()
        goal, rev, style = row or (None, None, None)
        result = dict(goal=None, style=style if style in ("brief", "detailed") else None, stale=False)
        if goal is not None:
            if rev == self.kb.revision and goal in self.kb.documents:
                result["goal"] = dict(source_id=goal, title=self.kb.documents[goal]["title"], content_rev=rev)
            else:
                result["stale"] = True
        return result

    def change(self, op, key, value, approved, epoch):
        if op not in ("save", "forget", "clear") or (op != "clear" and key not in ("style", "goal")):
            raise Denied("invalid_operation")
        if op == "save":
            if key == "style" and value not in ("brief", "detailed"):
                raise Denied("invalid_style")
            if key == "goal" and (not isinstance(value, str) or value not in approved or value not in self.kb.documents):
                raise Denied("unverified_goal")
        else:
            value = None
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if epoch != self.epoch():
                raise Denied("memory_changed")
            if op == "clear":
                self.db.execute("DELETE FROM memories WHERE scope=?", (self.scope,))
            else:
                self.db.execute("INSERT OR IGNORE INTO memories(scope,epoch) VALUES(?,?)",
                                (self.scope, uuid4().hex))
                if key == "goal":
                    self.db.execute("UPDATE memories SET goal=?,revision=?,epoch=? WHERE scope=?",
                                    (value, self.kb.revision if value else None, uuid4().hex, self.scope))
                else:
                    self.db.execute("UPDATE memories SET style=? WHERE scope=?", (value, self.scope))


class Working:
    """Four compact events plus a pinned topic or pending clarification. No cached observations."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.recent = deque(maxlen=4)
        self.focus = None
        self.pending = None
        self.compressed = 0
        self.private = False

    def approved(self):
        return {key for row in [*self.recent, self.focus or {}] for key in row.get("entries", {})}

    def remember(self, result, evidence, question, reply, private):
        status = result["status"]
        if status == "fallback":
            return
        rows = [r for r in evidence if r["source_id"] in result["sources"]]
        event = dict(status=status, entries={r["source_id"]: r["title"] for r in rows if "text" in r},
                     items=[r["item_id"] for r in rows if "item_id" in r])
        if len(self.recent) == self.recent.maxlen:
            self.compressed += 1
        self.recent.append(event)
        if status != "chat":
            self.private = private
        if status == "clarify":
            self.pending = dict(request=question[:240], clarification=reply[:180])
            self.focus = None
        elif status != "chat":
            self.pending = None
            self.focus = event if rows else None

    def context(self, include_pending=False):
        if include_pending and self.pending:
            history = [dict(pending=self.pending)]
        else:
            history = [self.focus] if self.focus else []
        if size(history) > HISTORY_LIMIT:
            return [dict(ambiguous=True)]
        return history


def fit(payload):
    """Preserve the question, current facts and evidence IDs before retrieval metadata."""
    if size(payload) <= INPUT_LIMIT:
        return payload
    observations = []
    for row in payload["observations"]:
        if "candidates" in row:
            row = {"candidates": [c["source_id"] for c in row["candidates"]]}
        elif "ref" in row:
            row = {k: v for k, v in row.items() if k not in ("content_rev", "mod_version", "jump", "source", "path")}
        observations.append(row)
    payload = dict(payload, observations=observations)
    if size(payload) > INPUT_LIMIT:
        payload["history"] = []
    if size(payload) > INPUT_LIMIT:
        raise Denied("context_budget")
    return payload
