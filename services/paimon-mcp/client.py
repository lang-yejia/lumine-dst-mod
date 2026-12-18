"""Standalone MCP client. No server implementation or game imports."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
import json
from pathlib import Path
import site
import sys

HERE = Path(__file__).resolve().parent
site.addsitedir(str(HERE.parents[1] / ".tools/paimon-mcp"))

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@asynccontextmanager
async def connect(*snapshots, handbook_only=False):
    args = ["-I", "-S", "-B", "-X", "utf8", str(HERE / "server.py")]
    if handbook_only:
        args.append("--handbook-only")
    for snapshot in snapshots:
        args.extend(["--allow-snapshot", snapshot])
    async with stdio_client(StdioServerParameters(command=sys.executable, args=args)) as streams:
        async with ClientSession(*streams, read_timeout_seconds=timedelta(seconds=30)) as session:
            await session.initialize()
            yield session


async def demo(timeout_demo):
    async with connect("before", "after") as session:
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}

        async def call(name, **arguments):
            tool = tools[name]
            if not tool.annotations or tool.annotations.readOnlyHint is not True:
                raise RuntimeError("拒绝调用未声明只读的工具")
            result = await session.call_tool(tool.name, arguments)
            if result.isError:
                raise RuntimeError(result.content[0].text)
            return result.structuredContent

        query = "召唤远古织影者需要哪些材料？"
        report = {"discovered": list(tools), "query": query}
        if timeout_demo:
            failed = await session.call_tool(tools["search_handbook"].name, dict(query=query, timeout_ms=1))
            if not failed.isError or failed.structuredContent["code"] != "timeout":
                raise RuntimeError("未触发超时，请核实已安装本地重排模型和索引")
            report["deadline_demo"] = failed.structuredContent

        search = await call("search_handbook", query=query)
        report["search"] = search
        for hit in search["hits"]:
            entry = await call("read_handbook", source_id=hit["source_id"])
            if entry["content_rev"] != search["content_rev"] or entry["source_id"] != hit["source_id"]:
                raise RuntimeError("检索与原文出处不一致")
            material = next((r for r in entry["requirements"] if r["item_id"] == "fossil_piece"), None)
            if material:
                break
        else:
            raise RuntimeError("候选原文没有可核对的化石碎片需求")
        report["entry"] = entry
        report["synthetic_comparison"] = []
        for snapshot in ("before", "after"):
            data = await call("get_inventory", snapshot_id=snapshot, item_id=material["item_id"])
            if not data["synthetic"] or data["live"] or data["snapshot_id"] != snapshot:
                raise RuntimeError("样本来源不符")
            report["synthetic_comparison"].append({
                "evidence": data, "carried_shortfall": max(0, material["required"] - data["carried"])})
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout-demo", action="store_true")
    print(json.dumps(asyncio.run(demo(parser.parse_args().timeout_demo)), ensure_ascii=False, indent=2))
