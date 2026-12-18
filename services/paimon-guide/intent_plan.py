"""Validate model-selected read-only plans before they reach the game."""

from pathlib import Path
import re

from bridge import ROUTES, string
from knowledge import normalize


SKILL = Path(__file__).with_name("skills") / "plan-guide-query" / "SKILL.md"
VIEWS = {"mechanism", "where", "fight", "prep"}
SCOPES = {"carried", "camp", "both"}
READ_ARGS = {
    "guide": ({"target"}, {"view"}),
    "world": ({"target"}, {"view", "guide", "forecast", "camp"}),
    "progress": ({"target"}, set()),
    "materials": ({"target"}, {"scope"}),
    "compare_routes": (set(), set()),
    "tracking": (set(), set()),
    "recipe": ({"target"}, set()),
}


def object_schema(properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def plan_schema(knowledge):
    def enum(values, nullable=False):
        return {"type": ["string", "null"] if nullable else "string",
                "enum": sorted(values) + ([None] if nullable else [])}

    options = {"view": {**enum(VIEWS, True), "description": "mechanism 解释如何遇到、触发或召唤。where 只给地点，省略触发条件。fight 是打法，prep 是准备。"},
               "scope": enum(SCOPES, True),
               **{key: {"type": ["boolean", "null"]} for key in ("guide", "forecast", "camp")}}
    targets = sorted(set(knowledge.query_targets) | set(ROUTES))
    variants, tasks = [], []
    for tool, (required, optional) in READ_ARGS.items():
        fields = {"tool": enum([tool])}
        if "target" in required:
            fields["target"] = enum(target for target in targets if valid_read({"tool": tool, "target": target}, knowledge))
        fields.update({field: options[field] for field in sorted(optional)})
        variants.append(object_schema(fields))
        if "target" in required:
            tasks.append(object_schema({key: value for key, value in fields.items() if key != "target"}))
    rank = object_schema({"metric": enum(["carried", "camp", "missing"]), "order": enum(["max", "min"])})
    binding = object_schema({"source": enum(["question", "previous", "pending", "browser", "none"]),
                             "anchor": {"type": ["string", "null"]},
                             "quote": {"type": ["string", "null"]},
                             "after": {"type": ["string", "null"]}})
    clarify = {"type": "string"}
    absent = {"type": "null"}
    clarifications = [
        object_schema({"clarify": clarify, "options": absent, "task": {"anyOf": [*tasks, absent]}}),
        object_schema({"clarify": clarify, "options": {
            "type": "array", "items": {"anyOf": variants}, "minItems": 2, "maxItems": knowledge.bundle_limit,
        }, "task": absent}),
    ]
    return object_schema({"plan": {"anyOf": [
        object_schema({"reads": {"type": "array", "items": {"anyOf": variants},
                                 "minItems": 1, "maxItems": knowledge.bundle_limit},
                       "rank": {"anyOf": [rank, {"type": "null"}]},
                       "pending": {"anyOf": [*clarifications, absent]}}),
        *clarifications,
        object_schema({"select": {"type": "integer", "minimum": 1, "maximum": knowledge.bundle_limit},
                       "view": enum(VIEWS, True)}),
    ]}, "bindings": {"anyOf": [
        {"type": "array", "items": binding, "minItems": 1, "maxItems": knowledge.bundle_limit},
        {"type": "null"},
    ]}})


def unwrap_plan(envelope):
    if (not isinstance(envelope, dict) or not {"plan"} <= envelope.keys() <= {"plan", "bindings"}
            or not isinstance(envelope["plan"], dict)):
        return None
    return normalize_plan(envelope["plan"])


def normalize_plan(value):
    plan = dict(value)
    for field in ("rank", "options", "pending", "task", "view"):
        if plan.get(field) is None:
            plan.pop(field, None)
    for field in ("reads", "options"):
        if isinstance(plan.get(field), list):
            plan[field] = [{key: value for key, value in read.items() if value is not None}
                           if isinstance(read, dict) else read for read in plan[field]]
    if isinstance(plan.get("pending"), dict):
        plan["pending"] = normalize_plan(plan["pending"])
    if isinstance(plan.get("task"), dict):
        plan["task"] = {key: value for key, value in plan["task"].items() if value is not None}
        choices = plan.get("options")
        if isinstance(choices, list) and choices and all(
                isinstance(choice, dict) and {key: value for key, value in choice.items() if key != "target"}
                == plan["task"] for choice in choices):
            del plan["task"]
    return plan


def catalog(knowledge):
    return {
        target: {"kind": spec["kind"], "names": spec["aliases"],
                 **({"world_reads": ["site", "summon_materials"]} if spec["kind"] == "summon" else {}),
                 **({"world_reads": ["surface_lunar_rift", "mutation_setting"]} if spec.get("mutation_tuning") else {}),
                 **({"base_target": spec["base_target"]} if "base_target" in spec else {}),
                 **({"route": "journey_" + spec["journey_route"]} if "journey_route" in spec else {})}
        for target, spec in knowledge.query_targets.items() if spec["kind"] != "route"
    }


def validate_plan(plan, knowledge):
    if not isinstance(plan, dict):
        return False
    if "clarify" in plan:
        return valid_clarification(plan, knowledge)
    reads = plan.get("reads")
    if (not plan.keys() <= {"reads", "rank", "pending"} or not isinstance(reads, list)
            or not 1 <= len(reads) <= knowledge.bundle_limit
            or any(not valid_read(read, knowledge) for read in reads)):
        return False
    if len({tuple(sorted(read.items())) for read in reads}) != len(reads):
        return False
    if "pending" in plan and ("rank" in plan or not valid_clarification(plan["pending"], knowledge)):
        return False
    if "rank" not in plan:
        return True
    rank = plan["rank"]
    if (not isinstance(rank, dict) or rank.keys() != {"metric", "order"}
            or rank["metric"] not in ("carried", "camp", "missing") or rank["order"] not in ("max", "min")):
        return False
    metric = rank["metric"]
    return (len({read.get("target") for read in reads}) == len(reads) >= 2
            and all(read["tool"] == "materials" and read["target"] not in ROUTES
                    and read.get("scope", "both") in ("both", "carried" if metric == "missing" else metric)
                    for read in reads))


def valid_options(options, knowledge):
    # Options represent alternative objects for one task. They are never executed here.
    if (not isinstance(options, list) or not 2 <= len(options) <= knowledge.bundle_limit
            or any(not valid_read(option, knowledge) or "target" not in option for option in options)):
        return False
    task = {key: value for key, value in options[0].items() if key != "target"}
    return (len({option["target"] for option in options}) == len(options)
            and all({key: value for key, value in option.items() if key != "target"} == task for option in options))


def valid_clarification(plan, knowledge):
    return (isinstance(plan, dict) and plan.keys() <= {"clarify", "options", "task"}
            and string(plan.get("clarify"), 240)
            and ("task" not in plan or "options" not in plan and valid_task(plan["task"]))
            and ("options" not in plan or valid_options(plan["options"], knowledge)))


def valid_task(task):
    if not isinstance(task, dict) or not isinstance(task.get("tool"), str):
        return False
    tool = task["tool"]
    return (tool in READ_ARGS and "target" in READ_ARGS[tool][0]
            and task.keys() - {"tool"} <= READ_ARGS[tool][1] and valid_parameters(task))


def relation_schema(values):
    return object_schema({"plan": object_schema({"relation": {"type": "string", "enum": list(values)}})})


def valid_followup(followup, knowledge):
    return (isinstance(followup, dict) and "question" in followup and string(followup["question"], 600)
            and valid_clarification({key: value for key, value in followup.items()
                                     if key not in {"question", "completed"}}, knowledge)
            and ("completed" not in followup or validate_plan({"reads": followup["completed"]}, knowledge)))


def related_names(target, knowledge):
    if target in ROUTES:
        aliases = knowledge.aliases[target]
        short_name = aliases[0].removesuffix("主线")
        return (short_name, *aliases, *(name for spec in knowledge.query_targets.values()
                 if "journey_" + spec.get("journey_route", "") == target for name in spec["aliases"]))
    return knowledge.query_targets[target]["aliases"]


def matches_referent(target, referent, knowledge):
    return target == referent or (target in ROUTES and
           target == "journey_" + knowledge.query_targets.get(referent, {}).get("journey_route", ""))


def question_anchor(proof, target, question, knowledge):
    """Validate literal wording against the selected target's registered aliases."""
    names = set(map(normalize, related_names(target, knowledge)))
    quote, anchor = proof.get("quote"), proof.get("anchor")
    if quote is not None and not string(quote, 180) or anchor is not None and not string(anchor, 180):
        return None
    quote = normalize(quote) if quote is not None else None
    text = normalize(question)
    if anchor is not None:
        literal = normalize(anchor)
        if literal not in text or quote is not None and quote != literal and quote not in names:
            return None
        text = literal
        if knowledge.query_targets.get(target, {}).get("kind") == "item":
            matching = {candidate for candidate, spec in knowledge.query_targets.items() if spec["kind"] == "item"
                        and any(normalize(name) in literal for name in spec["aliases"])}
            if matching == {target}:
                return literal
    elif quote not in names:
        return None

    # Allow a grammatical joiner between two substantial pieces of a registered
    # name. Never skip arbitrary words, punctuation, or a negating modifier.
    checked = names if anchor is not None else {quote}
    for name in sorted(checked, key=lambda value: (-len(value), value)):
        if anchor is None and name in text or anchor is not None and name == text:
            return name
        if not re.fullmatch(r"[\u3400-\u9fff]+", name):
            continue
        for split in range(2, len(name) - 1):
            pattern = name[:split] + r"(?:版本的|版的|版本|版|的)" + name[split:]
            match = re.fullmatch(pattern, text) if anchor is not None else re.search(pattern, text)
            if match:
                return match[0]
    return None


def order_options(options, bindings, question, knowledge):
    if all(proof["source"] == "question" for proof in bindings):
        text = normalize(question)
        return [option for option, _ in sorted(zip(options, bindings),
                key=lambda pair: text.index(question_anchor(pair[1], pair[0]["target"], question, knowledge)))]
    return options


def bind_named_options(options, request, knowledge):
    """Ground already-proposed alternatives when the model omits their proof."""
    question = request["question"]
    normalized = normalize(question)
    pending = request["pending_clarification"] or {}
    bindings = []
    for option in options:
        target = option["target"]
        quotes = [(anchor, name) for name in related_names(target, knowledge)
                  if (anchor := question_anchor({"quote": name}, target, question, knowledge))]
        if quotes:
            anchor, quote = min(quotes, key=lambda pair: (normalized.index(pair[0]), -len(pair[0])))
            bindings.append({"source": "question", "quote": quote, "anchor": anchor})
        elif any(target == choice["read"]["target"] for choice in pending.get("choices", [])):
            bindings.append({"source": "pending", "quote": None})
        elif target in request["referents"]["targets"]:
            bindings.append({"source": "previous", "quote": None})
        else:
            return None
    return bindings


def named_comparison_proof(bindings, request, knowledge):
    """Ground a target-free compare when the model supplied its two route names."""
    if not isinstance(bindings, list) or not 1 <= len(bindings) <= len(ROUTES):
        return False
    question = request["question"]
    return (all(binding_fields(proof) and proof.get("source") == "question" and proof.get("after") is None
                and any(question_anchor(proof, route, question, knowledge) for route in ROUTES)
                for proof in bindings)
            and all(any(question_anchor({"quote": alias}, route, question, knowledge)
                        for alias in knowledge.aliases[route]) for route in ROUTES))


def binding_fields(proof):
    return (isinstance(proof, dict) and {"source", "quote"} <= proof.keys() <= {"source", "quote", "anchor", "after"}
            and proof["source"] in ("question", "pending", "previous", "browser", "none")
            and (proof.get("anchor") is None or proof["source"] != "none"))


def recipe_page(knowledge, context, question):
    """Expose the registered page identity and any unique literal title reference."""
    pages = {key: spec for key, spec in knowledge.query_targets.items()
             if spec["kind"] == "recipe" and spec.get("page_tab")}
    current = [key for key, spec in pages.items() if spec["route"] == context]
    if len(current) != 1:
        return None
    target = current[0]
    matches = {}
    for key, spec in pages.items():
        tab = spec["page_tab"]
        # Preserve the same title and verb-object forms used by page validation.
        for form in [tab, *(tab[i:] + tab[:i] for i in range(2, len(tab) - 1))]:
            if form in question:
                matches[key] = form
    spec = pages[target]
    return {"target": target, "tab": spec["page_tab"], "title": spec["page_title"],
            "mention": matches.get(target) if len(matches) == 1 else None}


def context_anchor(read, proof, request, knowledge):
    """Verify the model's literal reference against a single confirmed context object."""
    target, anchor, quote = read["target"], proof.get("anchor"), proof["quote"]
    page = request["browser"].get("recipe")
    if (read["tool"] == "recipe" and proof["source"] in ("question", "browser")
            and page and page["target"] == target and page["mention"]):
        # The original question already grounds this particular page. Accept a
        # longer literal clause or the page label in either attribution field.
        names = (*related_names(target, knowledge), page["title"], page["tab"])
        return all(value is None or string(value, 180) and (value in names or value in page["mention"]
                   or page["mention"] in value and value in request["question"]) for value in (anchor, quote))
    if (not string(anchor, 180) or anchor not in request["question"]
            or quote is not None and quote not in related_names(target, knowledge)):
        return False
    if proof["source"] == "previous":
        if request["referents"]["targets"] != [target]:
            return False
        # A named replacement cannot borrow the previous object's binding.
        return not any(normalize(name) in normalize(anchor)
                       for key, spec in knowledge.query_targets.items() if key != target
                       for name in spec["aliases"])
    return False


def invalid_binding(plan, bindings, request, knowledge, *, allow_browser_title=False):
    """Check model-declared provenance without interpreting the player's question."""
    reads = plan.get("reads", plan.get("options", []))
    if (not isinstance(bindings, list) or len(bindings) != len(reads)) and reads:
        return reads[0]
    if not reads:
        return None
    pending = request["pending_clarification"] or {}
    for read, proof in zip(reads, bindings):
        if not binding_fields(proof):
            return read
        source, quote = proof["source"], proof["quote"]
        target = read.get("target")
        if target is None and source == "none" and quote is None:
            continue
        if target is None:
            return read
        if context_anchor(read, proof, request, knowledge):
            continue
        if source == "previous" and any(matches_referent(target, referent, knowledge)
                for referent in request["referents"]["targets"]) and (
                quote is None and proof.get("anchor") is None and len(request["referents"]["targets"]) == 1
                or question_anchor(proof, target, request["question"], knowledge)):
            continue
        anchor = proof.get("anchor")
        if (source == "browser" and target == request["browser"]["route"]
                and read["tool"] in ("progress", "materials")
                and (quote is None or allow_browser_title and read["tool"] == "progress"
                     and target in ROUTES and quote == knowledge.aliases[target][0])
                and (anchor is None or string(anchor, 180) and anchor in request["question"])):
            continue
        if source == "pending" and pending and any(
                matches_referent(target, choice["read"]["target"], knowledge) for choice in pending["choices"]):
            continue
        if source == "question" and question_anchor(proof, target, request["question"], knowledge):
            continue
        if source == "pending" and pending and not pending["choices"]:
            context = (pending["original_request"], pending["question_shown"])
            if any(question_anchor(proof, target, passage, knowledge) for passage in context):
                continue
            # The old request supplies the unresolved task, while this turn
            # supplies its object. Neither piece may be invented by the model.
            task = pending.get("task")
            if (task and all(read.get(key) == value for key, value in task.items())
                    and (anchor is None or string(anchor, 180) and any(anchor in passage for passage in context))
                    and quote is not None and question_anchor({"anchor": quote}, target, request["question"], knowledge)):
                continue
        return read
    return None


def valid_read(read, knowledge):
    if not isinstance(read, dict) or not isinstance(read.get("tool"), str) or read["tool"] not in READ_ARGS:
        return False
    tool = read["tool"]
    required, optional = READ_ARGS[tool]
    if not required <= read.keys() - {"tool"} <= required | optional:
        return False
    if tool in ("compare_routes", "tracking"):
        return True
    target = read["target"]
    if not isinstance(target, str):
        return False
    kind = "route" if target in ROUTES else knowledge.query_targets.get(target, {}).get("kind")
    if kind == "route" and target not in ROUTES:
        return False
    if not valid_parameters(read):
        return False
    if read.get("view") not in (None, "mechanism") and kind != "guide":
        return False
    if kind == "route" and read.get("scope") == "camp":
        return False
    if read.get("camp") is True and kind != "summon":
        return False
    return kind in {"guide": {"guide", "summon", "item", "route"}, "world": {"guide", "summon"},
                    "progress": {"route"}, "materials": {"route", "item"}, "recipe": {"recipe"}}[tool]


def valid_parameters(read):
    return (("view" not in read or isinstance(read["view"], str) and read["view"] in VIEWS)
            and ("scope" not in read or isinstance(read["scope"], str) and read["scope"] in SCOPES)
            and all(key not in read or type(read[key]) is bool for key in ("guide", "forecast", "camp")))
