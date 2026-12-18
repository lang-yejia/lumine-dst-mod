"""Grounded Chinese composition. Only game-authored evidence can supply claims."""

import re
from pathlib import Path

from bridge import ROUTES, string
from intent_plan import object_schema


SKILL = Path(__file__).with_name("skills") / "compose-guide-answer" / "SKILL.md"
ANCHOR = re.compile(r"\{([1-9][0-9]?)\}")


def answer_schema(packet, config):
    refs = list(range(1, len(packet["evidence"]) + 1))
    return object_schema({"plan": object_schema({
        "first_ref": {"type": ["integer", "null"], "enum": [*refs, None]},
        "paragraphs": {
        "type": "array", "minItems": 1, "maxItems": config["max_pages"],
        "items": object_schema({
            "lead": {"type": ["string", "null"], "enum": [*packet["available_links"], None]},
            "refs": {"type": "array", "minItems": 1, "maxItems": len(refs),
                     "items": {"type": "integer", "enum": refs}},
        }),
    }})})


def build_input(start, plan, evidence, cards, config):
    if not isinstance(cards, list) or not 1 <= len(cards) <= config["max_cards"]:
        return None
    reads, parts = plan["reads"], evidence["parts"]
    if len(reads) != len(parts):
        return None
    for read, part in zip(reads, parts):
        tool = read["tool"]
        target = read.get("target", "tracking" if tool == "tracking" else "routes")
        if tool == "guide" and target in ROUTES:
            target = "query_" + target
        if (part["goal"] != target
                or part["intent"] != {"compare_routes": "compare"}.get(tool, tool)):
            return None
        if tool == "world" and not read.get("camp") and any("camp" in row for row in part.get("materials", [])):
            return None

    required = set()
    entries = []
    for number, card in enumerate(cards, 1):
        if (not isinstance(card, dict) or card.keys() != {"part", "kind", "text", "required"}
                or type(card["part"]) is not int or not 0 <= card["part"] <= len(parts)
                or card["kind"] not in config["kinds"] or type(card["required"]) is not bool
                or not string(card["text"], config["max_card_bytes"])):
            return None
        part = card["part"]
        if part and reads[part - 1]["tool"] == "tracking" and card["kind"] != "live":
            return None
        if part == 0 and ("rank" not in plan or card["kind"] != "progress"):
            return None
        entry = {"id": number, **card}
        if card["kind"] == "handbook":
            read = reads[part - 1]
            if read["tool"] == "world" and (read.get("guide") is False
                                          or not (read.get("guide") or read.get("view"))):
                return None
            reference = parts[part - 1].get("reference")
            if not reference:
                return None
            entry["source"] = reference["source_id"]
        if part and reads[part - 1]["tool"] == "guide" and card["kind"] != "handbook":
            return None
        if (part and reads[part - 1]["tool"] == "materials" and reads[part - 1].get("scope") == "carried"
                and reads[part - 1]["target"] not in ROUTES):
            if "rank" not in plan and card["kind"] not in {"live", "unknown"}:
                return None
        if card["required"]:
            required.add(part)
        entries.append(entry)
    if required != set(range(0 if "rank" in plan else 1, len(parts) + 1)):
        return None
    kinds = {entry["kind"] for entry in entries}
    scoped = {phrase: kind for phrase, kind in config["link_kinds"].items() if kinds == {kind}}
    links = [phrase for phrase in config["links"] if phrase not in config["link_kinds"] or phrase in scoped]
    return {"question": start["question"], "requests": reads, "evidence": entries,
            "partial": "pending" in plan, "available_links": links, "scoped_links": scoped}


def compose_layout(value, packet, config):
    """Translate a model-written layout into independently renderable evidence paragraphs."""
    if (not isinstance(value, dict) or not {"paragraphs"} <= value.keys() <= {"paragraphs", "first_ref"}
            or not isinstance(value["paragraphs"], list)
            or not 1 <= len(value["paragraphs"]) <= config["max_pages"]):
        return None, "invalid_model_output"
    cards = packet["evidence"]
    first = value.get("first_ref")
    if first is not None and (type(first) is not int or not 1 <= first <= len(cards)):
        return None, "invalid_evidence_reference"
    pages, used = [], set()

    def append(lead, ids):
        part = None
        length = len(lead.encode("utf-8"))
        for number in ids:
            card = cards[number - 1]
            size = len(card["text"].encode("utf-8"))
            if part is None and length + size > config["max_page_bytes"]:
                lead, length = "", 0
            if part is not None and (card["part"] != part or length + size + 1 > config["max_page_bytes"]):
                pages.append(lead)
                lead, part, length = "", None, 0
            lead += (" " if part is not None else "") + "{" + str(number) + "}"
            part = card["part"]
            length += size + 1
        if part is not None:
            pages.append(lead)

    layout = []
    for row in value["paragraphs"]:
        if (not isinstance(row, dict) or row.keys() != {"lead", "refs"}
                or not isinstance(row["refs"], list) or not 1 <= len(row["refs"]) <= len(cards)
                or row["lead"] is not None and row["lead"] not in packet["available_links"]):
            return None, "invalid_model_output"
        ids = row["refs"]
        if any(type(number) is not int or not 1 <= number <= len(cards) for number in ids):
            return None, "invalid_evidence_reference"
        if len(set(ids)) != len(ids) or used.intersection(ids):
            return None, "invalid_evidence_reference"
        lead = row["lead"] or ""
        if packet["scoped_links"].get(lead, cards[ids[0] - 1]["kind"]) != cards[ids[0] - 1]["kind"]:
            return None, "invalid_model_output"
        used.update(ids)
        layout.append((lead, ids))

    front = set()
    if first is not None:
        part = cards[first - 1]["part"]
        first_group = next(([number for number in ids if number != first and cards[number - 1]["part"] == part]
                            for _, ids in layout if any(cards[number - 1]["part"] == part for number in ids)), [])
        append("", [first, *first_group])
        front = {first, *first_group}
    for lead, ids in layout:
        remaining = [number for number in ids if number not in front]
        if remaining:
            append(lead if ids[0] not in front else "", remaining)
    append("", [number for number, card in enumerate(cards, 1)
                if card["required"] and number not in used and number != first])
    return validate_paragraphs({"paragraphs": pages}, cards, config)


def validate_paragraphs(value, cards, config):
    if (not isinstance(value, dict) or value.keys() != {"paragraphs"}
            or not isinstance(value["paragraphs"], list)
            or not 1 <= len(value["paragraphs"]) <= config["max_pages"]):
        return None, "invalid_model_output"
    scoped = config["link_kinds"]
    links = {kind: re.compile("(?:" + "|".join(re.escape(link) for link in config["links"]
                        if scoped.get(link, kind) == kind) + "|[ 。，；：、])*\\Z")
             for kind in [None, *config["kinds"]]}
    used = set()
    for paragraph in value["paragraphs"]:
        if not string(paragraph, 480):
            return None, "invalid_model_output"
        spans = list(ANCHOR.finditer(paragraph))
        cursor = 0
        ids = set()
        for span in spans:
            number = int(span[1])
            if number > len(cards) or number in used:
                return None, "invalid_evidence_reference"
            if not links[cards[number - 1]["kind"]].fullmatch(paragraph[cursor:span.start()]):
                return None, "invalid_model_output"
            ids.add(number)
            used.add(number)
            cursor = span.end()
        if not links[None].fullmatch(paragraph[cursor:]) or not ids:
            return None, "invalid_model_output"
        if len({cards[number - 1]["part"] for number in ids}) != 1:
            return None, "invalid_evidence_reference"
        rendered = ANCHOR.sub(lambda match: cards[int(match[1]) - 1]["text"], paragraph)
        if len(rendered.encode("utf-8")) > config["max_page_bytes"]:
            return None, "invalid_model_output"
    if any(card["required"] and number not in used for number, card in enumerate(cards, 1)):
        return None, "incomplete_evidence"
    return value["paragraphs"], None
