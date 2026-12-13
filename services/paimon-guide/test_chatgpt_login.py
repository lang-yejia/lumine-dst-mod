import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

try:
    import httpx
    import jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    from chatgpt_login import API, ISSUER, PLAN_SCOPE, TOKEN, LocalAccount, SignInError, local_sign_in
    from chatgpt_model import ChatGPTPlanModel
except ImportError as error:
    raise unittest.SkipTest("Install requirements-chatgpt.txt to exercise the local ChatGPT sign-in") from error


class ChatGPTLoginTests(unittest.TestCase):
    def test_browser_callback_checks_state_and_saves_only_verified_credentials(self):
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
        jwk["kid"] = "test-key"
        nonce = None
        urls = []
        fetches = []
        browsers = []

        def web_open(url, new):
            nonlocal nonce
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query["client_id"], ["dynamic_agent_client"])
            self.assertEqual(query["code_challenge_method"], ["S256"])
            self.assertIn(PLAN_SCOPE, query["scope"][0].split())
            nonce = query["nonce"][0]
            redirect = query["redirect_uri"][0]
            fields = dict(state=query["state"][0], code="test-code", client_id="oaiapp_test")
            urls.extend([redirect + "?" + urlencode(fields | {"state": "wrong"}), redirect + "?" + urlencode(fields)])

            def callback():
                opener = build_opener(ProxyHandler({}))
                for target in urls:
                    try:
                        with opener.open(target, timeout=3) as response:
                            fetches.append(response.status)
                    except OSError as error:
                        fetches.append(error.code)

            browser = Thread(target=callback)
            browser.start()
            browsers.append(browser)
            return True

        def api(request):
            if str(request.url) == TOKEN:
                form = parse_qs(request.content.decode())
                self.assertEqual(form["client_id"], ["oaiapp_test"])
                self.assertEqual(form["resource"], [API])
                self.assertEqual(form["redirect_uri"], [urls[1].split("?")[0]])
                now = int(time())
                token = jwt.encode(dict(iss=ISSUER, aud="oaiapp_test", sub="test-user", iat=now,
                                        exp=now + 120, nonce=nonce), private_key, algorithm="RS256",
                                   headers={"kid": "test-key"})
                return httpx.Response(200, json=dict(access_token="test-access", refresh_token="test-refresh",
                                                      id_token=token, token_type="Bearer", expires_in=3600,
                                                      scope=PLAN_SCOPE))
            if request.url.path.endswith("openid-configuration"):
                return httpx.Response(200, json=dict(issuer=ISSUER, jwks_uri=ISSUER + "/jwks"))
            if request.url.path == "/jwks":
                return httpx.Response(200, json={"keys": [jwk]})
            self.fail(f"Unexpected request to {request.url.path}")

        with TemporaryDirectory() as directory, httpx.Client(transport=httpx.MockTransport(api)) as http:
            account = LocalAccount(directory)
            with patch("chatgpt_login.webbrowser.open", side_effect=web_open):
                local_sign_in(account, http, timeout=4)
            for browser in browsers:
                browser.join(timeout=4)
            self.assertEqual(fetches, [404, 200])
            self.assertEqual(account.load()["subject"], "test-user")
            self.assertEqual(account.access_token(http), "test-access")
            if os.name == "nt":
                self.assertNotIn(b"test-access", (Path(directory) / "session.dat").read_bytes())

    def test_model_uses_account_catalog_and_rejects_an_incomplete_response(self):
        events = ["response.output_text.delta", "response.completed"]
        account = SimpleNamespace(access_token=lambda _: "test-token")

        def api(request):
            self.assertEqual(request.headers["Authorization"], "Bearer test-token")
            if str(request.url) == API + "/models":
                return httpx.Response(200, json={"models": [
                    dict(slug="gpt-6.2-sol", visibility="list", display_name="Sol"),
                    dict(slug="gpt-6-luna", visibility="list", display_name="Luna"),
                ]})
            self.assertEqual(str(request.url), API + "/responses")
            self.assertEqual(json.loads(request.content), dict(model="gpt-6-luna", instructions="planner",
                             input=[dict(role="user", content="question")], store=False, stream=True,
                             reasoning={"effort": "none"}))
            data = "\n\n".join(f"event: {event}\ndata: " + json.dumps({"delta": '{"tool":"finish"}'})
                               for event in events) + "\n\n"
            return httpx.Response(200, content=data.encode("utf-8"))

        with httpx.Client(transport=httpx.MockTransport(api)) as http:
            model = ChatGPTPlanModel(account, http)
            messages = [SimpleNamespace(content="planner"), SimpleNamespace(content="question")]
            self.assertEqual(model.invoke(messages).content, '{"tool":"finish"}')
            events.pop()
            with self.assertRaisesRegex(SignInError, "未返回完整"):
                model.invoke(messages)
            with self.assertRaisesRegex(SignInError, "没有这个模型"):
                ChatGPTPlanModel(account, http, "not-in-catalog")
