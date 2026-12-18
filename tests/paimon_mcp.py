"""Real stdio subprocess tests. Requires the local Phase 2 assets and MCP SDK."""
import asyncio
from datetime import timedelta
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
MCP = ROOT / "services/paimon-mcp"
sys.path.insert(0, str(MCP))

from client import connect, demo
from mcp.shared.exceptions import McpError


class StdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_chain_and_server_deadline(self):
        report = await demo(True)
        self.assertEqual(report["deadline_demo"]["code"], "timeout")
        self.assertEqual(report["search"]["mode"], "rerank")
        entry = report["entry"]
        self.assertEqual(entry["source_id"], "shadow/weaver")
        bundle = json.loads((ROOT / "services/paimon-guide/knowledge.json").read_text(encoding="utf-8"))
        self.assertEqual(entry["content_rev"], bundle["content_rev"])
        doc = next(d for d in bundle["documents"] if d["id"] == entry["source_id"])
        for key in ("jump", "source", "path", "title", "text"):
            self.assertEqual(entry[key], doc[key])
        self.assertEqual([(row["evidence"]["carried"], row["evidence"]["camp"], row["carried_shortfall"])
                          for row in report["synthetic_comparison"]], [(5, 3, 3), (8, 0, 0)])

    async def test_contract_and_default_deny(self):
        async with connect() as session:
            tools = (await session.list_tools()).tools
            self.assertEqual({t.name for t in tools}, {"get_inventory", "search_handbook", "read_handbook"})
            for t in tools:
                self.assertTrue(t.annotations.readOnlyHint and t.annotations.idempotentHint)
                self.assertFalse(t.annotations.destructiveHint or t.annotations.openWorldHint)
                for schema in (t.inputSchema, t.outputSchema):
                    self.assertIs(schema["additionalProperties"], False)
            inventory = dict(item_id="fossil_piece", snapshot_id="before")
            for name, args, code in [
                ("write_save", {}, "unknown_tool"),
                ("read_handbook", dict(source_id="../../file"), "invalid_arguments"),
                ("read_handbook", dict(source_id="boss/missing"), "not_found"),
                ("search_handbook", dict(query="地表", limit=True), "invalid_arguments"),
                ("search_handbook", dict(query=" "), "invalid_arguments"),
                ("search_handbook", dict(query="地表", timeout_ms=0), "invalid_arguments"),
                ("search_handbook", dict(query="地表", mode="remote"), "invalid_arguments"),
                ("search_handbook", dict(query="quasarzzzzq", mode="lexical"), "no_results"),
                ("get_inventory", dict(inventory, path="save"), "invalid_arguments"),
                ("get_inventory", dict(inventory, snapshot_id="after"), "forbidden"),
                ("get_inventory", dict(inventory, snapshot_id="real"), "forbidden"),
                ("get_inventory", dict(inventory, item_id="unknown"), "not_found"),
            ]:
                with self.subTest(name=name, args=args):
                    res = await session.call_tool(name, args)
                    self.assertTrue(res.isError)
                    self.assertEqual(json.loads(res.content[0].text)["code"], code)
            ok = await session.call_tool("get_inventory", inventory)
            self.assertEqual(ok.structuredContent["source_id"], "synthetic/before/fossil_piece")
            for mode in ("lexical", "dense", "hybrid", "rerank"):
                result = await session.call_tool("search_handbook", dict(query="装甲熊獾", mode=mode))
                self.assertFalse(result.isError, result.content)
                self.assertEqual(result.structuredContent["mode"], mode)

    async def test_client_deadline_and_explicit_scope(self):
        async with connect("after") as session:
            await session.list_tools()
            args = dict(query="如何召唤远古织影者")
            with self.assertRaises(McpError) as caught:
                await session.call_tool("search_handbook", args, read_timeout_seconds=timedelta(milliseconds=1))
            self.assertEqual(caught.exception.error.code, 408)
            read = await session.call_tool("get_inventory", dict(snapshot_id="before", item_id="fossil_piece"))
            self.assertEqual(read.structuredContent["code"], "forbidden")
            result = await session.call_tool("search_handbook", dict(query="龙蝇", mode="lexical"))
            self.assertEqual(result.structuredContent["mode"], "lexical")

    async def test_protocol_cancel_then_reuse(self):
        # Own the wire IDs so cancellation does not depend on SDK private counters.
        p = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-S", "-B", "-X", "utf8", str(MCP / "server.py"),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)

        def send(method, params, **fields):
            msg = dict(jsonrpc="2.0", method=method, params=params, **fields)
            p.stdin.write((json.dumps(msg) + "\n").encode())

        async def receive():
            return json.loads(await asyncio.wait_for(p.stdout.readline(), 20))

        try:
            send("initialize", dict(protocolVersion="2025-11-25", capabilities={},
                                    clientInfo=dict(name="wire-test", version="1")), id=1)
            self.assertIn("tools", (await receive())["result"]["capabilities"])
            send("notifications/initialized", {})
            send("tools/call", dict(name="search_handbook", arguments=dict(query="召唤远古织影者")), id=2)
            send("ping", {}, id=3)
            self.assertEqual((await receive())["id"], 3)
            send("notifications/cancelled", dict(requestId=2))
            send("tools/call", dict(name="read_handbook", arguments=dict(source_id="shadow/weaver")), id=4)
            replies = {msg["id"]: msg for msg in [await receive(), await receive()]}
            self.assertIn("cancel", replies[2]["error"]["message"].lower())
            self.assertEqual(replies[4]["result"]["structuredContent"]["source_id"], "shadow/weaver")
        finally:
            p.stdin.close()
            await asyncio.wait_for(p.wait(), 15)
        self.assertEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
