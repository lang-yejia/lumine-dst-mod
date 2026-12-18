"""Run with local RAG assets. No account, game client, or real save required."""
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "services/paimon-guide"), str(ROOT / ".tools/paimon-chatgpt")]

from bridge import Bridge
from eval_query import Client, text
from handbook_answer import Handbook
from handbook_rag import MODES, Retriever, resources
from knowledge import Knowledge
from test_bridge import host_for


class Reader:
    def invoke_plan_bounded(self, messages, schema, timeout):
        self.data = json.loads(messages[1].content)
        return SimpleNamespace(content=json.dumps({"plan": self.choose(self.data["documents"])}))


class HandbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.k = Knowledge()
        cls.reader = Reader()
        cls.book = Handbook(cls.k, model=cls.reader)
        cls.addClassCleanup(cls.k.connection.close)
        cls.addClassCleanup(cls.book.close)

    def setUp(self):
        self.reader.data = None
        self.reader.choose = lambda docs: {"status": "insufficient", "steps": []}

    def test_actual_retrieval_modes_and_entity_protection(self):
        r = self.book.retriever
        self.assertFalse(r.errors)
        for mode in MODES:
            hits = r.search("普通巨鹿怎么出现", mode)
            self.assertEqual(hits[0]["mode"], mode)
            self.assertEqual(hits[0]["content_rev"], self.k.revision)
        self.assertEqual(hits[0]["source_id"], "boss/deerclops")
        self.assertIsNotNone(hits[0]["cross"])
        self.assertEqual(r.search("附身巨鹿怎么出现")[0]["source_id"], "boss/mutateddeerclops")

    def test_reader_and_lua_source(self):
        def choose(docs):
            doc = next(d for d in docs if d["source_id"] == "lunar/triangle")
            line = next(s for s in doc["sentences"] if "三角" in s["text"])
            return {"status": "answer", "steps": [{"lead": "条件", "refs": [line["id"]]}]}
        self.reader.choose = choose
        with host_for(Bridge(self.k), handbook=self.book) as port:
            c = Client(port, False)
            f = c.fixture
            f.EnableAI()
            f.Call("preview", "journey_shadow")
            f.ResetReads()
            f.Call("handbook", "三座祭坛怎么摆才会有风暴？")
            result = c.collect()
            self.assertEqual(result["handbook"], "AI 手册答复")
            self.assertIn("围成三角", text(result))
            self.assertEqual(len(self.reader.data["documents"]), 5)
            self.assertEqual(set(self.reader.data), {"question", "documents"})
            self.assertEqual(c.unpack(f.Reads()), {})
            f.Call("bridge_source", "1")
            self.assertEqual(f.Source(), "lunar/triangle")
            self.assertEqual(f.advisor.goal, "journey_lunar")

    def test_unsupported_live_and_invalid_ref(self):
        self.assertEqual(self.book.answer("量子计算机怎么修理")["generation"], "low_confidence")
        self.assertIsNone(self.reader.data)
        self.assertEqual(self.book.answer("蜂后有多少根睫毛")["status"], "insufficient")
        self.reader.choose = lambda docs: {"status": "live", "steps": []}
        self.assertEqual(self.book.answer("我背包里有几块化石碎片")["status"], "live")
        self.reader.choose = lambda docs: {"status": "answer", "steps": [{"lead": "条件", "refs": [9999]}]}
        self.assertEqual(self.book.answer("普通巨鹿出现条件")["generation"], "fallback")

    def test_lua_rejects_modified_quote_and_late_response(self):
        c = Client(0, False)
        f = c.fixture
        f.EnableAI()
        def request():
            f.Call("handbook", "蜂后如何出现？")
            _, cb, raw = f.Next()
            req = json.loads(raw)
            req.pop("question")
            page = dict(source_id="boss/beequeen", jump=dict(kind="boss", id="beequeen"),
                        lines=[dict(index=1, lead="位置", text="虚构地点。")])
            return cb, json.dumps(dict(req, kind="handbook", status="answer", generation="model", pages=[page]))
        cb, bad = request()
        cb(bad, True, 200)
        self.assertNotIn("虚构", c.unpack(f.notes.bridge)["fact"])
        cb, bad = request()
        f.Call("ask", "蜂后在哪？")
        cb(bad, True, 200)
        self.assertIsNone(f.notes.bridge)

    def test_missing_and_stale_index_fall_back_to_lexical(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "handbook.sqlite3"
            shutil.copyfile(resources() / db.name, db)
            with sqlite3.connect(db) as conn:
                conn.execute("UPDATE manifest SET data='{}'")
            conn.close()
            for reason in ("stale_index", "missing"):
                r = Retriever(self.k, tmp)
                self.assertIsNone(r.encoder)
                if reason == "stale_index":
                    self.assertIn(reason, r.errors[0])
                    db.unlink()
                self.assertEqual(r.search("蜂后")[0]["mode"], "lexical")
                r.close()


if __name__ == "__main__":
    unittest.main()
