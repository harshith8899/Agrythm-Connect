"""Sign-in for the field notes MCP on the web (user, 18 Dec 2026): OAuth 2.1 with PKCE, as claude.ai and ChatGPT connectors
expect. The person signs in with their Agrythm Connect login; there is no second password and no secret in the address.

  GET  /.well-known/oauth-protected-resource     which server signs people in for /mcp
  GET  /.well-known/oauth-authorization-server   where to register, sign in and get a token
  POST /register    an app (claude.ai...) registers the address it wants the answer at: only known apps are accepted
  GET  /authorize   the sign-in page            POST /authorize  checks the login with Agrythm Connect
  POST /token       the one-time code (with its PKCE proof) -> an access token

Nothing is written to disk. Access tokens are random and kept only as a hash, with the person's own Agrythm Connect session;
they end with the process, when that session ends, or after 12 hours: the app then asks the person to sign in again.
No packages needed beyond Python."""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
import urllib.parse

APPS = {"claude.ai", "claude.com", "chatgpt.com"}          # who may receive a sign-in; FIELD_MCP_APPS adds more
LOCAL = {"localhost", "127.0.0.1", "::1"}                  # an app on this computer (Claude Code...), any port
TOKEN_S, CODE_S = 12 * 3600, 300
TRIES, TRIES_S = 5, 300                                    # wrong passwords allowed in 5 minutes
SCOPE = "field"


class AuthError(Exception):
    """An OAuth error code and what to say about it."""
    def __init__(self, code: str, text: str, status: int = 400):
        super().__init__(text)
        self.code, self.text, self.status = code, text, status


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Auth:
    """login(username, password) -> (session, role) from Agrythm Connect, or None when they are wrong."""

    def __init__(self, secret: str, login, now=time.time):
        self.secret, self.login, self.now = secret.encode(), login, now
        self.apps = APPS | {h.strip().lower() for h in os.environ.get("FIELD_MCP_APPS", "").split(",") if h.strip()}
        self.codes: dict[str, dict] = {}
        self.tokens: dict[str, dict] = {}
        self.failed: list[float] = []
        self.lock = threading.Lock()

    # -- what the app reads first -----------------------------------------------------------------------------------
    @staticmethod
    def resource(base: str) -> dict:
        return {"resource": f"{base}/mcp", "authorization_servers": [base], "bearer_methods_supported": ["header"],
                "scopes_supported": [SCOPE], "resource_name": "Agrythm field notes"}

    @staticmethod
    def metadata(base: str) -> dict:
        return {"issuer": base, "authorization_endpoint": f"{base}/authorize", "token_endpoint": f"{base}/token",
                "registration_endpoint": f"{base}/register", "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code"], "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"], "scopes_supported": [SCOPE],
                "authorization_response_iss_parameter_supported": True}

    # -- apps: the id holds the addresses it registered, signed, so nothing is stored and a restart forgets no app -----
    def _allowed(self, uri: str) -> bool:
        u = urllib.parse.urlsplit(str(uri or ""))
        host = (u.hostname or "").lower()
        if u.fragment or u.username or u.password:
            return False
        return (u.scheme == "https" and host in self.apps) or (u.scheme == "http" and host in LOCAL)

    def register(self, body: dict) -> dict:
        uris = body.get("redirect_uris")
        if not isinstance(uris, list) or not 0 < len(uris) <= 5 or not all(isinstance(u, str) and self._allowed(u) for u in uris):
            raise AuthError("invalid_redirect_uri", "this app's address is not on the allowed list")
        payload = _b64(json.dumps(uris, separators=(",", ":")).encode())
        client_id = f"{payload}.{_b64(hmac.new(self.secret, b'client:' + payload.encode(), hashlib.sha256).digest())}"
        return {"client_id": client_id, "redirect_uris": uris, "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code"], "response_types": ["code"],
                "client_name": str(body.get("client_name") or "")[:80]}

    def _client(self, client_id: str) -> list[str]:
        payload, _, sig = str(client_id or "").partition(".")
        good = _b64(hmac.new(self.secret, b"client:" + payload.encode(), hashlib.sha256).digest())
        if not sig or not hmac.compare_digest(sig.encode(), good.encode()):
            raise AuthError("invalid_client", "this app is not registered: remove the connector and add it again", 401)
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))

    def check(self, q: dict, base: str) -> dict:
        """The request to sign in, checked before any page is shown. Wrong app or address: no redirect, ever."""
        uris, uri = self._client(q.get("client_id", "")), q.get("redirect_uri", "")
        if uri not in uris or not self._allowed(uri):
            raise AuthError("invalid_request", "the return address does not match the registered app")
        if q.get("response_type") != "code" or q.get("code_challenge_method") != "S256" or len(q.get("code_challenge", "")) < 43:
            raise AuthError("invalid_request", "this app must use a code with PKCE (S256)")
        if q.get("resource") and q["resource"].rstrip("/") not in (f"{base}/mcp", base):
            raise AuthError("invalid_target", "this sign-in is for another server")
        return {k: str(q.get(k) or "") for k in ("client_id", "redirect_uri", "response_type", "code_challenge",
                                                  "code_challenge_method", "state", "scope", "resource")}

    def page(self, req: dict, error: str = "") -> str:
        host = urllib.parse.urlsplit(req["redirect_uri"]).hostname or ""
        where = "an app on this computer" if host in LOCAL else host
        hidden = "".join(f'<input type="hidden" name="{k}" value="{html.escape(v, quote=True)}">' for k, v in req.items())
        return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in to Agrythm field notes</title><style>
body{{font:16px/1.5 system-ui,sans-serif;background:#eef3ee;color:#16241b;display:grid;place-items:center;min-height:100vh;margin:0;padding:16px;box-sizing:border-box}}
form{{background:#fff;border:1px solid #cfdcd1;border-radius:12px;padding:28px;width:100%;max-width:380px;box-sizing:border-box}}
h1{{font-size:20px;margin:0 0 8px}}p{{margin:0 0 16px}}label{{display:block;font-weight:600;margin-bottom:14px}}
input{{display:block;width:100%;box-sizing:border-box;font:inherit;padding:10px;margin-top:4px;border:1px solid #9db3a2;border-radius:8px}}
button{{width:100%;font:inherit;font-weight:600;padding:11px;border:0;border-radius:8px;background:#1f6b3b;color:#fff;cursor:pointer}}
.err{{color:#a32020;font-weight:600}}small{{display:block;margin-top:14px;color:#4b5d50}}</style></head><body>
<form method="post" action="/authorize" autocomplete="on"><h1>Agrythm field notes</h1>
<p>Sign in with your Agrythm Connect login to let <b>{html.escape(where)}</b> read and change farmers, visits, advisories, calls and settings for you.</p>
{f'<p class="err" role="alert">{html.escape(error)}</p>' if error else ''}{hidden}
<label>Username<input name="username" autocomplete="username" required autofocus></label>
<label>Password<input name="password" type="password" autocomplete="current-password" required></label>
<button>Sign in and allow</button><small>Only continue if you started this yourself.</small></form></body></html>"""

    def sign_in(self, form: dict, base: str) -> str:
        """The address to send the person back to, with a one-time code. AuthError 'login' shows the page again."""
        req = self.check(form, base)
        with self.lock:
            self.failed = [t for t in self.failed if t > self.now() - TRIES_S]
            if len(self.failed) >= TRIES:
                raise AuthError("login", "Too many wrong tries. Please wait 5 minutes.", 429)
            self.failed.append(self.now())                  # counted before the check, so tries at the same time count too
        ok = self.login(str(form.get("username") or ""), str(form.get("password") or ""))
        if not ok:
            raise AuthError("login", "Wrong username or password.", 401)
        session, role = ok
        with self.lock:
            self.failed.clear()
        if role != "ops_manager":                           # the tools can change settings and place calls
            raise AuthError("login", "This login may not use the field notes: an administrator login is needed.", 403)
        code = secrets.token_urlsafe(32)
        with self.lock:
            self.codes = {h: c for h, c in self.codes.items() if c["until"] > self.now()}
            self.codes[_hash(code)] = {**req, "session": session, "user": str(form.get("username")), "until": self.now() + CODE_S}
        back = {"code": code, "iss": base, **({"state": req["state"]} if req["state"] else {})}
        return req["redirect_uri"] + ("&" if "?" in req["redirect_uri"] else "?") + urllib.parse.urlencode(back)

    def token(self, form: dict) -> dict:
        if form.get("grant_type") != "authorization_code":
            raise AuthError("unsupported_grant_type", "only authorization_code")
        with self.lock:
            c = self.codes.pop(_hash(str(form.get("code") or "")), None)       # one use, also when something below is wrong
        proof = _b64(hashlib.sha256(str(form.get("code_verifier") or "").encode()).digest())
        if not c or c["until"] <= self.now() or form.get("client_id") != c["client_id"] \
                or form.get("redirect_uri") != c["redirect_uri"] or not hmac.compare_digest(proof.encode(), c["code_challenge"].encode()):
            raise AuthError("invalid_grant", "this code is wrong, used or too old: sign in again")
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.tokens = {h: t for h, t in self.tokens.items() if t["until"] > self.now()}
            self.tokens[_hash(token)] = {"session": c["session"], "user": c["user"], "until": self.now() + TOKEN_S}
        return {"access_token": token, "token_type": "Bearer", "expires_in": TOKEN_S, "scope": SCOPE}

    def who(self, header: str) -> dict | None:
        """{'session', 'user'} of a valid 'Bearer ...' header, else None."""
        kind, _, token = str(header or "").partition(" ")
        if kind.lower() != "bearer" or not token.strip():
            return None
        with self.lock:
            t = self.tokens.get(_hash(token.strip()))
            return dict(t) if t and t["until"] > self.now() else None

    def forget(self, header: str) -> None:
        with self.lock:
            self.tokens.pop(_hash(str(header or "").partition(" ")[2].strip()), None)
