"""WhatsApp sender through MSG91 (ACK-71). The written message after a call goes by WhatsApp first; email stays the
fallback (docs/DECISIONS.md, 5 Nov and 15 Nov 2026; 4 Dec 2026).

Chosen by the environment, never by code. Without GATE0_WHATSAPP=msg91 nothing is sent by WhatsApp (NullWhatsApp).

  GATE0_WHATSAPP           msg91 to switch WhatsApp on
  MSG91_AUTHKEY            MSG91 auth key (secret: Render environment or gate0/.env, never git, never logged)
  MSG91_WHATSAPP_NUMBER    the integrated WhatsApp number in MSG91, with country code, digits only (e.g. 9180XXXXXXXX)
  MSG91_WA_LANGUAGE        template language code, default en
  MSG91_WA_TEMPLATES       optional, which approved template each message uses, e.g.
                           weather=agrythm_weather_update,missed=agrythm_weather_missed_call
                           (defaults in DEFAULT_TEMPLATES; the names must match the templates approved in MSG91)
  GATE0_WHATSAPP_TEST_TO   testing: every WhatsApp goes to this one number instead of the farmer's

API (docs.msg91.com/whatsapp/template-bulk, updated 27 Oct 2026): POST
https://control.msg91.com/api/v5/whatsapp/whatsapp-outbound-message/bulk/ with an 'authkey' header and a JSON body:
integrated_number, content_type 'template', payload.template {name, language {code, policy}, to_and_components [{to,
components {body_1: {type: text, value}, ...}}]}. A 200 answer carries a request_id; delivery comes later in the
delivery reports. Templates must be approved (by Meta, through MSG91) before they can be sent.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

# message kind (weathercall.messages) -> template name; one template per situation, all in the Utility category
DEFAULT_TEMPLATES = {
    "weather": "agrythm_weather_update",
    "missed": "agrythm_weather_missed_call",
    "callback_weather": "agrythm_weather_callback",
    "callback_missed": "agrythm_weather_callback_missed",
    "weather_only": "agrythm_weather_today",                    # no call: weather calls are off in Settings
    "visit_acknowledgement": "agrythm_visit_observations",      # after a visit call: the visit and what was seen
    "visit_summary": "agrythm_visit_summary",                   # after the one evening call: seen and what to do
    "advisory": "agrythm_crop_advisory",                        # after an advisory call: the approved steps in writing
    "visit_missed": "agrythm_visit_missed_call",               # ACK-112: the same three when nobody answered any try
    "advisory_missed": "agrythm_advisory_missed_call",
    "visit_summary_missed": "agrythm_summary_missed_call",
    "fpo_ready": "agrythm_products_ready",                      # after the products-ready call (ACK-118): bill, pickup or delivery
}


class WhatsAppNotConfigured(Exception):
    pass


class WhatsAppHTTPError(RuntimeError):
    """MSG91 refused the message. safe_text holds the HTTP code and MSG91's error text with any phone number removed."""

    def __init__(self, safe_text: str):
        super().__init__(safe_text)
        self.safe_text = safe_text


class WhatsAppHeld(WhatsAppHTTPError):
    """Meta took the message but holds it (held_for_quality_assessment, paused): not failed, not yet sent. Its id lets
    Meta's delivery report tell later whether it went (15 Dec 2026)."""

    def __init__(self, status: str, provider_id: str):
        super().__init__(f"held by Meta: {status}")
        self.status, self.provider_id = status, provider_id


_DIGITS10 = re.compile(r"(?<!\d)\d{10,12}(?!\d)")


def to_msisdn(phone: str) -> str:
    """A 10-digit Indian mobile (or one with 91 / 0 in front) as MSG91 wants it: 91 and the 10 digits, no plus."""
    d = re.sub(r"\D", "", str(phone or ""))
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    if len(d) != 10:
        raise ValueError("phone number must have 10 digits")
    return "91" + d


class NullWhatsApp:
    label, live = "not configured", False

    def send(self, to: str, kind: str, values: list[str], language: str = "") -> str:
        raise WhatsAppNotConfigured()


class RecordingWhatsApp:
    """For tests: keeps what would have been sent."""
    label, live = "recording", True

    def __init__(self, fail: Exception | None = None):
        self.sent: list[tuple[str, str, list[str]]] = []
        self.fail = fail
        self.languages: list[str] = []

    def send(self, to: str, kind: str, values: list[str], language: str = "") -> str:
        if self.fail:
            raise self.fail
        self.sent.append((to, kind, list(values)))
        self.languages.append(language or "en")
        return f"REQ-{len(self.sent)}"


class Msg91WhatsApp:
    label, live = "MSG91 WhatsApp", True
    URL = "https://control.msg91.com/api/v5/whatsapp/whatsapp-outbound-message/bulk/"

    def __init__(self, authkey: str, integrated_number: str, templates: dict | None = None, language: str = "en",
                 timeout: float = 15.0, opener=urllib.request.urlopen):
        self._key = authkey
        self.number = re.sub(r"\D", "", integrated_number or "")
        self.templates = {**DEFAULT_TEMPLATES, **(templates or {})}
        self.language, self.timeout, self._open = language or "en", timeout, opener

    def payload(self, to: str, kind: str, values: list[str], language: str = "") -> dict:
        if kind not in self.templates:
            raise ValueError(f"no WhatsApp template for message kind {kind!r}")
        components = {f"body_{i}": {"type": "text", "value": str(v)} for i, v in enumerate(values, start=1)}
        return {"integrated_number": self.number, "content_type": "template",
                "payload": {"type": "template",
                            "template": {"name": self.templates[kind],
                                         "language": {"code": language or self.language, "policy": "deterministic"},
                                         "to_and_components": [{"to": [to_msisdn(to)], "components": components}]}}}

    def send(self, to: str, kind: str, values: list[str], language: str = "") -> str:
        """Sends one template message; returns MSG91's request_id. Raises WhatsAppHTTPError when refused."""
        req = urllib.request.Request(self.URL, data=json.dumps(self.payload(to, kind, values, language)).encode(), method="POST",
                                     headers={"authkey": self._key, "accept": "application/json",
                                              "content-type": "application/json", "User-Agent": "agrythm-gate0/1.0"})
        try:
            with self._open(req, timeout=self.timeout) as r:
                answer = json.load(r)
        except urllib.error.HTTPError as exc:
            raise WhatsAppHTTPError(f"HTTP {exc.code} {_safe_error(exc)}".strip()[:120]) from None
        if not isinstance(answer, dict) or answer.get("hasError") or answer.get("status") not in ("success", None):
            raise WhatsAppHTTPError(f"refused {_safe_text(answer.get('errors') if isinstance(answer, dict) else '')}".strip()[:120])
        return str(answer.get("request_id") or "")

    def __repr__(self) -> str:                       # never shows the key or the number
        return "Msg91WhatsApp()"


def _safe_text(x) -> str:
    return _DIGITS10.sub("<number>", str(x or ""))[:80]


def _safe_error(exc: urllib.error.HTTPError) -> str:
    try:
        body = json.load(exc)
    except Exception:
        return ""
    return _safe_text(body.get("errors") or body.get("message") or "") if isinstance(body, dict) else ""


def _templates(raw: str) -> dict:
    templates = {}
    for part in (raw or "").split(","):
        if "=" in part:
            k, v = (s.strip() for s in part.split("=", 1))
            if k and v:
                templates[k] = v
    return templates


def make_whatsapp(env: dict | None = None):
    """GATE0_WHATSAPP=meta (Meta Cloud API, chosen 4 Dec 2026) or msg91; anything else, or a missing key: off."""
    e = env if env is not None else os.environ
    which = (e.get("GATE0_WHATSAPP") or "").strip().lower()
    if which == "meta":
        from .meta_whatsapp import MetaWhatsApp
        token, pid = (e.get("META_WA_TOKEN") or "").strip(), (e.get("META_WA_PHONE_NUMBER_ID") or "").strip()
        if not token or not pid:
            return NullWhatsApp()
        return MetaWhatsApp(token, pid, _templates(e.get("META_WA_TEMPLATES")),
                            (e.get("META_WA_LANGUAGE") or "en").strip(), (e.get("META_WA_API_VERSION") or "v25.0").strip())
    if which != "msg91":
        return NullWhatsApp()
    key, number = (e.get("MSG91_AUTHKEY") or "").strip(), (e.get("MSG91_WHATSAPP_NUMBER") or "").strip()
    if not key or not number:
        return NullWhatsApp()
    return Msg91WhatsApp(key, number, _templates(e.get("MSG91_WA_TEMPLATES")), (e.get("MSG91_WA_LANGUAGE") or "en").strip())
