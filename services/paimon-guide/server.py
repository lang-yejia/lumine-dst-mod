"""Loopback HTTP service for the Lumine Paimon guide."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import site
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    for name in ("paimon-mcp", "paimon-chatgpt"):
        site.addsitedir(str(here.parents[1] / ".tools" / name))
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING"):
        os.environ[name] = "false"

from bridge import Bridge, BridgeError, MAX_BYTES
from agent import Agent
from knowledge import Knowledge

VERSION = 1
PORT = 17654
MAX_BODY = 16_384
GOALS = {
    "upgrade": ("折叠工具", "精制", "锯片", "多用斧镐", "multitool", "upgrade"),
    "ruins": ("远古", "祭坛", "遗迹", "ruins"),
    "caves": ("下洞", "洞穴", "地下", "cave"),
    "first_night": ("第一夜", "夜晚", "火把", "天黑", "照明", "dark", "night"),
}
FOLLOWUP = ("那", "继续", "还缺", "下一步", "where", "continue")
STEPS = {
    "unknown": "派蒙没查到当前版本的配方。",
    "ineligible": "当前角色还不能学习这个配方。",
    "technology": "先到对应的原型制作站，再检查材料。",
    "equipped": "装备栏里的材料要先卸回背包。",
    "materials": "清单还缺材料。打开指南看看获取线索。",
    "ready": "当前制作条件已满足，可以打开制作栏。",
    "owned": "你已经带着成品。制作目标会在实际制作后完成。",
    "complete": "这一步已经完成啦。",
    "light": "派蒙建议先带一盏有燃料的光源。",
    "ready_for_night": "照明准备好啦，入夜前记得点亮它。",
    "wait_for_dawn": "照明已经准备好了，等到天亮再继续。",
    "supplies": "先带上能吃的补给再走。",
    "enter_cave": "准备好后，从洞穴入口下洞。",
    "find_cave": "可以探索地表并留意石头封住的洞穴入口。",
    "find_ruins": "在洞穴里留意遗迹地形和远古祭坛。",
    "reach_ruins": "附近有去过的远古祭坛，可以让派蒙指向。",
}
SYSTEM_PROMPT = """你是《饥荒联机版》莹 Mod 中的派蒙旅途向导。
目标仅限 upgrade、first_night、caves、ruins。可理解别名和追问。
请返回 JSON 对象，字段 goal 为目标 ID 或 null，text 为简短中文建议（最多 160 字）。
游戏实时 facts 是权威数据，sources 是参考资料。可选择一个目标来请求对应 facts。
理解玩家的问题或作澄清。事实不足就直接说不确定。不要补造配方、数量、解锁、坐标或已执行操作。
禁止声称已经移动玩家、制作物品或修改存档。玩家可以自行使用游戏界面按钮。
如果没有匹配目标，goal 为 null，并说明目前支持的四类指引。"""


class RequestError(ValueError):
    """An invalid request or incompatible protocol."""


def validate(payload):
    if not isinstance(payload, dict) or type(payload.get("version")) is not int or payload["version"] != VERSION:
        raise RequestError("unsupported_version")
    for key, limit in (("request_id", 64), ("session_id", 128), ("question", 600)):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip() or len(value.encode("utf-8")) > limit:
            raise RequestError("invalid_" + key)
    kind, round_number = payload.get("kind"), payload.get("round")
    if type(round_number) is not int or (kind, round_number) not in (("ask", 0), ("facts", 1), ("facts", 2)):
        raise RequestError("invalid_round")
    for key in ("candidate", "previous_goal", "active_goal"):
        value = payload.get(key)
        if value is not None and (not isinstance(value, str) or value not in GOALS):
            raise RequestError("invalid_goal")
    facts = payload.get("facts")
    if facts is not None and (not isinstance(facts, dict) or facts.get("id") not in tuple(GOALS)):
        raise RequestError("invalid_facts")


def mock_answer(payload):
    question = payload["question"].lower()
    goal = next((key for key, terms in GOALS.items() if any(term in question for term in terms)), None)
    if goal is None and any(term in question for term in FOLLOWUP):
        goal = payload.get("previous_goal") or payload.get("active_goal")
    if goal is None:
        return None, "派蒙可以帮你查折叠工具、第一夜、下洞准备和远古祭坛。你想先看哪个？"
    return goal, STEPS.get((payload.get("facts") or {}).get("step"), "先看看游戏里的下一步。")


class ChatProvider:
    def __init__(self):
        base = os.environ.get("PAIMON_AI_BASE_URL", "").rstrip("/")
        url = urlsplit(base)
        self.model = os.environ.get("PAIMON_AI_MODEL", "").strip()
        if not self.model or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise SystemExit("Configure PAIMON_AI_BASE_URL and PAIMON_AI_MODEL before starting model mode.")
        if url.scheme != "https" and (url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost", "::1"}):
            raise SystemExit("Use HTTPS for hosted providers, or HTTP for a local provider.")
        self.endpoint = base + "/chat/completions"
        self.api_key = os.environ.get("PAIMON_AI_API_KEY", "")

    def __call__(self, payload):
        context = {key: payload.get(key) for key in (
            "question", "mod_version", "active_goal", "previous_goal", "candidate", "facts", "sources", "previous_turn"
        )}
        data = {
            "model": self.model, "temperature": 0.2, "max_tokens": 300,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        request = urllib.request.Request(self.endpoint, data=json.dumps(data).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=6) as response:
            content = json.loads(response.read(65_536))["choices"][0]["message"]["content"]
        result = json.loads(content)
        return result.get("goal"), result["text"]


class GuideService:
    def __init__(self, mode="mock", provider=None):
        self.mode = mode
        self.provider = provider or (mock_answer if mode == "mock" else ChatProvider())

    def answer(self, payload):
        validate(payload)
        goal, text = self.provider(payload)
        if goal is not None and (not isinstance(goal, str) or goal not in GOALS):
            raise RequestError("unregistered_model_goal")
        tags = {key: payload[key] for key in ("version", "session_id", "request_id")}
        facts = payload.get("facts") or {}
        if goal is not None and facts.get("id") != goal and payload["round"] < 2:
            return {**tags, "kind": "needs_facts", "goal": goal}
        if not isinstance(text, str) or not text.strip():
            raise RequestError("invalid_model_text")
        # Bound the UTF-8 payload without splitting multi-byte letters for the game RPC.
        text = text.strip().encode("utf-8")[:720].decode("utf-8", errors="ignore")
        result = {**tags, "kind": "answer", "mode": self.mode, "text": text}
        if goal is not None:
            result["goal"] = goal
        return result


def StrictObject(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BridgeError("duplicate_field")
        result[key] = value
    return result


def Handler(service, bridge=None, agent=None, mode=None, preparation=None, handbook=None, integrated=None):
    class RequestHandler(BaseHTTPRequestHandler):
        def send_json(self, status, data):
            body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.local_request():
                self.send_json(403, {"error": "invalid_origin"})
            elif self.path in ("/ready", "/metrics"):
                data = integrated.status() if integrated else {"ready": False}
                if self.path == "/metrics" and integrated:
                    data.update(integrated.trace.snapshot())
                self.send_json(503 if self.path == "/ready" and not data["ready"] else 200, data)
            elif self.path == "/health":
                data = {"version": VERSION, "mode": mode or service.mode}
                if bridge:
                    data.update(bridge_protocol=2, content_rev=bridge.knowledge.revision)
                if agent:
                    data["analysis_protocol"] = 3
                    data["analysis_counts"] = agent.diagnostics()
                if preparation:
                    data["preparation_protocol"] = 4
                if integrated:
                    data["agent_protocol"] = 6
                if handbook:
                    data["handbook_protocol"] = 5
                    data["handbook"] = {"entries": len(handbook.knowledge.documents),
                                        "dense": handbook.retriever.encoder is not None,
                                        "rerank": handbook.retriever.reranker is not None}
                self.send_json(200, data)
            else:
                self.send_json(404, {"error": "route_not_found"})

        def do_POST(self):
            if not self.local_request():
                self.send_json(403, {"error": "invalid_origin"})
                return
            if self.path == "/v2/exchange" and bridge:
                self.exchange(bridge)
                return
            if self.path == "/v3/exchange" and agent:
                self.exchange(agent)
                return
            if self.path == "/v4/prepare" and preparation:
                self.exchange(preparation)
                return
            if self.path == "/v5/handbook" and handbook:
                self.exchange(handbook)
                return
            if self.path == "/v6/agent" and integrated:
                self.exchange(integrated)
                return
            if self.path != "/v1/guide":
                self.send_json(404, {"error": "route_not_found"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_BODY:
                    self.send_json(413, {"error": "invalid_payload_size"})
                    return
                self.connection.settimeout(8)
                payload = json.loads(self.rfile.read(size))
                self.send_json(200, service.answer(payload))
            except RequestError as error:
                self.send_json(400, {"error": str(error)})
            except (urllib.error.URLError, TimeoutError):
                self.send_json(503, {"error": "model_unavailable"})
            except (UnicodeError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                self.send_json(422, {"error": "invalid_data"})
            except (BrokenPipeError, ConnectionResetError):
                pass

        def local_request(self):
            host = self.headers.get_all("Host", [])
            allowed = {"127.0.0.1", "localhost"}
            allowed |= {f"{name}:{self.server.server_port}" for name in allowed}
            return len(host) == 1 and host[0].lower() in allowed and self.headers.get("Origin") is None

        def exchange(self, exchange):
            encoding = self.headers.get_content_type()
            if encoding not in {"application/json", "text/plain", "application/x-www-form-urlencoded"}:
                self.send_json(415, {"error": "unsupported_media_type"})
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit()
                        or self.headers.get("Transfer-Encoding") is not None):
                    self.send_json(400, {"error": "invalid_framing"})
                    return
                size = int(lengths[0])
                if not 0 < size <= MAX_BYTES:
                    self.send_json(413, {"error": "invalid_payload_size"})
                    return
                self.connection.settimeout(2)
                payload = self.rfile.read(size)
                if len(payload) != size:
                    raise BridgeError("truncated_payload")
                data = json.loads(payload.decode("utf-8"), object_pairs_hook=StrictObject)
                self.send_json(200, exchange.exchange(data))
            except (BrokenPipeError, ConnectionResetError):
                pass
            except BridgeError as error:
                status = {"busy": 409, "rate_limited": 429, "agent_unavailable": 503}.get(str(error), 400)
                self.send_json(status, {"error": str(error)})
            except (TimeoutError, ValueError, TypeError, RecursionError):
                self.send_json(400, {"error": "invalid_data"})

        def log_message(self, format, *args):
            pass

    return RequestHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("mock", "model", "chatgpt"), default="mock")
    auth = parser.add_mutually_exclusive_group()
    auth.add_argument("--login", action="store_true", help="Open official ChatGPT plan authorization in the browser")
    auth.add_argument("--logout", action="store_true", help="Disconnect the local ChatGPT session")
    auth.add_argument("--list-models", action="store_true", help="List models available to the authorized ChatGPT account")
    parser.add_argument("--chatgpt-model", help="Select a model from the signed-in ChatGPT account")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--agent-trace", type=Path)
    parser.add_argument("--container", action="store_true", help="Docker only, publish on host loopback")
    args = parser.parse_args()
    if args.container and (not Path("/.dockerenv").is_file() or args.mode == "chatgpt" or args.port != PORT):
        parser.error("Container mode requires Docker, port 17654 and mock or model mode")
    if args.mode != "chatgpt" and (args.login or args.logout or args.list_models or args.chatgpt_model):
        parser.error("--login, --logout, --list-models and --chatgpt-model require --mode chatgpt")
    with ExitStack() as stack:
        knowledge = Knowledge()
        stack.callback(knowledge.connection.close)
        provider = None
        if args.mode == "model":
            from graph_runtime import GraphProvider
            provider = GraphProvider(knowledge)
        elif args.mode == "chatgpt":
            model = configure_chatgpt(stack, args)
            if model is None:
                return
            from graph_runtime import GraphProvider
            provider = GraphProvider(knowledge, model=model)
        bridge, agent = Bridge(knowledge), Agent(knowledge, provider=provider)
        if agent.executor:
            stack.callback(agent.executor.shutdown, cancel_futures=True)
        service = GuideService("mock" if args.mode == "chatgpt" else args.mode)
        import sqlite3
        preparation = None
        try:
            from preparation import Preparation
            preparation = Preparation(knowledge, model=provider.model if provider else None)
            stack.callback(preparation.close)
        except (ImportError, OSError, sqlite3.Error):
            print("Preparation disabled. Check SQLite and local data permissions.", flush=True)
        from handbook_answer import Handbook
        handbook = Handbook(knowledge, model=provider.model if provider else None)
        stack.callback(handbook.close)
        if handbook.retriever.errors:
            print("Handbook fallback. Check resources and index revision.", flush=True)
        integrated = None
        try:
            from integrated import Demo, Integrated, Luna
            if args.mode == "model":
                import httpx
                from model_gateway import Compatible
                backend = Compatible(stack.enter_context(httpx.Client(trust_env=False, follow_redirects=False)))
            elif args.mode == "chatgpt":
                backend = Luna(provider.model)
            else:
                backend = Demo()
            integrated = Integrated(knowledge, backend, args.agent_trace)
            stack.callback(integrated.close)
        except (ImportError, OSError, RuntimeError):
            print("Integrated agent disabled. Check local MCP dependencies and trace permissions.", flush=True)
        except ValueError:
            raise SystemExit("Invalid v6 settings. Check PAIMON_V6_* ranges and trace location.") from None
        bind = "0.0.0.0" if args.container else "127.0.0.1"
        server = stack.enter_context(ThreadingHTTPServer((bind, args.port),
                                     Handler(service, bridge, agent, args.mode, preparation, handbook, integrated)))
        print(f"Paimon guide listening on http://127.0.0.1:{server.server_port} ({args.mode})", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def configure_chatgpt(stack, args):
    try:
        import httpx
        import jwt
        from filelock import Timeout
        from chatgpt_login import LocalAccount, SignInError, local_sign_in, local_sign_out
        from chatgpt_model import ChatGPTPlanModel, list_models
    except ImportError as error:
        raise SystemExit("请先安装 services/paimon-guide/requirements-chatgpt.txt。") from error
    http = stack.enter_context(httpx.Client(timeout=8, follow_redirects=False))
    try:
        account = LocalAccount()
        if args.logout:
            revoked = local_sign_out(account, http)
            print("已退出派蒙的 ChatGPT 登录。" if revoked else
                  "已清除本机登录。请在 ChatGPT 设置中断开派蒙连接，以完成撤销。", flush=True)
            return None
        if args.login:
            local_sign_in(account, http)
            print("已收到并保存 ChatGPT 套餐授权。", flush=True)
        if args.list_models:
            for slug, label in list_models(account, http).items():
                print(f"{slug}  {label}")
            return None
        model = ChatGPTPlanModel(account, http, args.chatgpt_model)
        print("派蒙将使用已授权的 ChatGPT 套餐模型。", flush=True)
        return model
    except SignInError as error:
        raise SystemExit(str(error)) from None
    except Timeout:
        raise SystemExit("派蒙已有登录或退出流程在运行。") from None
    except httpx.HTTPStatusError as error:
        raise SystemExit(f"OpenAI 服务返回 HTTP {error.response.status_code}。请确认套餐授权和可用额度。") from None
    except (httpx.HTTPError, jwt.PyJWTError, OSError, KeyError, ValueError, TypeError):
        raise SystemExit("未能完成 ChatGPT 连接。请确认 OpenAI 服务可访问，再从本机向导重试。") from None


if __name__ == "__main__":
    main()
