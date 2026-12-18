"""Narrow the discovered MCP tools and verify observations before the model sees them."""
import asyncio
from hashlib import sha256
import re
import unicodedata

from jsonschema import Draft202012Validator

SEARCH, READ, STOCK = "search_handbook", "read_handbook", "get_inventory"
PARAMS = {SEARCH: "query", READ: "source_id", STOCK: "item_id"}
ITEMS = {"fossil_piece": "化石碎片", "atrium_key": "远古钥匙", "shadowheart": "普通暗影中庭"}
ERRORS = {"timeout", "no_results", "not_found", "forbidden", "invalid_arguments", "internal_error"}


class Rejected(Exception):
    pass


def fingerprint(text):
    return sha256(text.encode("utf-8")).hexdigest()


def compact_args(name, args):
    if name == SEARCH:
        return {"query_sha256": fingerprint(args["query"]), "length": len(args["query"]),
                "timeout_ms": args["timeout_ms"]}
    if name == STOCK and args.get("snapshot_id") != "game" and args["item_id"] not in ITEMS:
        return {"item_id": "unregistered", "snapshot_id": args["snapshot_id"]}
    return args


class Gateway:
    def __init__(self, session, tools, snapshot, kb):
        self.session, self.snapshot, self.kb = session, snapshot, kb
        self.tools = {t.name: t for t in tools}
        names = {SEARCH, READ} if snapshot == "game" else set(PARAMS)
        if len(tools) != len(names) or set(self.tools) != names or snapshot not in ("before", "after", "game"):
            raise Rejected("untrusted_tools")
        self.contract = {}
        for name, t in self.tools.items():
            a = t.annotations
            expected = {PARAMS[name]} | ({"snapshot_id"} if name == STOCK else set())
            if (not a or a.readOnlyHint is not True or a.destructiveHint is not False
                    or a.openWorldHint is not False or a.idempotentHint is not True
                    or set(t.inputSchema.get("required", [])) != expected
                    or t.inputSchema.get("additionalProperties") is not False
                    or not t.outputSchema or t.outputSchema.get("additionalProperties") is not False):
                raise Rejected("untrusted_tools")
            self.contract[name] = {"description": t.description, "argument": PARAMS[name],
                                   "schema": t.inputSchema["properties"][PARAMS[name]]}
        if snapshot != "game":
            self.contract[STOCK]["allowed_items"] = ITEMS

    def bind(self, name, argument, readable, timeout_ms):
        if name not in PARAMS:
            raise Rejected("unknown_tool")
        args = {PARAMS[name]: argument}
        if name == STOCK:
            args["snapshot_id"] = self.snapshot
        if name == SEARCH:
            args["timeout_ms"] = timeout_ms
        if not Draft202012Validator(self.tools[name].inputSchema).is_valid(args):
            raise Rejected("invalid_arguments")
        if name == READ and argument not in readable:
            raise Rejected("unseen_source")
        return args

    async def invoke(self, name, args, timeout):
        try:
            async with asyncio.timeout(timeout):
                result = await self.session.call_tool(name, args)
        except TimeoutError:
            raise Rejected("timeout") from None
        except Exception:
            raise Rejected("transport_error") from None
        row = result.structuredContent
        if result.isError:
            code = row.get("code") if isinstance(row, dict) else None
            raise Rejected(code if code in ERRORS else "tool_error")
        if not Draft202012Validator(self.tools[name].outputSchema).is_valid(row) or row.get("live") is not False:
            raise Rejected("invalid_result")
        if name == STOCK:
            item = args["item_id"]
            if (not row["synthetic"] or row["snapshot_id"] != self.snapshot or row["item_id"] != item
                    or row["source_id"] != f"synthetic/{self.snapshot}/{item}" or item not in ITEMS):
                raise Rejected("scope_mismatch")
            return row
        if row["content_rev"] != self.kb.revision or row["mod_version"] != self.kb.mod_version:
            raise Rejected("stale_source")
        for hit in row["hits"] if name == SEARCH else [row]:
            doc = self.kb.documents.get(hit["source_id"])
            if not doc or any(hit[k] != doc[k] for k in ("title", "jump", "path")):
                raise Rejected("invalid_source")
        if name == SEARCH:
            return {"mode": row["mode"], "content_rev": row["content_rev"],
                    "candidates": [{k: h[k] for k in ("source_id", "title", "path")} for h in row["hits"]]}
        requirements = [{"item_id": item, "required": n} for spec in self.kb.query_targets.values()
                        if spec["kind"] == "summon" and spec["source"] == doc["id"]
                        for item, n in spec["items"].items()]
        if (row["source_id"] != args["source_id"] or row["text"] != doc["text"]
                or row["source"] != doc["source"] or row["requirements"] != requirements):
            raise Rejected("invalid_source")
        return row


def quantities(text):
    text = unicodedata.normalize("NFKC", text)
    digits = str.maketrans("零〇一两二三四五六七八九", "001223456789")
    values = set()
    for token in re.findall(r"\d+(?:\.\d+)?|[零〇一两二三四五六七八九十百千万]{2,}|[零〇两二三四五六七八九十百千万]|一(?=[块个件份只枚把组])", text):
        token = token.translate(digits)
        if re.fullmatch(r"\d?十\d?", token):
            tens, ones = token.split("十")
            token = (tens or "1") + (ones or "0")
        values.add(token)
    return values


def gaps(rows):
    required = {req["item_id"]: req["required"] for row in rows for req in row.get("requirements", [])}
    result = {}
    for row in rows:
        item = row.get("item_id")
        if item in required:
            gap = max(0, required[item] - row["carried"] - row.get("applied", 0))
            result[item] = dict(required=required[item], carried_shortfall=gap,
                                take_from_camp=min(gap, row["camp"]) if row["camp"] is not None else None)
    return result


def assessment(rows):
    """Only one fully cited checklist can support a conclusion about the entire kit."""
    manuals = [r for r in rows if r.get("requirements")]
    if len(manuals) != 1:
        return None
    required = {r["item_id"] for r in manuals[0]["requirements"]}
    counts = gaps(rows)
    if not required or required != set(counts):
        return None
    shortages = [v for v in counts.values() if v["carried_shortfall"]]
    if not shortages:
        outcome, text = "ready", "这份清单的随身材料已齐，无需回营地取料。"
    elif any(v["take_from_camp"] is None for v in shortages):
        outcome, text = "unknown", "尚有缺口，营地库存待核实。"
    elif all(v["take_from_camp"] == v["carried_shortfall"] for v in shortages):
        outcome, text = "collect", "随身材料不齐，先回营地取料就能补足这份清单。"
    elif any(v["take_from_camp"] for v in shortages):
        outcome, text = "partial", "营地可补一部分，取回后仍需另找缺料。"
    else:
        outcome, text = "missing", "随身材料不齐，营地也没有可补的缺料。"
    return dict(outcome=outcome, source_id=manuals[0]["source_id"], materials=counts,
                conclusion=text + "这里只核对材料，现场条件仍待核实。")


def render(rows, prose):
    inventory = [row for row in rows if "item_id" in row]
    manuals = [row for row in rows if "text" in row]
    nums = quantities(prose)
    if inventory and nums:
        observed = {str(row[k]) for row in inventory for k in ("carried", "camp")}
        if manuals or nums - observed:
            raise Rejected("unverified_quantity")
        # Never display a restatement with potentially swapped item or location labels.
        prose = ""
    if not inventory and nums - quantities("".join(doc["text"] for doc in manuals)):
        raise Rejected("unverified_quantity")
    if not inventory or inventory[0].get("live"):
        return prose
    needed = gaps(rows)
    lines = [f"合成样本 {inventory[0]['snapshot_id']}（非实时存档）"]
    check = assessment(rows)
    if check:
        lines.append(check["conclusion"])
    for row in inventory:
        item, count, camp = row["item_id"], row["carried"], row["camp"]
        line = f"{ITEMS[item]}随身 {count}，营地 {camp}"
        if item in needed:
            info = needed[item]
            gap = info["carried_shortfall"]
            line += f"，需求 {info['required']}，" + (f"随身还差 {gap}" if gap else "随身数量足够")
            if info["take_from_camp"]:
                line += f"，可先回营地取 {info['take_from_camp']}"
        lines.append(line + "。")
    return "\n".join([*lines, prose]).strip()
