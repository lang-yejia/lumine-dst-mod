import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from unittest.mock import patch

from server import ChatProvider, GuideService, Handler, RequestError


def prompt(**fields):
    return {"version": 1, "session_id": "one", "request_id": "q1", "round": 0,
            "kind": "ask", "question": "升级折叠工具", **fields}


class ProtocolTests(unittest.TestCase):
    def test_asks_for_registered_facts_before_answer(self):
        guide = GuideService()
        result = guide.answer(prompt())
        self.assertEqual((result["kind"], result["goal"]), ("needs_facts", "upgrade"))
        result = guide.answer(prompt(kind="facts", round=1, facts={"id": "upgrade", "step": "equipped"}))
        self.assertEqual((result["kind"], result["mode"]), ("answer", "mock"))
        self.assertIn("背包", result["text"])

    def test_followup_uses_request_history_only(self):
        guide = GuideService()
        self.assertEqual(guide.answer(prompt(question="那下一步", previous_goal="caves"))["goal"], "caves")
        other = guide.answer(prompt(question="那下一步", session_id="other"))
        self.assertNotIn("goal", other)
        self.assertEqual(other["session_id"], "other")

    def test_rejects_wrong_version_unknown_id_and_unexpected_round(self):
        guide = GuideService()
        for case in (prompt(version=2), prompt(candidate="invented"), prompt(round=2), prompt(question=" " * 601)):
            with self.subTest(case=case), self.assertRaises(RequestError):
                guide.answer(case)

    def test_validates_model_result(self):
        with self.assertRaises(RequestError):
            GuideService("model", lambda _: ("invented", "reply")).answer(prompt())
        result = GuideService("model", lambda _: ("upgrade", "词" * 800)).answer(
            prompt(kind="facts", round=1, facts={"id": "upgrade"}))
        self.assertLessEqual(len(result["text"].encode("utf-8")), 720)
        self.assertEqual(result["mode"], "model")

    def test_http_success_invalid_payload_and_provider_timeout(self):
        def offline(_):
            raise TimeoutError()

        for guide, status in ((GuideService(), 200), (GuideService("model", offline), 503)):
            with self.subTest(status=status), ThreadingHTTPServer(("127.0.0.1", 0), Handler(guide)) as host:
                thread = threading.Thread(target=host.serve_forever, daemon=True)
                thread.start()
                url = f"http://127.0.0.1:{host.server_port}/v1/guide"
                opener = build_opener(ProxyHandler({}))
                try:
                    with self.assertRaises(HTTPError) as invalid:
                        opener.open(Request(url, b"{}", method="POST"))
                    self.assertEqual(invalid.exception.code, 400)
                    req = Request(url, json.dumps(prompt()).encode(), method="POST")
                    if status == 200:
                        with opener.open(req) as reply:
                            self.assertEqual(reply.status, status)
                            self.assertEqual(json.load(reply)["kind"], "needs_facts")
                    else:
                        with self.assertRaises(HTTPError) as unavailable:
                            opener.open(req)
                        self.assertEqual(unavailable.exception.code, status)
                finally:
                    host.shutdown()
                    thread.join()

    def test_chat_provider_sends_game_facts_without_session_id(self):
        seen = []

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, json.loads(data["messages"][-1]["content"])))
                body = json.dumps({"choices": [{"message": {"content": json.dumps(
                    {"goal": "upgrade", "text": "检查锯片是否齐全。"}, ensure_ascii=False
                )}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as host:
            thread = threading.Thread(target=host.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.dict(os.environ, {"NO_PROXY": "127.0.0.1", "PAIMON_AI_MODEL": "test-model",
                            "PAIMON_AI_API_KEY": "", "PAIMON_AI_BASE_URL": f"http://127.0.0.1:{host.server_port}/v1"}):
                    response = GuideService("model", ChatProvider()).answer(prompt(facts={"id": "upgrade"}))
                self.assertEqual(response["mode"], "model")
                path, context = seen[0]
                self.assertEqual(path, "/v1/chat/completions")
                self.assertEqual(context["facts"], {"id": "upgrade"})
                self.assertNotIn("session_id", context)
            finally:
                host.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
