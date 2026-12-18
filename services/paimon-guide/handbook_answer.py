"""A read-only handbook reader. The model arranges cited sentences, never game state."""
import json
from pathlib import Path
import re

from bridge import BridgeError, string
from graph_runtime import unique_fields
from handbook_rag import Retriever, supported
from intent_plan import object_schema


LEADS = ["要点", "位置", "条件", "做法", "准备", "注意", "下一步", "用途", "奖励"]
SKILL = Path(__file__).with_name("skills") / "read-handbook" / "SKILL.md"


def sentences(text):
    return [s.strip() for s in re.findall(r"[^。]+。?", text) if s.strip()]


def packet(question, hits):
    rows, lookup = [], {}
    for hit in hits:
        evidence = []
        for offset, line in enumerate(sentences(hit["text"]), 1):
            number = len(lookup) + 1
            lookup[number] = (hit, offset, line)
            evidence.append({"id": number, "text": line})
        rows.append({"title": hit["title"], "path": hit["path"], "source_id": hit["id"], "sentences": evidence})
    return {"question": question, "documents": rows}, lookup


def compose(plan, lookup):
    if (not isinstance(plan, dict) or plan.keys() != {"status", "steps"} or not isinstance(plan["steps"], list)
            or len(plan["steps"]) > 4):
        raise ValueError
    if plan["status"] in ("insufficient", "live") and not plan["steps"]:
        return {"status": plan["status"]}
    if plan["status"] != "answer" or not plan["steps"]:
        raise ValueError
    pages, seen = [], set()
    for step in plan["steps"]:
        if (not isinstance(step, dict) or step.keys() != {"lead", "refs"} or step["lead"] not in LEADS
                or not isinstance(step["refs"], list) or not 1 <= len(step["refs"]) <= 3):
            raise ValueError
        for ref in step["refs"]:
            if type(ref) is not int or ref not in lookup or ref in seen:
                raise ValueError
            seen.add(ref)
            hit, offset, line = lookup[ref]
            if not pages or pages[-1]["source_id"] != hit["id"]:
                pages.append({"source_id": hit["id"], "jump": hit["jump"], "lines": []})
            pages[-1]["lines"].append({"index": offset, "text": line, "lead": step["lead"]})
    return {"status": "answer", "pages": pages}


class Handbook:
    def __init__(self, knowledge, model=None, retriever=None):
        self.knowledge, self.model = knowledge, model
        self.retriever = retriever or Retriever(knowledge)
        self.skill = SKILL.read_text(encoding="utf-8")

    def close(self):
        self.retriever.close()

    def generate(self, data, lookup):
        from langchain_core.messages import HumanMessage, SystemMessage
        step = object_schema({"lead": {"type": "string", "enum": LEADS},
                              "refs": {"type": "array", "minItems": 1, "maxItems": 3,
                                       "items": {"type": "integer", "enum": list(lookup)}}})
        schema = object_schema({"plan": object_schema({
            "status": {"type": "string", "enum": ["answer", "insufficient", "live"]},
            "steps": {"type": "array", "maxItems": 4, "items": step}})})
        messages = [SystemMessage(content=self.skill), HumanMessage(content=json.dumps(data, ensure_ascii=False))]
        if hasattr(self.model, "invoke_plan_bounded"):
            result = self.model.invoke_plan_bounded(messages, schema, 8)
        elif hasattr(self.model, "invoke_plan"):
            result = self.model.invoke_plan(messages, schema)
        else:
            result = self.model.bind(timeout=8, response_format={"type": "json_schema",
                "json_schema": {"name": "handbook", "schema": schema, "strict": True}}).invoke(messages)
        obj = json.loads(result.content, object_pairs_hook=unique_fields)
        if obj.keys() != {"plan"}:
            raise ValueError
        return compose(obj["plan"], lookup)

    def answer(self, question):
        hits = self.retriever.search(question, limit=5)
        info = {"retrieval": hits[0]["mode"] if hits else "lexical",
                "candidates": [hit["id"] for hit in hits]}
        if not supported(question, hits):
            return {**info, "status": "insufficient", "generation": "low_confidence"}
        data, lookup = packet(question, hits)
        if self.model is not None:
            try:
                return {**info, **self.generate(data, lookup), "generation": "model"}
            except Exception:
                reason = "fallback"
        else:
            reason = "mock"
        # Only expose a clearly labelled entry preview when the reader is unavailable.
        top = hits[0]
        return {**info, "status": "excerpt", "generation": reason,
                "pages": [{"source_id": top["id"], "jump": top["jump"], "lines": [
                    {"index": i, "text": line, "lead": "原文"} for i, line in enumerate(sentences(top["text"]), 1)]}]}

    def exchange(self, data):
        if (not isinstance(data, dict) or data.keys() != {"protocol_version", "mod_version", "content_rev",
                "question", "request_id"} or data["protocol_version"] != 5
                or data["content_rev"] != self.knowledge.revision or data["mod_version"] != self.knowledge.mod_version
                or not string(data["request_id"], 96, True) or not string(data["question"], 600)):
            raise BridgeError("invalid_handbook_request")
        return {**{key: value for key, value in data.items() if key != "question"},
                "kind": "handbook", **self.answer(data["question"])}
