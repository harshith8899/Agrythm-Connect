"""WhatsApp sender straight through Meta's WhatsApp Cloud API, no provider in between (ACK-71, chosen 4 Dec 2026:
same price per message as MSG91 and no monthly number fee). MSG91 stays available (msg91_whatsapp.py).

Chosen by the environment, never by code: GATE0_WHATSAPP=meta.

  META_WA_TOKEN            permanent access token of a System User in Meta Business Manager (secret: Render
                           environment or gate0/.env, never git, never logged)
  META_WA_PHONE_NUMBER_ID  the "Phone number ID" of our sender number (WhatsApp Manager / App dashboard -> API setup);
                           an ID, not the phone number itself
  META_WA_API_VERSION      Graph API version, default v25.0 (supported until 29 Jul 2028)
  META_WA_LANGUAGE         template language code, default en (must be the code the templates were created with)
  META_WA_TEMPLATES        optional, which approved template each message uses (same form as MSG91_WA_TEMPLATES)
  GATE0_WHATSAPP_TEST_TO   testing: every WhatsApp goes to this one number instead of the farmer's

API (developers.facebook.com, Business Messaging > WhatsApp > Message API, read 4 Dec 2026):
POST https://graph.facebook.com/{version}/{phone-number-id}/messages, header "Authorization: Bearer <token>", JSON
{messaging_product: whatsapp, recipient_type: individual, to, type: template, template {name, language {code},
components [{type: body, parameters [{type: text, text}, ...]}]}} with positional parameters in {{1}}, {{2}} order.
The answer carries messages[0].id; delivery comes later by webhook (not used yet).
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from .msg91_whatsapp import DEFAULT_TEMPLATES, WhatsAppHTTPError, _safe_text, to_msisdn


class MetaWhatsApp:
    label, live = "Meta WhatsApp Cloud API", True
    BASE = "https://graph.facebook.com"

    def __init__(self, token: str, phone_number_id: str, templates: dict | None = None, language: str = "en",
                 version: str = "v25.0", timeout: float = 15.0, opener=urllib.request.urlopen):
        self._token = token
        self.phone_number_id = "".join(c for c in str(phone_number_id or "") if c.isdigit())
        self.templates = {**DEFAULT_TEMPLATES, **(templates or {})}
        self.language, self.version = language or "en", version or "v25.0"
        self.timeout, self._open = timeout, opener

    @property
    def url(self) -> str:
        return f"{self.BASE}/{self.version}/{self.phone_number_id}/messages"

    def payload(self, to: str, kind: str, values: list[str]) -> dict:
        if kind not in self.templates:
            raise ValueError(f"no WhatsApp template for message kind {kind!r}")
        params = [{"type": "text", "text": str(v)} for v in values]
        return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to_msisdn(to),
                "type": "template",
                "template": {"name": self.templates[kind], "language": {"code": self.language},
                             "components": [{"type": "body", "parameters": params}] if params else []}}

    def send(self, to: str, kind: str, values: list[str]) -> str:
        """Sends one template message; returns Meta's message id. Raises WhatsAppHTTPError when refused."""
        req = urllib.request.Request(self.url, data=json.dumps(self.payload(to, kind, values)).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self._token}",
                                              "Content-Type": "application/json", "User-Agent": "agrythm-gate0/1.0"})
        try:
            with self._open(req, timeout=self.timeout) as r:
                answer = json.load(r)
        except urllib.error.HTTPError as exc:
            raise WhatsAppHTTPError(f"HTTP {exc.code} {_meta_error(exc)}".strip()[:120]) from None
        msgs = answer.get("messages") if isinstance(answer, dict) else None
        if not msgs or not isinstance(msgs, list) or not msgs[0].get("id"):
            raise WhatsAppHTTPError(f"refused {_safe_text(answer.get('error') if isinstance(answer, dict) else '')}"
                                    .strip()[:120])
        status = msgs[0].get("message_status") or "accepted"
        if status != "accepted":                      # held_for_quality_assessment or paused: not sent yet
            raise WhatsAppHTTPError(f"not sent: {status}")
        return str(msgs[0]["id"])

    def __repr__(self) -> str:                       # never shows the token
        return "MetaWhatsApp()"


def _meta_error(exc: urllib.error.HTTPError) -> str:
    try:
        body = json.load(exc)
    except Exception:
        return ""
    err = body.get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return ""
    details = (err.get("error_data") or {}).get("details") if isinstance(err.get("error_data"), dict) else ""
    code = f"(code {err.get('code')}) " if err.get("code") else ""
    return code + _safe_text(details or err.get("message") or "")
