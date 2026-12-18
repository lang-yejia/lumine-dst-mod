"""Local v6 limits, bounded diagnostics and optional OTLP JSON file export."""
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from threading import Lock
from time import monotonic
from uuid import uuid4


def integer(key, default, low, high):
    name = "PAIMON_V6_" + key
    try:
        value = int(os.getenv(name, str(default)))
        if low <= value <= high:
            return value
    except ValueError:
        pass
    raise ValueError("Invalid " + name)


@dataclass(frozen=True)
class Settings:
    parallel: int
    starts: int
    rounds: int
    tools: int
    seconds: int
    model_seconds: int
    tokens: int
    cache: int
    log_mb: int
    spans: bool

    @classmethod
    def load(cls):
        return cls(integer("PARALLEL", 2, 1, 4), integer("STARTS_PER_MIN", 20, 1, 120),
                   integer("ROUNDS", 7, 1, 7), integer("TOOLS", 8, 0, 8),
                   integer("SECONDS", 65, 1, 65), integer("MODEL_SECONDS", 18, 1, 18),
                   integer("TOKEN_BUDGET", 0, 0, 1000000), integer("CACHE", 48, 0, 120),
                   integer("LOG_MB", 4, 1, 32), bool(integer("SPANS", 0, 0, 1)))


class LocalLog(RotatingFileHandler):
    def handleError(self, record):
        # Logging's default diagnostic includes the record and the local file path.
        self.failed = True


def span(row):
    root = row["event"] in ("finish", "aborted")
    end = row["ts_ms"] * 1_000_000
    duration = row["elapsed_ms"] if root else row["duration_ms"]
    parent = row["run_id"][:16]
    data = dict(traceId=row["run_id"], spanId=parent if root else uuid4().hex[:16],
                name="paimon." + row["event"], kind=1, endTimeUnixNano=str(end),
                startTimeUnixNano=str(end - duration * 1_000_000),
                status={"code": 2 if row.get("error") else 1})
    if not root:
        data["parentSpanId"] = parent
    return {"resourceSpans": [{"scopeSpans": [{"scope": {"name": "paimon.v6"}, "spans": [data]}]}]}


class Diagnostics(ExitStack):
    """Only internal event names and fixed counters become metric keys."""
    def __init__(self, path, config):
        super().__init__()
        self.path, self.config = path, config
        self.lock = Lock()
        self.since = monotonic()
        self.events = Counter()
        self.totals = Counter()
        self.output = self.export = None

    def __enter__(self):
        def open_log(path):
            handler = LocalLog(path, maxBytes=self.config.log_mb * 1024**2, backupCount=2, encoding="utf8")
            handler.failed = False
            self.callback(handler.close)
            return handler
        try:
            self.output = open_log(self.path)
            if self.config.spans:
                self.export = open_log(self.path.with_name(self.path.name + ".otlp.jsonl"))
        except OSError:
            self.close()
            raise
        return self

    def count(self, key):
        with self.lock:
            self.totals[key] += 1

    def snapshot(self):
        with self.lock:
            return dict(uptime_s=int(monotonic()-self.since), events=dict(self.events), totals=dict(self.totals),
                        log_error=any(h.failed for h in (self.output, self.export) if h))

    def record(self, row):
        event = row["event"]
        with self.lock:
            self.events[event] += 1
            if event == "model_attempt":
                self.totals["model_ms"] += row["duration_ms"]
                self.totals["usage_" + row["usage_state"]] += 1
                if row["error"]:
                    self.totals["model_errors"] += 1
            if event in ("model_attempt", "late_usage"):
                for key in ("input_tokens", "output_tokens"):
                    if row[key] is not None:
                        self.totals["reported_" + key] += row[key]
                        self.totals[key + "_reports"] += 1
            if event == "finish":
                self.totals["run_ms"] += row["elapsed_ms"]
                self.totals["tool_calls"] += row["tools_used"]
        self._emit(self.output, row)
        if self.export and event in ("finish", "aborted", "tool_end", "model_attempt"):
            self._emit(self.export, span(row))

    @staticmethod
    def _emit(handler, data):
        if handler.stream is None:
            return  # No reopening a closed file for a late worker result during shutdown.
        message = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        handler.handle(logging.LogRecord("v6", logging.INFO, "", 0, message, (), None))
