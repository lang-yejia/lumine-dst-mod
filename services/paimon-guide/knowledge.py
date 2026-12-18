"""Search only the active handbook revision using IDs, aliases, and SQLite FTS5."""

import hashlib
import json
from pathlib import Path
import re
import sqlite3
from threading import Lock
import unicodedata


CHUNKS = re.compile(r"[a-z0-9_]+|[\u3400-\u9fff]+")
QUERY_FILLER = frozenset({"下一", "一步", "做什", "什么", "怎么", "如何", "现在", "该怎", "可以",
                          "还缺", "进度", "继续", "我下", "么做", "步做", "么获", "样获"})


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def terms(text):
    tokens = []
    for word in CHUNKS.findall(normalize(text)):
        if word.isascii():
            tokens.append(word)
        elif len(word) > 1:
            tokens.extend(word[index:index + 2] for index in range(len(word) - 1))
    return tokens


class Knowledge:
    def __init__(self, filename=None):
        path = Path(filename) if filename else Path(__file__).with_name("knowledge.json")
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.revision = raw.pop("content_rev")
        digest = hashlib.sha256(json.dumps(raw, ensure_ascii=False, sort_keys=True,
                                           separators=(",", ":")).encode("utf-8")).hexdigest()
        if digest != self.revision or raw["protocol"] != 2:
            raise ValueError("Invalid handbook revision")
        self.mod_version = raw["mod_version"]
        self.dst_build = raw["dst_build"]
        self.query_targets = raw.get("query_targets", {})
        self.bundle_goal = raw["bundle_goal"]
        self.bundle_limit = raw["bundle_limit"]
        self.answer_generation = raw["answer_generation"]
        self.tracking_goals = frozenset(raw["goals"])
        self.goals = self.tracking_goals | frozenset(self.query_targets) | {self.bundle_goal}
        self.tools = raw["tools"]
        self.documents = {row["id"]: row for row in raw["documents"]}
        self.aliases = {goal: tuple(map(normalize, aliases)) for goal, aliases in raw["goal_aliases"].items()}
        self.connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.lock = Lock()
        self.lexicon = {}
        try:
            self.connection.execute("CREATE VIRTUAL TABLE entries USING fts5(id UNINDEXED, names, body)")
            self.fts = True
        except sqlite3.OperationalError:
            self.fts = False
        for row in self.documents.values():
            names = terms(row["id"] + " " + row["title"] + " " + row["terms"])
            body = terms(row["text"])
            self.lexicon[row["id"]] = (set(names), set(body))
            if self.fts:
                self.connection.execute("INSERT INTO entries VALUES(?, ?, ?)",
                                        (row["id"], " ".join(names), " ".join(body)))

    def search(self, question, goal=None, limit=3):
        normalized = normalize(question).strip()
        query = sorted(set(terms(normalized)) - QUERY_FILLER)[:64]
        if not query:
            return []
        ranks = {}
        if self.fts:
            expression = " OR ".join(f'"{word}"' for word in query)
            with self.lock:
                ranks = dict(self.connection.execute(
                    "SELECT id, bm25(entries, 0, 5, 1) FROM entries WHERE entries MATCH ?", (expression,)))
        wanted = set(query)
        route = {"journey_lunar": "lunar", "journey_shadow": "shadow"}.get(goal)
        if not route:
            if any(alias in normalized for alias in self.aliases.get("journey_lunar", ())):
                route = "lunar"
            elif any(alias in normalized for alias in self.aliases.get("journey_shadow", ())):
                route = "shadow"
        results = []
        for key, (names, body) in self.lexicon.items():
            document = self.documents[key]
            exact = normalized in {key, key.split("/", 1)[-1], normalize(document["title"])}
            title = normalize(document["title"])
            name_hits = len(wanted & names)
            body_hits = len(wanted & body)
            if not exact and not name_hits and body_hits < (1 if len(wanted) == 1 else 2):
                continue
            score = (100 if exact else 0) + (22 if title in normalized else 0)
            score += name_hits * 5 + body_hits
            if route and document["jump"]["kind"] == route:
                score += 2
            results.append((-score, ranks.get(key, 0), key))
        return [self.documents[key] for _, _, key in sorted(results)[:limit]]
