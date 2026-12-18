"""Sets up WhatsApp for the soil test messages, from the settings in gate0/.env:

  python -m weathercall.whatsapp_setup              checks the settings, connects our app, creates the English templates
  python -m weathercall.whatsapp_setup kn hi te     the templates in these languages, once a native speaker has read them
  python -m weathercall.whatsapp_setup --test       sends Meta's "hello world" message to a number you type (a real message)

Run it as often as you like: what is already done is left alone. Never prints the access token.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request

from .adapters.meta_whatsapp import MetaWhatsApp, _meta_error
from .adapters.msg91_whatsapp import WhatsAppHTTPError
from .cli import ENV_FILE, load_env_file
from .messages import FARMER_SAMPLES, FARMER_TEMPLATE_TEXT, FARMER_TEMPLATES
from .preonboarding import LANGUAGES, TEMPLATES, TEXTS, mobile

NEEDED = ("META_WA_TOKEN", "META_WA_PHONE_NUMBER_ID", "META_WA_BUSINESS_ACCOUNT_ID")
SAMPLE = {"start": ["Ravi", "pH, EC, organic carbon", "21 Dec 2026"], "reminder": ["Ravi", "21 Dec 2026"], "overdue": ["Ravi", "21 Dec 2026"]}


class Meta:
    def __init__(self, env, opener=urllib.request.urlopen):
        self.token, self.open = env["META_WA_TOKEN"].strip(), opener
        self.phone_id, self.account = (re.sub(r"\D", "", env[k]) for k in NEEDED[1:])
        self.base = f"{MetaWhatsApp.BASE}/{env.get('META_WA_API_VERSION') or 'v25.0'}"

    def ask(self, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(f"{self.base}/{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
                                              "User-Agent": "agrythm-gate0/1.0"})
        try:
            with self.open(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            raise WhatsAppHTTPError(f"HTTP {exc.code} {_meta_error(exc)}".strip()) from None
        except urllib.error.URLError:
            raise WhatsAppHTTPError("no internet connection to Meta") from None


def setup(meta: Meta, languages: list[str], say=print) -> bool:
    """True when the number works and every template asked for exists."""
    try:
        n = meta.ask(f"{meta.phone_id}?fields=verified_name,quality_rating")
        say(f"OK    the sender number works ({n.get('verified_name') or 'no name yet'})")
    except WhatsAppHTTPError as exc:
        say(f"ERROR the sender number: {exc}\n      Check META_WA_TOKEN (a temporary one lasts a day at most) and META_WA_PHONE_NUMBER_ID.")
        return False
    try:
        meta.ask(f"{meta.account}/subscribed_apps", {})
        say("OK    our app is connected to the WhatsApp account, so replies can reach it")
        have = {(t["name"], t["language"]): t for t in
                meta.ask(f"{meta.account}/message_templates?fields=name,language,status,category&limit=200").get("data") or []}
    except WhatsAppHTTPError as exc:
        say(f"ERROR the WhatsApp account: {exc}\n      Check META_WA_BUSINESS_ACCOUNT_ID.")
        return False
    ok = True
    wanted = [(lang, name, TEXTS[lang][kind], SAMPLE[kind]) for lang in languages for kind, name in TEMPLATES.items()]
    if "en" in languages:       # every farmer message after a call, in English for now (user, 15 Dec 2026)
        wanted += [("en", name, FARMER_TEMPLATE_TEXT[kind], FARMER_SAMPLES[kind]) for kind, name in FARMER_TEMPLATES.items()]
    for lang, name, text, sample in wanted:
            t = have.get((name, lang))
            try:
                if not t:
                    t = {"category": "UTILITY", **meta.ask(f"{meta.account}/message_templates", {
                        "name": name, "language": lang, "category": "UTILITY",
                        "components": [{"type": "BODY", "text": text, "example": {"body_text": [sample]}}]})}
                status = str(t.get("status") or "PENDING")
                say(f"{'OK   ' if status == 'APPROVED' else 'WAIT '} {name} ({LANGUAGES[lang]}): {status.lower()}"
                    + (", but Meta made it Marketing, which costs more" if t.get("category") == "MARKETING" else ""))
                ok = ok and status not in ("REJECTED", "PAUSED", "DISABLED")
            except WhatsAppHTTPError as exc:
                ok = False
                say(f"ERROR {name} ({LANGUAGES[lang]}): {exc}")
    return ok


def main(argv: list[str]) -> int:
    load_env_file(ENV_FILE)
    missing = [k for k in NEEDED if not (os.environ.get(k) or "").strip()]
    if missing:
        print("Fill in these settings in gate0/.env first: " + ", ".join(missing))
        return 1
    meta = Meta(os.environ)
    if "--test" in argv:
        to = mobile(input("Send the test message to which number (10 digits)? "))
        if not to:
            print("That is not a 10-digit Indian mobile number.")
            return 1
        try:
            meta.ask(f"{meta.phone_id}/messages", {"messaging_product": "whatsapp", "to": "91" + to, "type": "template",
                                                    "template": {"name": "hello_world", "language": {"code": "en_US"}}})
            print("Meta accepted the message: look at that phone's WhatsApp.")
            return 0
        except WhatsAppHTTPError as exc:
            print(f"ERROR {exc}\nIs the number in the 'To' list of Meta's API Setup page, and confirmed with the code?")
            return 1
    return 0 if setup(meta, [a for a in argv if a in LANGUAGES] or ["en"]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
