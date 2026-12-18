"""Read-only, local handbook and synthetic fixtures over MCP stdio."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import site
import sys
from typing import Annotated, Literal

ROOT = Path(__file__).resolve().parents[2]
site.addsitedir(str(ROOT / ".tools/paimon-mcp"))  # includes the SDK's Win32 bootstrap
sys.path.insert(0, str(ROOT / "services/paimon-guide"))

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from handbook_rag import Retriever, supported
from knowledge import Knowledge


# Explicit observations only. Missing items have no observation, not a count of zero.
SNAPSHOTS = {
    "before": {"fossil_piece": (5, 3), "atrium_key": (1, 0), "shadowheart": (1, 0)},
    "after": {"fossil_piece": (8, 0), "atrium_key": (1, 0), "shadowheart": (1, 0)},
}
Mode = Literal["lexical", "dense", "hybrid", "rerank"]
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
SourceId = Annotated[str, Field(pattern=r"^(boss|chapter|shadow|lunar)/[a-z0-9_]{1,80}$")]
Count = Annotated[int, Field(ge=0)]


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Search(Strict):
    query: str = Field(min_length=1, max_length=200, pattern=r"\S", description="要检索的手册问题")
    mode: Mode = Field(default="rerank", description="词法、向量、混合或混合后交叉重排")
    limit: int = Field(default=5, ge=1, le=10)
    timeout_ms: int = Field(default=5000, ge=1, le=15000, description="含排队的检索预算，单位毫秒")


class Read(Strict):
    source_id: SourceId = Field(description="search_handbook 返回的手册条目 ID")


class Inspect(Strict):
    snapshot_id: Identifier = Field(description="进程启动时授权的合成样本 before 或 after")
    item_id: Identifier = Field(description="物品 ID，如 fossil_piece、atrium_key 或 shadowheart")


class Publication(Strict):
    mod_version: str
    content_rev: str = Field(pattern="^[0-9a-f]{64}$")
    live: Literal[False] = False


class Jump(Strict):
    kind: Literal["boss", "chapter", "shadow", "lunar"]
    id: Identifier


class Reference(Strict):
    source_id: SourceId
    title: str
    path: str
    jump: Jump


class Hit(Reference):
    rank: int = Field(ge=1)
    exact: bool


class Results(Publication):
    requested_mode: Mode
    mode: Mode = Field(description="实际执行的检索模式，缺少模型或有效索引时可能降级")
    hits: list[Hit] = Field(min_length=1, max_length=10)


class Requirement(Strict):
    item_id: Identifier
    required: int = Field(ge=1)


class Entry(Publication, Reference):
    source: str
    text: str
    requirements: list[Requirement] = Field(description="同一出处的结构化召唤清单，空表表示未提供")


class Inventory(Inspect):
    source_id: str = Field(pattern="^synthetic/(before|after)/[a-z][a-z0-9_]{0,63}$")
    dataset: Literal["inventory-v1"] = "inventory-v1"
    synthetic: Literal[True] = True
    live: Literal[False] = False
    carried: Count
    camp: Count


TOOLS = {
    "search_handbook": (Search, Results, "在本机检索静态手册。按相关性返回出处及实际模式，候选不能证明存档状态。"),
    "read_handbook": (Read, Entry, "按出处 ID 读取本版手册原文、跳转及已登记的召唤需求。无实时数据。"),
    "get_inventory": (Inspect, Inventory, "只读授权的合成库存样本，分别列出随身与营地数量。严禁视为真实存档。"),
}


def failure(code, message):
    body = {"code": code, "message": message}
    return types.CallToolResult(isError=True, structuredContent=body, content=[
        types.TextContent(type="text", text=json.dumps(body, ensure_ascii=False))])


def reference(doc):
    return dict(source_id=doc["id"], title=doc["title"], path=doc["path"], jump=doc["jump"])


def create_server(kb, retriever, allowed, worker):
    app = Server("paimon-handbook", version=kb.mod_version,
                 instructions="仅引用工具返回的非实时资料。")
    registered = {k: v for k, v in TOOLS.items() if allowed or k != "get_inventory"}
    version = dict(mod_version=kb.mod_version, content_rev=kb.revision)
    annotations = types.ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                        idempotentHint=True, openWorldHint=False)
    tools = [types.Tool(name=name, description=description, annotations=annotations,
                        inputSchema=request.model_json_schema(), outputSchema=response.model_json_schema())
             for name, (request, response, description) in registered.items()]

    @app.list_tools()
    async def list_tools():
        return tools

    async def execute(arg):
        if isinstance(arg, Inspect):
            if arg.snapshot_id not in allowed:
                return failure("forbidden", "未授权读取此合成快照。")
            observation = SNAPSHOTS[arg.snapshot_id].get(arg.item_id)
            if observation is None:
                return failure("not_found", "合成样本未记录此物品，数量未知。")
            return Inventory(**arg.model_dump(), source_id=f"synthetic/{arg.snapshot_id}/{arg.item_id}",
                             carried=observation[0], camp=observation[1])
        if isinstance(arg, Read):
            doc = kb.documents.get(arg.source_id)
            if doc is None:
                return failure("not_found", "当前手册没有此出处。")
            requirements = [Requirement(item_id=item, required=count)
                            for spec in kb.query_targets.values()
                            if spec["kind"] == "summon" and spec.get("source") == arg.source_id
                            for item, count in spec.get("items", {}).items()]
            return Entry(**version, **reference(doc), source=doc["source"], text=doc["text"],
                         requirements=requirements)

        # A single worker owns the native search. Do not block MCP cancellation or quick reads.
        async with asyncio.timeout(arg.timeout_ms / 1000):
            hits = await asyncio.get_running_loop().run_in_executor(
                worker, retriever.search, arg.query, arg.mode, arg.limit)
        if not hits or not supported(arg.query, hits):
            return failure("no_results", "没有可信的手册匹配。")
        return Results(**version, requested_mode=arg.mode, mode=hits[0]["mode"],
                       hits=[Hit(**reference(row), rank=row["rank"], exact=row["exact"]) for row in hits])

    @app.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        if name not in registered:
            return failure("unknown_tool", "没有此工具。")
        request, response, _ = registered[name]
        try:
            arg = request.model_validate(arguments)
        except ValidationError:
            return failure("invalid_arguments", "参数缺失、类型、范围或额外字段不符合 inputSchema。")
        try:
            result = await execute(arg)
            if isinstance(result, types.CallToolResult):
                return result
            # The SDK also checks this dictionary against the advertised outputSchema.
            return response.model_validate(result).model_dump(mode="json")
        except TimeoutError:
            return failure("timeout", "检索预算耗尽，可增加 timeout_ms 重试。")
        except Exception:
            return failure("internal_error", "本地工具执行失败。")

    return app


async def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--allow-snapshot", action="append", choices=tuple(SNAPSHOTS),
                        help="Repeat to allow multiple synthetic samples. Default: before only.")
    parser.add_argument("--handbook-only", action="store_true")
    args = parser.parse_args()
    allowed = frozenset() if args.handbook_only else frozenset(args.allow_snapshot or ["before"])
    kb = Knowledge()
    retriever = Retriever(kb, ROOT / ".tools/paimon-rag")
    try:
        with ThreadPoolExecutor(max_workers=1) as worker:
            app = create_server(kb, retriever, allowed, worker)
            async with stdio_server() as streams:
                await app.run(*streams, app.create_initialization_options())
    finally:
        retriever.close()
        kb.connection.close()


if __name__ == "__main__":
    asyncio.run(main())
