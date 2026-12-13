"""Sign in with ChatGPT for the local Paimon guide."""

import base64
from dataclasses import dataclass, field
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import tempfile
from time import monotonic, time
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4
import webbrowser

import httpx
import jwt
from filelock import FileLock


ISSUER = "https://auth.openai.com"
API = "https://api.openai.com/v1"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
CALLBACK = "/auth/callback"
NAME = "Paimon Guide"


class SignInError(RuntimeError):
    pass


def credential_directory():
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "LuminePaimon" / "ChatGPT"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "lumine-paimon" / "chatgpt"


def protect(data, encrypt):
    if os.name != "nt":
        return data
    # DPAPI binds encrypted records to the current Windows user.
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    buffer = ctypes.create_string_buffer(data)
    incoming = Blob(len(data), ctypes.addressof(buffer))
    outgoing = Blob()
    crypt = ctypes.WinDLL("Crypt32", use_last_error=True)
    fn = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    fn.argtypes = (ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob))
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise SignInError("无法读取当前 Windows 用户的派蒙授权记录。")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        free = ctypes.WinDLL("Kernel32").LocalFree
        free.argtypes = (ctypes.c_void_p,)
        free.restype = ctypes.c_void_p
        free(outgoing.data)


class LocalAccount:
    def __init__(self, directory=None):
        self.directory = Path(directory) if directory is not None else credential_directory()
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.directory / "session.dat"
        self.lock = FileLock(self.directory / "session.lock", timeout=3)
        self.login_lock = FileLock(self.directory / "login.lock", timeout=0)

    def load(self):
        if not self.path.exists():
            return {}
        data = protect(self.path.read_bytes(), False)
        return json.loads(data)

    def save(self, record):
        data = protect(json.dumps(record, ensure_ascii=False).encode("utf-8"), True)
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as output:
            temp_path = Path(output.name)
            try:
                output.write(data)
                output.close()
                temp_path.replace(self.path)
            finally:
                temp_path.unlink(missing_ok=True)

    def access_token(self, http):
        with self.lock:
            record = self.load()
            if not record.get("access_token") or PLAN_SCOPE not in record.get("scopes", []):
                raise SignInError("请先在派蒙向导里完成 ChatGPT 套餐授权。")
            if record["expires_at"] <= time() + 60:
                tokens = exchange(http, timeout=3, grant_type="refresh_token", client_id=record["client_id"],
                                  refresh_token=record["refresh_token"])
                record = with_tokens(record, tokens)
                self.save(record)
            return record["access_token"]


@dataclass
class Attempt:
    redirect: str
    state: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    nonce: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    verifier: str = field(default_factory=lambda: secrets.token_urlsafe(48))

    def authorize_url(self, record):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        fields = dict(client_id=record.get("client_id", "dynamic_agent_client"), response_type="code",
                      redirect_uri=self.redirect, resource=API, scope=SCOPES, state=self.state, nonce=self.nonce,
                      code_challenge=challenge, code_challenge_method="S256", ext_agent_host_id=record["host_id"])
        if "client_id" not in record:
            fields["agent_name_hint"] = NAME
        elif record.get("id_token"):
            fields["id_token_hint"] = record["id_token"]
        return AUTHORIZE + "?" + urlencode(fields)

    def callback(self, url, expected_client=None):
        if url.path != CALLBACK:
            return None
        params = parse_qs(url.query, max_num_fields=16, keep_blank_values=True)
        if any(len(values) != 1 for values in params.values()):
            return None
        state = params.get("state", [""])[0]
        if not state.isascii() or not secrets.compare_digest(state, self.state):
            return None
        if "error" in params:
            raise SignInError("浏览器未批准派蒙使用 ChatGPT。")
        code = params.get("code", [""])[0]
        client = params.get("client_id", [expected_client])[0]
        if not code or not client or client == "dynamic_agent_client" or (expected_client and expected_client != client):
            raise SignInError("授权回调缺少有效的应用注册信息。")
        return client, code


def exchange(http, timeout=12, **fields):
    response = http.post(TOKEN, data=dict(fields, resource=API), timeout=timeout)
    if response.status_code >= 400:
        status = response.status_code
        message = "ChatGPT 登录已失效。请重新运行派蒙的登录命令。" if status in (400, 401) else "ChatGPT 授权服务暂不可用。"
        raise SignInError(message)
    return response.json()


def verify_identity(http, id_token, client, nonce):
    discovery = http.get(ISSUER + "/.well-known/openid-configuration").raise_for_status().json()
    jwks = discovery["jwks_uri"]
    if discovery["issuer"] != ISSUER or not jwks.startswith(ISSUER + "/"):
        raise SignInError("OpenAI 登录服务的签名配置验证失败。")
    document = http.get(jwks).raise_for_status().json()
    key_id = jwt.get_unverified_header(id_token)["kid"]
    matches = [key for key in document["keys"] if key.get("kid") == key_id and key.get("kty") == "RSA"]
    if len(matches) != 1:
        raise SignInError("OpenAI 登录凭据的签名密钥无法验证。")
    key = jwt.PyJWK.from_dict(matches[0]).key
    claims = jwt.decode(id_token, key, algorithms=["RS256"], issuer=ISSUER, audience=client,
                        options={"require": ["exp", "iat", "sub", "nonce"]})
    if claims["nonce"] != nonce or not claims["sub"] or claims.get("azp", client) != client:
        raise SignInError("OpenAI 登录凭据与当前授权请求不匹配。")
    return claims


def with_tokens(record, tokens):
    scopes = tokens["scope"].split() if "scope" in tokens else record.get("scopes", [])
    access_token = tokens.get("access_token")
    refresh_token = tokens.get("refresh_token", record.get("refresh_token"))
    expires = tokens.get("expires_in")
    if (PLAN_SCOPE not in scopes or not access_token or not refresh_token
            or tokens.get("token_type", "").lower() != "bearer" or type(expires) is not int or expires <= 0):
        raise SignInError("未获得 ChatGPT 套餐使用权限。请检查浏览器中的授权选项和账号资格。")
    return dict(record, access_token=access_token, refresh_token=refresh_token, scopes=scopes,
                expires_at=time() + expires)


def local_sign_in(account, http, timeout=240):
    with account.login_lock:
        _local_sign_in(account, http, timeout)


def _local_sign_in(account, http, timeout):
    with account.lock:
        record = account.load()
        if "host_id" not in record:
            record["host_id"] = uuid4().urn
            account.save(record)

    result = None
    failure = None

    class CallbackHandler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(3)
            super().setup()

        def log_message(self, *args):
            pass

        def do_GET(self):
            nonlocal result, failure
            if self.headers.get_all("Host", []) != [f"127.0.0.1:{self.server.server_port}"]:
                self.send_error(400)
                return
            try:
                result = attempt.callback(urlsplit(self.path), record.get("client_id"))
            except ValueError:
                self.send_error(400)
                return
            except SignInError as error:
                failure = error
            if result is None and failure is None:
                self.send_error(404)
                return
            body = ("授权已返回。请查看派蒙向导的终端确认结果。" if not failure else str(failure)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), CallbackHandler) as listener:
        attempt = Attempt(f"http://127.0.0.1:{listener.server_port}{CALLBACK}")
        if not webbrowser.open(attempt.authorize_url(record), new=2):
            raise SignInError("无法打开默认浏览器。请设置默认浏览器后再运行登录命令。")
        print("已打开 OpenAI 官方授权页面。请在浏览器登录并同意派蒙使用套餐额度。", flush=True)
        deadline = monotonic() + timeout
        listener.timeout = 1
        while result is None and failure is None and monotonic() < deadline:
            listener.handle_request()
        if failure:
            raise failure
        if not result:
            raise SignInError("等待浏览器授权超时。请重新运行登录命令。")
        client, code = result
        tokens = exchange(http, grant_type="authorization_code", client_id=client, code=code,
                          code_verifier=attempt.verifier, redirect_uri=attempt.redirect)
        identity = verify_identity(http, tokens["id_token"], client, attempt.nonce)
        if record.get("subject") and record["subject"] != identity["sub"]:
            raise SignInError("浏览器选中的账号与派蒙已注册的账号不同。")
        session = with_tokens(dict(record, client_id=client, subject=identity["sub"],
                                   email=identity.get("email"), id_token=tokens["id_token"], scopes=[]), tokens)
        with account.lock:
            account.save(session)


def local_sign_out(account, http):
    with account.login_lock, account.lock:
        record = account.load()
        if not record.get("refresh_token"):
            return True
        try:
            discovery = http.get(ISSUER + "/.well-known/openid-configuration").raise_for_status().json()
            endpoint = discovery["revocation_endpoint"]
            revoked = discovery["issuer"] == ISSUER and endpoint.startswith(ISSUER + "/") and http.post(
                endpoint, data=dict(token=record["refresh_token"], token_type_hint="refresh_token",
                                    client_id=record["client_id"])).status_code == 200
        except (httpx.HTTPError, KeyError, ValueError):
            revoked = False
        account.save({key: record[key] for key in ("host_id", "client_id", "subject")})
        return revoked
