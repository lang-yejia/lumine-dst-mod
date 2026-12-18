"""One selected v6 backend. Scheduling and breaker state belong to the integrated loop."""
import asyncio
from hashlib import sha256
import json
import socket
from threading import Event
from time import monotonic
from types import SimpleNamespace

import httpx

from evidence import Rejected
from graph_runtime import model_settings
from runtime import SKILL, Luna, action_schema, elapsed, parse_action


class Compatible:
    provider = "compatible"

    def __init__(self, http):
        base, self.model, self.key = model_settings()
        self.endpoint = base + "/chat/completions"
        self.http = http

    def invoke_result(self, payload, timeout):
        body = dict(model=self.model, temperature=0, max_tokens=1100, stream=False,
                    messages=[dict(role="system", content=SKILL),
                              dict(role="user", content=json.dumps(payload, ensure_ascii=False))],
                    response_format=dict(type="json_schema", json_schema=dict(
                        name="paimon_action", strict=True, schema=action_schema(payload))))
        headers = {"Authorization": "Bearer " + self.key}
        deadline = monotonic() + timeout
        with self.http.stream("POST", self.endpoint, headers=headers, json=body,
                              timeout=timeout, follow_redirects=False) as result:
            result.raise_for_status()
            buffer = bytearray()
            for chunk in result.iter_bytes():
                if monotonic() >= deadline:
                    raise TimeoutError
                if len(buffer) + len(chunk) > 65536:
                    raise ValueError("oversized_response")
                buffer.extend(chunk)
        data = json.loads(buffer)
        choices = data.get("choices")
        content = None
        if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict):
            choice = choices[0]
            msg = choice.get("message")
            if (choice.get("finish_reason") == "stop" and isinstance(msg, dict)
                    and msg.get("role") == "assistant" and not msg.get("refusal") and not msg.get("tool_calls")):
                content = msg.get("content")
        return SimpleNamespace(content=content, usage=data.get("usage"))


def usage(result):
    values = getattr(result, "usage", None)
    def read(key, alias):
        value = values.get(key, values.get(alias)) if isinstance(values, dict) else None
        return value if type(value) is int and 0 <= value <= 10**9 else None
    return dict(input_tokens=read("input_tokens", "prompt_tokens"),
                output_tokens=read("output_tokens", "completion_tokens"))


def transient_connect(exc):
    # Only a failed TCP/DNS connection, never HTTP responses, TLS errors, reads, writes or timeouts.
    if not isinstance(exc, httpx.ConnectError):
        return False
    for _ in range(5):
        if isinstance(exc, (ConnectionRefusedError, ConnectionResetError)):
            return True
        if isinstance(exc, socket.gaierror) and exc.errno == socket.EAI_AGAIN:
            return True
        exc = exc.__cause__ or exc.__context__
        if exc is None:
            break
    return False


class ModelGateway:
    def __init__(self, backend, config):
        self.backend, self.config = backend, config
        self.provider = backend.provider
        self.model = self.provider + "-" + sha256(backend.model.encode()).hexdigest()[:12]
        self.active = self.failures = 0
        self.open_until = 0
        self.probing = False

    def state(self):
        return ("open" if self.open_until > monotonic() else
                "half_open" if self.open_until else "closed")

    def _record(self, turn, started, result, error):
        tokens = usage(result)
        totals = turn.model_usage
        unbilled = error == "connect_failed" or self.provider == "simulation"
        if not unbilled:
            for key, value in tokens.items():
                if value is None:
                    totals["unknown_usage"] = True
                else:
                    totals[key] = totals.get(key, 0) + value
        duration = elapsed(started)
        totals["model_ms"] = totals.get("model_ms", 0) + duration
        state = ("simulation" if self.provider == "simulation" else "not_sent" if unbilled else
                 "reported" if None not in tokens.values() else "incomplete")
        turn.log("model_attempt", duration_ms=duration, error=error, usage_state=state, **tokens)

    async def _attempt(self, turn, payload, deadline):
        started = monotonic()
        stop = Event()
        def invoke():
            remaining = deadline - monotonic()
            if stop.is_set() or remaining <= 0:
                raise TimeoutError
            if isinstance(self.backend, Luna):
                return self.backend.invoke_result(payload, remaining, cancelled=stop.is_set)
            if hasattr(self.backend, "invoke_result"):
                return self.backend.invoke_result(payload, remaining)
            return SimpleNamespace(content=self.backend.invoke(payload, remaining))

        def done(future):
            # A cancelled waiter does not release capacity until the synchronous request exits.
            self.active -= 1
            if not future.cancelled() and future.exception() is None and stop.is_set():
                tokens = usage(future.result())
                if any(n is not None for n in tokens.values()):
                    turn.log("late_usage", **tokens)

        future = asyncio.get_running_loop().run_in_executor(None, invoke)
        self.active += 1
        future.add_done_callback(done)
        turn.model_usage["attempts"] += 1
        result, error = None, "model_unavailable"
        try:
            async with asyncio.timeout(max(0, deadline - monotonic())):
                result = await asyncio.shield(future)
            if monotonic() >= deadline:
                raise TimeoutError
            if not isinstance(result.content, str) or len(result.content) > 8192:
                error = "invalid_plan"
                raise Rejected(error)
            plan = parse_action(result.content, payload)
            error = None
            return plan
        except asyncio.CancelledError:
            stop.set()
            error = "total_timeout" if monotonic() >= turn.start + turn.limits.timeout_s else "cancelled"
            raise
        except (TimeoutError, httpx.TimeoutException):
            stop.set()
            error = "model_timeout"
            raise Rejected(error) from None
        except httpx.ConnectError as exc:
            error = "connect_failed" if transient_connect(exc) else "model_unavailable"
            raise Rejected(error) from None
        except Rejected as exc:
            error = str(exc)
            raise
        except Exception:
            raise Rejected(error) from None
        finally:
            self._record(turn, started, result, error)

    async def complete(self, turn, payload):
        totals = turn.model_usage
        totals.setdefault("attempts", 0)
        totals.setdefault("retries", 0)
        limit = self.config.tokens
        if limit and self.provider != "simulation":
            if totals.get("unknown_usage"):
                raise Rejected("usage_unknown")
            if totals.get("input_tokens", 0) + totals.get("output_tokens", 0) >= limit:
                raise Rejected("token_budget")
        deadline = min(turn.start + turn.limits.timeout_s, monotonic() + turn.limits.model_timeout_s)
        for attempt in range(2):
            if monotonic() >= deadline:
                raise Rejected("model_timeout")
            if self.state() == "open" or self.probing or (self.open_until and self.active):
                raise Rejected("circuit_open")
            if self.active >= self.config.parallel:
                raise Rejected("model_busy")
            probe = self.state() == "half_open"
            if probe:
                self.probing = True
            try:
                plan = await self._attempt(turn, payload, deadline)
            except Rejected as exc:
                self.failures += 1
                if probe or self.failures >= 3:
                    self.open_until = monotonic() + 30
                    turn.log("circuit_open")
                elif (not attempt and str(exc) == "connect_failed" and not totals["retries"]
                      and deadline - monotonic() > .5):
                    totals["retries"] += 1
                    turn.log("retry", error="connect_failed")
                    await asyncio.sleep(.15)
                    continue
                raise
            else:
                if probe or not self.open_until:
                    self.failures = self.open_until = 0
                if probe:
                    turn.log("circuit_restored")
                return plan
            finally:
                if probe:
                    self.probing = False
