"""Responses transport for the ChatGPT plan authorized by the local player."""

from time import monotonic
from types import SimpleNamespace

from httpx_sse import connect_sse

from chatgpt_login import API, SignInError


def list_models(account, http):
    headers = {"Authorization": "Bearer " + account.access_token(http)}
    data = http.get(API + "/models", headers=headers).raise_for_status().json()
    return {item["slug"]: item["display_name"] for item in data.get("models", [])
            if item.get("visibility") == "list" and item.get("slug") and item.get("display_name")}


def completed_text(event):
    for item in reversed((event.get("response") or {}).get("output") or []):
        if item.get("type") == "message" and item.get("role") == "assistant":
            parts = item.get("content", [])
            if any(part.get("type") == "refusal" for part in parts):
                return ""
            content = "".join(part["text"] for part in parts if part.get("type") == "output_text")
            if content:
                return content
    return None


class ChatGPTPlanModel:
    def __init__(self, account, http, configured_model=None):
        self.account, self.http = account, http
        models = list_models(account, http)
        if configured_model:
            if configured_model not in models:
                raise SignInError("授权账号没有这个模型。请运行 --list-models 查看可用模型。")
            self.model = configured_model
        else:
            self.model = next((slug for term in ("luna", "nano", "mini") for slug in models
                               if term in slug.lower()), None)
            if self.model is None:
                raise SignInError("授权账号未列出轻量模型。请用 --list-models 查看，再用 --chatgpt-model 指定。")

    def invoke_plan(self, messages, schema):
        return self.invoke_plan_bounded(messages, schema, 8)

    def invoke_plan_bounded(self, messages, schema, timeout, *, cancelled=None):
        return self.invoke(messages, timeout=timeout, cancelled=cancelled, text_format={
            "type": "json_schema", "name": "paimon_query_plan", "strict": True, "schema": schema})

    def invoke(self, messages, *, text_format=None, timeout=8, cancelled=None):
        instructions, player = messages
        deadline = monotonic() + timeout
        headers = {"Authorization": "Bearer " + self.account.access_token(self.http)}
        remaining = deadline - monotonic()
        if cancelled and (cancelled() or remaining <= 0):
            raise TimeoutError
        if remaining <= 0:
            raise SignInError("ChatGPT 规划超时。")
        body = {"model": self.model, "instructions": instructions.content,
                "input": [{"role": "user", "content": player.content}], "store": False, "stream": True}
        if text_format:
            body["text"] = {"format": text_format}
            body["instructions"] += '\n接口要求把计划放在 "plan" 字段内，未选的可选参数填 null。'
        if self.model.startswith("gpt-6-luna"):
            body["reasoning"] = {"effort": "none"}
        chunks, size, final_text = [], 0, None
        output_limit = 1100 if text_format else 500
        with connect_sse(self.http, "POST", API + "/responses", headers=headers,
                         json=body, timeout=remaining) as source:
            source.response.raise_for_status()
            # Some intermediaries omit this header on streaming Responses.
            source.response.headers.setdefault("Content-Type", "text/event-stream")
            for event in source.iter_sse():
                if cancelled and (cancelled() or monotonic() >= deadline):
                    if event.event in {"response.completed", "response.incomplete", "response.failed"}:
                        return SimpleNamespace(content=None, usage=(event.json().get("response") or {}).get("usage"))
                    raise TimeoutError
                if monotonic() >= deadline:
                    raise SignInError("ChatGPT 规划超时。")
                if event.event == "response.output_text.delta":
                    delta = event.json()["delta"]
                    size += len(delta)
                    if size <= output_limit:
                        chunks.append(delta)
                elif event.event == "response.output_text.done":
                    final_text = event.json()["text"]
                elif event.event == "response.completed":
                    completed = event.json()
                    content = completed_text(completed)
                    if content is None:
                        content = final_text
                    if content is None and size <= output_limit:
                        content = "".join(chunks)
                    if not content or len(content) > output_limit:
                        if cancelled:
                            return SimpleNamespace(content=None, usage=(completed.get("response") or {}).get("usage"))
                        raise SignInError("ChatGPT 未返回长度合适的规划。")
                    return SimpleNamespace(content=content, usage=(completed.get("response") or {}).get("usage"))
                elif event.event in {"response.failed", "response.incomplete", "error"}:
                    if cancelled and event.event != "error":
                        return SimpleNamespace(content=None, usage=(event.json().get("response") or {}).get("usage"))
                    break
        raise SignInError("ChatGPT 未返回完整规划。")
