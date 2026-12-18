"""The field notes MCP on the web: nobody gets in without signing in with an Agrythm Connect administrator login."""
import base64
import hashlib
import json
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_mock_trust_ai import app  # noqa: E402
import mcp_server as M  # noqa: E402
from mcp_auth import Auth, AuthError  # noqa: E402

BACK = "https://claude.ai/api/mcp/auth_callback"
VERIFIER = "v" * 50
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def send(url, data=None, headers=None, method=None):
    """(status, headers, text), also for an error answer; redirects are not followed."""
    body = data if isinstance(data, (bytes, type(None))) else urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as r:
            return r.status, r.headers, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode()


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


@pytest.fixture
def web(tmp_path, monkeypatch):
    """The MCP on the web, in front of a real Agrythm Connect with the real Mock Trust AI inside it."""
    from weathercall.server import make_handler
    from weathercall.service import DashboardService
    monkeypatch.setenv("GATE0_OPERATORS", "")
    service = DashboardService(str(tmp_path / "connect.db"), env={})
    c_srv, connect = serve(make_handler(service, {"*"}, token="T", admin_user="boss", admin_password="right-pass", require_auth=True,
                                        mock=app(tmp_path / "m") if (tmp_path / "m").mkdir() is None else None))
    monkeypatch.setenv("CONNECT_API_URL", connect)
    monkeypatch.setenv("DEMO_ADMIN_USER", "boss")                   # this computer's login must never be used for others
    monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "right-pass")
    auth = Auth("s" * 30, M.connect_login(connect))
    m_srv, base = serve(M.web_handler(auth))
    yield base, auth
    m_srv.shutdown()
    c_srv.shutdown()


def register(base, uris=(BACK,)):
    return send(base + "/register", json.dumps({"client_name": "Claude", "redirect_uris": list(uris)}).encode(),
                {"Content-Type": "application/json"})


def ask(client_id, base, **over):
    return {"client_id": client_id, "redirect_uri": BACK, "response_type": "code", "code_challenge": CHALLENGE,
            "code_challenge_method": "S256", "state": "xyz", "resource": base + "/mcp", **over}


def sign_in(base, password="right-pass"):
    client = json.loads(register(base)[2])["client_id"]
    return client, send(base + "/authorize", {**ask(client, base), "username": "boss", "password": password})


def get_token(base):
    client, (code, head, _) = sign_in(base)
    assert code == 302
    back = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(head["Location"]).query))
    return client, back, {"grant_type": "authorization_code", "code": back["code"], "client_id": client, "redirect_uri": BACK,
                          "code_verifier": VERIFIER}


def rpc(base, token, method="tools/list", **params):
    return send(base + "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})


def test_without_a_sign_in_nothing_is_shown_and_the_app_learns_where_to_sign_in(web):
    base, _ = web
    for token in ("", "wrong", "T"):                               # no token, a guess, Agrythm Connect's own API token
        code, head, text = rpc(base, token)
        assert code == 401 and "list_farmers" not in text
        assert f'resource_metadata="{base}/.well-known/oauth-protected-resource/mcp"' in head["WWW-Authenticate"]
    res = json.loads(send(base + "/.well-known/oauth-protected-resource/mcp")[2])
    meta = json.loads(send(base + "/.well-known/oauth-authorization-server")[2])
    assert res["resource"] == base + "/mcp" and meta["issuer"] == res["authorization_servers"][0] == base
    assert meta["code_challenge_methods_supported"] == ["S256"]
    assert send(base + "/mcp/" + "s" * 30, b"{}")[0] == 404         # the old address with the secret in it is gone


def test_signing_in_with_the_agrythm_connect_login_opens_the_tools(web):
    base, _ = web
    client = json.loads(register(base)[2])["client_id"]
    code, head, page = send(base + "/authorize?" + urllib.parse.urlencode(ask(client, base)))
    assert code == 200 and "claude.ai" in page and 'type="password"' in page and head["X-Frame-Options"] == "DENY"
    _, back, form = get_token(base)
    assert back["state"] == "xyz" and back["iss"] == base
    code, head, text = send(base + "/token", form)
    tok = json.loads(text)
    assert code == 200 and tok["token_type"] == "Bearer" and head["Cache-Control"] == "no-store"
    assert len(json.loads(rpc(base, tok["access_token"])[2])["result"]["tools"]) == len(M.TOOLS)
    got = json.loads(rpc(base, tok["access_token"], "tools/call", name="list_farmers", arguments={})[2])["result"]
    assert "isError" not in got and got["structuredContent"]["count"] >= 1          # Mock Trust AI, behind the same sign-in
    got = json.loads(rpc(base, tok["access_token"], "tools/call", name="list_calls", arguments={})[2])["result"]
    assert "isError" not in got


def test_a_wrong_password_gets_nowhere_and_guessing_is_stopped(web):
    base, _ = web
    for _ in range(5):
        code, head, page = sign_in(base, "guess")[1]
        assert code == 401 and "Wrong username or password" in page and not head.get("Location")
    code, _, page = sign_in(base)[1]                               # even the right one now waits
    assert code == 429 and "wait 5 minutes" in page


def test_a_code_works_once_and_only_for_the_app_that_asked(web):
    base, _ = web
    _, _, form = get_token(base)
    assert send(base + "/token", {**form, "code_verifier": "x" * 50})[0] == 400      # stolen code, no proof
    assert send(base + "/token", form)[0] == 400                                     # and it is burnt
    _, _, form = get_token(base)
    assert send(base + "/token", form)[0] == 200 and send(base + "/token", form)[0] == 400


def test_the_answer_only_goes_to_known_apps(web):
    base, _ = web
    for bad in ("https://evil.example/cb", "http://claude.ai/cb", "https://claude.ai.evil.example/cb", "https://claude.ai@evil.example/cb",
                "javascript:alert(1)"):
        assert register(base, (bad,))[0] == 400, bad
    assert register(base, ("http://localhost:53123/callback",))[0] == 201            # Claude Code on this computer
    client = json.loads(register(base)[2])["client_id"]
    for over in ({"redirect_uri": "https://claude.ai/other"}, {"code_challenge_method": "plain"}, {"resource": "https://other/mcp"},
                 {"client_id": client[:-3] + "AAA"}):
        code, head, page = send(base + "/authorize?" + urllib.parse.urlencode({**ask(client, base), **over}))
        assert code == 400 and not head.get("Location") and "password" not in page


def test_an_ended_session_asks_to_sign_in_again_and_never_uses_this_computers_login(web):
    base, auth = web
    _, _, form = get_token(base)
    token = json.loads(send(base + "/token", form)[2])["access_token"]
    for t in auth.tokens.values():
        t["session"] = "ended"
    assert rpc(base, token, "tools/call", name="list_calls", arguments={})[0] == 401
    assert rpc(base, token)[0] == 401                              # forgotten: the app signs in again


def test_only_an_administrator_and_tokens_run_out():
    clock = [1000.0]
    auth = Auth("s" * 30, lambda u, p: ("sess", "agronomist" if u == "field" else "ops_manager"), now=lambda: clock[0])
    client = auth.register({"redirect_uris": [BACK]})["client_id"]
    with pytest.raises(AuthError, match="administrator"):
        auth.sign_in({**ask(client, "http://x"), "username": "field", "password": "p"}, "http://x")
    back = auth.sign_in({**ask(client, "http://x"), "username": "boss", "password": "p"}, "http://x")
    code = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(back).query))["code"]
    tok = auth.token({"grant_type": "authorization_code", "code": code, "client_id": client, "redirect_uri": BACK, "code_verifier": VERIFIER})
    assert auth.who("Bearer " + tok["access_token"])["user"] == "boss"
    clock[0] += 12 * 3600 + 1
    assert auth.who("Bearer " + tok["access_token"]) is None


def test_the_page_never_shows_code_from_the_request():
    auth = Auth("s" * 30, lambda u, p: None)
    client = auth.register({"redirect_uris": [BACK]})["client_id"]
    page = auth.page(auth.check(ask(client, "http://x", state='"><script>alert(1)</script>'), "http://x"), "<b>x</b>")
    assert "<script>" not in page and "<b>x</b>" not in page
