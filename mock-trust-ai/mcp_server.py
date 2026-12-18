"""Agrythm field notes MCP server (MoM 13 Dec 2026: "MCP workflow for field notes").

Lets an assistant (Claude Desktop, Claude Code) read and write the field data of the local demo:
  read:  list_farmers, get_farmer, list_calls
  write: record_visit (visit done + observations), save_advisory (product or custom), approve_advisory,
         add_farmer (a new farmer and plot), edit_farmer (change a farmer's or plot's details, or the phone)
A recorded visit or an approved advisory starts Agrythm Connect's calls exactly as the Mock Trust AI page does.

It talks over HTTP to the running demo (mock-trust-ai/run_demo.py): Mock Trust AI on MOCK_TRUST_AI_URL (default
http://127.0.0.1:8090) and Agrythm Connect on CONNECT_API_URL (default http://127.0.0.1:8000, token GATE0_API_TOKEN
from gate0/.env). It never opens a database. Phone numbers are masked in everything it returns.

Run for Claude Code / Claude Desktop (stdio):  python mock-trust-ai/mcp_server.py
Run for ChatGPT / claude.ai (web):  python mock-trust-ai/mcp_server.py --http 8095, then a public HTTPS tunnel to it;
the connector URL is https://<tunnel>/mcp/<FIELD_MCP_SECRET>. No packages needed beyond Python 3.10.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "2025-06-18"
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{3})[\s-]?(\d{2})[\s-]?(\d{4})(?!\d)")


def load_env() -> None:
    p = ROOT / "gate0" / ".env"
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def mask(obj):
    """Every phone number in the answer becomes ******1234, keys and values alike."""
    if isinstance(obj, dict):
        return {k: mask(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask(v) for v in obj]
    if isinstance(obj, str):
        return PHONE.sub(lambda m: "******" + m.group(3), obj)
    if isinstance(obj, int) and 6_000_000_000 <= obj <= 9_999_999_999:
        return "******" + str(obj)[-4:]
    return obj


class ApiError(Exception):
    pass


def http(method: str, url: str, body: dict | None = None, headers: dict | None = None, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with opener(req, timeout=30) as r:
            raw = r.read().decode("utf-8") or "{}"
    except urllib.error.HTTPError as exc:
        try:
            msg = json.loads(exc.read().decode("utf-8")).get("error") or exc.reason
        except Exception:
            msg = exc.reason
        raise ApiError(f"{exc.code}: {msg}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise ApiError(f"cannot reach {urllib.parse.urlsplit(url).netloc}: is the demo running "
                       f"(python mock-trust-ai/run_demo.py --local-farm-data)? ({exc})") from None
    return json.loads(raw)


class Field:
    """The tools, over the demo's own HTTP API."""

    def __init__(self, opener=urllib.request.urlopen):
        self.mock = os.environ.get("MOCK_TRUST_AI_URL", "http://127.0.0.1:8090").rstrip("/")
        self.connect = os.environ.get("CONNECT_API_URL", "http://127.0.0.1:8000").rstrip("/")
        self.token = os.environ.get("GATE0_API_TOKEN", "")
        self.actor = os.environ.get("FIELD_MCP_ACTOR", "Field assistant")
        self.open = opener

    def _m(self, method, path, body=None, role="admin"):
        return http(method, self.mock + path, body, {"X-Mock-Role": role, "X-Mock-Actor": self.actor}, self.open)

    # -- read ------------------------------------------------------------------------------------------------------
    def list_farmers(self, search: str = "") -> dict:
        rows = self._m("GET", "/api/farmers")
        rows = rows.get("farmers", rows) if isinstance(rows, dict) else rows
        s = search.strip().lower()
        if s:
            rows = [r for r in rows if s in json.dumps(r, ensure_ascii=False).lower()]
        return {"farmers": rows, "count": len(rows)}

    def get_farmer(self, farmer_id: str) -> dict:
        return self._m("GET", "/api/farmers/" + urllib.parse.quote(farmer_id))

    def list_calls(self, farmer_id: str = "", limit: int = 20, with_transcript: bool = False) -> dict:
        auth = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        rows = http("GET", self.connect + "/api/visit-calls", None, auth, self.open)
        rows = rows.get("calls", rows) if isinstance(rows, dict) else rows
        if farmer_id:
            rows = [r for r in rows if r.get("farmer_id") == farmer_id]
        keep = ("event_id", "farmer_id", "farmer_name", "event_type", "status", "outcome", "next_action", "next_try_at",
                "summary", "understood", "farmer_issue", "callback_time", "occurred_at", "duration_s")
        out = [{k: r.get(k) for k in keep + (("transcript",) if with_transcript else ()) if k in r}
               for r in rows[: max(1, min(int(limit or 20), 200))]]
        return {"calls": out, "count": len(out)}

    # -- write: never on a guess --------------------------------------------------------------------------------
    # Every write names the farmer and plot and is read back to the person first. Missing or unclear: the tool
    # answers with a question for the assistant to ask, and changes nothing (MoM 13 Dec; user, 18 Dec 2026).
    def _find(self, farmer: str) -> tuple[dict | None, dict | None]:
        """(the one matching farmer/plot, None) or (None, a question to ask the person)."""
        rows = self.list_farmers()["farmers"]
        brief = lambda r: {"farmer_id": r.get("farmer_id"), "name": r.get("name"), "village": r.get("village"),
                           "plot": r.get("plot") or ""}
        q = " ".join(w for w in str(farmer or "").lower().replace(",", " ").split() if w not in ("sy", "sy.", "plot", "survey"))
        if not q:
            return None, ask("Which farmer and which plot (survey/hissa) is this for?", [brief(r) for r in rows[:30]])
        exact = [r for r in rows if q == str(r.get("farmer_id", "")).lower()]
        hits = exact or [r for r in rows if all(w in " ".join(str(r.get(k) or "") for k in
                                                              ("farmer_id", "name", "village", "plot")).lower()
                                                for w in q.split())]
        if len(hits) == 1:
            return hits[0], None
        if not hits:
            return None, ask(f"No farmer or plot matches '{farmer}'. Which one is it?", [brief(r) for r in rows[:30]])
        return None, ask(f"'{farmer}' matches {len(hits)} plots. Which plot (survey/hissa) is it?", [brief(r) for r in hits])

    def record_visit(self, farmer: str = "", observations: str = "", agronomist: str = "", confirmed: bool = False) -> dict:
        rec, question = self._find(farmer)
        if question:
            return question
        if not observations.strip():
            return ask(f"What did you see at the visit to {label(rec)}?")
        if not confirmed:
            return confirm(f"Record a visit to {label(rec)} with these observations: \"{observations.strip()}\"? "
                           "Agrythm Connect will then call the farmer.")
        return self._m("POST", f"/api/farmers/{urllib.parse.quote(rec['farmer_id'])}/visits",
                       {"agronomist": agronomist, "observations": observations.strip()})

    def save_advisory(self, farmer: str = "", kind: str = "", advice: str = "", steps: list | None = None,
                      confirmed: bool = False) -> dict:
        rec, question = self._find(farmer)
        if question:
            return question
        kind = str(kind or "").lower()
        if kind not in ("custom", "product"):
            return ask("Is this advice in words (custom) or products with doses (product)?")
        if kind == "custom" and not advice.strip():
            return ask(f"What is the advice for {label(rec)}?")
        if kind == "product" and not any((st or {}).get("product") and (st or {}).get("dose") for st in steps or []):
            return ask(f"Which products and doses for {label(rec)} (product, dose, how and when)?")
        if not confirmed:
            what = advice.strip() if kind == "custom" else "; ".join(
                " ".join(str(st.get(k) or "") for k in ("product", "dose", "method", "timing")).strip() for st in steps)
            return confirm(f"Save this {kind} advisory for {label(rec)} as a draft: \"{what}\"?")
        return self._m("POST", f"/api/farmers/{urllib.parse.quote(rec['farmer_id'])}/advisory/save",
                       {"kind": kind, "notes": advice, "items": steps or []})

    def approve_advisory(self, farmer: str = "", approved_by: str = "", confirmed: bool = False) -> dict:
        rec, question = self._find(farmer)
        if question:
            return question
        if not confirmed:
            return confirm(f"Approve the saved advisory for {label(rec)}? This starts the farmer's advisory call.")
        return self._m("POST", f"/api/farmers/{urllib.parse.quote(rec['farmer_id'])}/advisory/approve",
                       # the plot's own agronomist approves, not the tool's name: the call says who approved
                       # ("Chetan Dabke has approved...") and escalations go to them (field test, 18 Dec 2026)
                       {"approved_by": approved_by or rec.get("agronomist") or self.actor})


    # -- farmers: add and edit (user, 18 Dec 2026). Same rules: ask for what is missing, read back, then save ----------
    def _agronomists(self) -> list[str]:
        roles = self._m("GET", "/api/roles")
        return [a for a in roles.get("agronomists") or [] if a and a != self.actor]

    def add_farmer(self, name: str = "", village: str = "", language: str = "", crop: str = "", agronomist: str = "",
                   plot: str = "", phone: str = "", district: str = "", fpo_operator: str = "",
                   another_plot: bool = False, confirmed: bool = False) -> dict:
        name, village, crop, agronomist = (str(x or "").strip() for x in (name, village, crop, agronomist))
        if not name:
            return ask("What is the farmer's name?")
        if not village:
            return ask(f"Which village is {name} in?")
        lang = _language(language)
        if not lang:
            return ask(f"Which language should the calls to {name} be in?", list(LANGUAGE_NAMES.values()))
        if not crop:
            return ask(f"Which crop is on {name}'s plot?")
        if not agronomist:
            return ask(f"Which agronomist looks after {name}'s plot?", self._agronomists())
        survey, hissa = _plot(plot)
        if plot.strip() and not survey:
            return ask(f"'{plot}' is not a survey/hissa number. Which plot is it (for example 190/8)?")
        same = [r for r in self.list_farmers()["farmers"] if _plain(r.get("name")) == _plain(name)
                and _plain(r.get("village")) == _plain(village)]
        if same and not another_plot:
            return ask(f"{name} in {village} is already there ({', '.join(label(r) for r in same)}). "
                       "Is this another plot of the same farmer? If yes, call again with another_plot=true; "
                       "if it is that same plot, use edit_farmer instead.",
                       [{"farmer_id": r.get("farmer_id"), "plot": r.get("plot") or ""} for r in same])
        if not confirmed:
            parts = [f"Add {name} ({village}" + (f", {district.strip()}" if district.strip() else "") + ")",
                     f"plot {plot.strip()}" if survey else "no plot number", crop, f"calls in {LANGUAGE_NAMES[lang]}",
                     f"agronomist {agronomist}", f"FPO {fpo_operator.strip()}" if fpo_operator.strip() else "",
                     f"phone {phone}" if phone.strip() else "no phone yet (it can be added later; no calls until then)"]
            return confirm("; ".join(x for x in parts if x) + "?")
        made = self._m("POST", "/api/farmers", {"name": name, "village": village, "district": district.strip(),
                                                "phone": phone.strip(), "language": lang, "consent": True,
                                                "fpo_operator": fpo_operator.strip()})
        fid = made["farmer_id"]
        # a new farmer starts as a copy of a demo farm: the plot's own details replace it, and the copy's variety,
        # stage and planting dates are cleared so nothing of the demo farmer is said to this one
        values = {"crop_cycles.crop": crop, "crop_cycles.variety": "", "crop_cycles.stage": "",
                  "farmers.agronomist": agronomist, "farms.survey_no": survey, "farms.hissa_no": hissa}
        self._m("POST", f"/api/farmers/{urllib.parse.quote(fid)}/edit", {"values": values})
        return {"added": fid, "name": name, "village": village, "plot": plot.strip(), "phone_on_file": bool(phone.strip())}

    def edit_farmer(self, farmer: str = "", changes: dict | None = None, confirmed: bool = False) -> dict:
        rec, question = self._find(farmer)
        if question:
            return question
        changes = {k: v for k, v in (changes or {}).items() if v is not None}
        if not changes:
            return ask(f"What should change for {label(rec)}? One or more of: {', '.join(EDITABLE)}.")
        unknown = [k for k in changes if k not in EDITABLE]
        if unknown:
            return ask(f"{', '.join(unknown)} cannot be changed here. Which of these did you mean: {', '.join(EDITABLE)}?")
        values, phone = {}, None
        for k, v in changes.items():
            v = str(v).strip() if not isinstance(v, bool) else v
            if k == "phone":
                phone = v
            elif k == "language":
                lang = _language(v)
                if not lang:
                    return ask("Which language should the calls be in?", list(LANGUAGE_NAMES.values()))
                values["farmers.language"] = lang
            elif k == "plot":
                survey, hissa = _plot(v)
                if not survey:
                    return ask(f"'{v}' is not a survey/hissa number. Which plot is it (for example 190/8)?")
                values.update({"farms.survey_no": survey, "farms.hissa_no": hissa})
            elif k == "active":
                values["farmers.active"] = v if isinstance(v, bool) else _plain(v) in ("yes", "true", "1", "on")
            else:
                values[EDITABLE[k]] = v
        if not confirmed:
            what = "; ".join(f"{k} to {'(removed)' if k == 'phone' and not v else v}" for k, v in changes.items())
            return confirm(f"Change {label(rec)}: {what}?")
        fid = urllib.parse.quote(rec["farmer_id"])
        if values:
            self._m("POST", f"/api/farmers/{fid}/edit", {"values": values})
        if phone is not None:
            self._m("POST", f"/api/farmers/{fid}/phone", {"phone": phone})
        return {"farmer_id": rec["farmer_id"], "changed": sorted(changes)}

def label(rec: dict) -> str:
    return f"{rec.get('name')} ({rec.get('village')}" + (f", plot {rec['plot']}" if rec.get("plot") else "") + ")"


LANGUAGE_NAMES = {"kn": "Kannada", "hi": "Hindi", "te": "Telugu", "en": "English"}
EDITABLE = {"name": "farmers.name", "language": "farmers.language", "village": "farmers.village",
            "district": "farmers.district", "agronomist": "farmers.agronomist", "fpo_operator": "farmers.fpo_operator",
            "crop": "crop_cycles.crop", "variety": "crop_cycles.variety", "plot": "", "active": "farmers.active",
            "phone": ""}


def _plain(x) -> str:
    return " ".join(str(x or "").lower().split())


def _language(x) -> str:
    """'Kannada', 'kannada', 'kn' -> 'kn'; anything else -> ''."""
    v = _plain(x)
    return v if v in LANGUAGE_NAMES else next((k for k, n in LANGUAGE_NAMES.items() if n.lower() == v), "")


def _plot(x) -> tuple[str, str]:
    """'190/8', 'Sy 190/8', '190' -> (survey, hissa); not a plot number -> ('', '')."""
    m = re.fullmatch(r"(?:sy\.?\s*(?:no\.?)?\s*)?(\d+[a-z]?)(?:\s*[/-]\s*(\w+))?", _plain(x))
    return (m.group(1), m.group(2) or "") if m else ("", "")


def ask(question: str, options: list | None = None) -> dict:
    """Nothing was changed: the assistant must ask the person this, then call the tool again with the answer."""
    return {"status": "needs_answer", "ask_the_person": question, **({"options": options} if options else {}),
            "changed": False}


def confirm(summary: str) -> dict:
    return {"status": "needs_confirmation", "ask_the_person": summary,
            "then": "only after the person says yes, call the same tool again with the same values and confirmed=true",
            "changed": False}


def _schema(props: dict, required: list) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


S = {"type": "string"}
B = {"type": "boolean"}
TOOLS = [
    {"name": "list_farmers", "title": "List farmers",
     "description": "Farmers and plots in Mock Trust AI (one record per plot, e.g. Sy 190/8), with advisory status. "
                    "Optional search text (name, village, plot).",
     "inputSchema": _schema({"search": S}, []), "annotations": {"readOnlyHint": True}},
    {"name": "get_farmer", "title": "Farmer details",
     "description": "One farmer/plot: crop, variety, planting date, soil test, field work, last visit, advisory.",
     "inputSchema": _schema({"farmer_id": S}, ["farmer_id"]), "annotations": {"readOnlyHint": True}},
    {"name": "list_calls", "title": "Agrythm Connect calls",
     "description": "Visit and advisory calls from Agrythm Connect, newest first: status, outcome, summary, next try.",
     "inputSchema": _schema({"farmer_id": S, "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                             "with_transcript": {"type": "boolean"}}, []),
     "annotations": {"readOnlyHint": True}},
    {"name": "record_visit", "title": "Record a field visit",
     "description": "Marks a farm visit done with what was seen; Agrythm Connect then calls the farmer. 'farmer' is the "
                    "farmer's name, id or plot (survey/hissa). Never guess: if the tool answers needs_answer, ask the "
                    "person that question; it answers needs_confirmation until confirmed=true after the person's yes.",
     "inputSchema": _schema({"farmer": S, "observations": S, "agronomist": S, "confirmed": B}, []),
     "annotations": {"readOnlyHint": False, "destructiveHint": False}},
    {"name": "save_advisory", "title": "Save an advisory draft",
     "description": "Saves an advisory draft for a farmer's plot (approve_advisory is needed before any call). kind "
                    "'custom': advice in words; 'product': steps with product, dose, method, timing. Ask the person for "
                    "anything missing; confirmed=true only after they say yes.",
     "inputSchema": _schema({"farmer": S, "kind": {"type": "string", "enum": ["custom", "product"]}, "advice": S,
                             "steps": {"type": "array", "items": _schema(
                                 {"product": S, "dose": S, "method": S, "timing": S}, ["product"])},
                             "confirmed": B}, []),
     "annotations": {"readOnlyHint": False, "destructiveHint": False}},
    {"name": "approve_advisory", "title": "Approve the advisory",
     "description": "Approves a plot's saved advisory, which starts the farmer's advisory call. confirmed=true only "
                    "after the person says yes to the read-back.",
     "inputSchema": _schema({"farmer": S, "approved_by": S, "confirmed": B}, []),
     "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True}},
    {"name": "add_farmer", "title": "Add a farmer",
     "description": "Adds a farmer and their plot (one record per plot). Needs name, village, call language, crop and "
                    "agronomist; plot (survey/hissa, e.g. 190/8), phone, district and FPO are optional. A farmer with the "
                    "same name and village already there: it asks whether this is another plot (another_plot=true). "
                    "Never guess: ask the person what the tool asks; confirmed=true only after their yes.",
     "inputSchema": _schema({"name": S, "village": S, "language": S, "crop": S, "agronomist": S, "plot": S, "phone": S,
                             "district": S, "fpo_operator": S, "another_plot": B, "confirmed": B}, []),
     "annotations": {"readOnlyHint": False, "destructiveHint": False}},
    {"name": "edit_farmer", "title": "Edit a farmer",
     "description": "Changes a farmer's or plot's details. 'farmer' is the name, id or plot. 'changes' holds one or more "
                    "of: name, language, village, district, agronomist, fpo_operator, crop, variety, plot (survey/hissa), "
                    "active, phone ('' removes it). Read back first; confirmed=true only after the person's yes.",
     "inputSchema": _schema({"farmer": S, "changes": {"type": "object", "additionalProperties": True}, "confirmed": B},
                            []),
     "annotations": {"readOnlyHint": False, "destructiveHint": False}},
]


INSTRUCTIONS = ("Agrythm field notes. Never guess a farmer, plot or value. When a tool answers needs_answer, ask the "
                "person exactly that question (show the options) and call again with their answer. When it answers "
                "needs_confirmation, read it back and call again with confirmed=true only after a clear yes.")


def handle(field: Field, msg: dict) -> dict | None:
    """One JSON-RPC message in, its answer out (None for a notification)."""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None                                   # notifications/initialized and the like
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion") or PROTOCOL, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "agrythm-field", "version": "0.1.0"},
                  "instructions": INSTRUCTIONS}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        fn = getattr(field, name, None) if name in {t["name"] for t in TOOLS} else None
        if fn is None:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name!r}"}}
        try:
            data = mask(fn(**args))
            result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=1)}],
                      "structuredContent": data if isinstance(data, dict) else {"result": data}}
        except (ApiError, TypeError, ValueError) as exc:
            result = {"content": [{"type": "text", "text": mask(str(exc))}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method {method!r} not found"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve_http(field: Field, port: int, secret: str) -> None:
    """Streamable HTTP for ChatGPT and claude.ai (remote connectors): POST /mcp/<secret>, one JSON answer each.
    The secret in the path is the only key (ChatGPT connectors allow 'no authentication' plus a private URL)."""
    import hmac
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def _ok_path(self) -> bool:
            given = self.path.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
            return self.path.startswith("/mcp/") and hmac.compare_digest(given, secret)

        def _send(self, code: int, body: dict | None = None):
            raw = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            if not self._ok_path():
                return self._send(404, {"error": "not found"})
            try:
                msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            batch = msg if isinstance(msg, list) else [msg]
            out = [r for r in (handle(field, m) for m in batch) if r is not None]
            if not out:
                return self._send(202)
            self._send(200, out if isinstance(msg, list) else out[0])

        def do_GET(self):                                # no server-to-client stream: answers come with each POST
            self._send(405 if self._ok_path() else 404, {"error": "use POST"})

        def do_DELETE(self):
            self._send(200 if self._ok_path() else 404, {})

        def log_message(self, *a):                       # no request lines (they hold the secret path)
            pass

    print(f"agrythm-field MCP on http://127.0.0.1:{port}/mcp/<FIELD_MCP_SECRET>", file=sys.stderr)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


def main() -> None:
    load_env()
    field = Field()
    if "--http" in sys.argv:
        secret = os.environ.get("FIELD_MCP_SECRET", "")
        if len(secret) < 24:
            raise SystemExit("Set FIELD_MCP_SECRET in gate0/.env (at least 24 random characters) before --http.")
        i = sys.argv.index("--http")
        serve_http(field, int(sys.argv[i + 1]) if len(sys.argv) > i + 1 else 8095, secret)
        return
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            answer = handle(field, json.loads(line))
        except json.JSONDecodeError:
            answer = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if answer is not None:
            sys.stdout.write(json.dumps(answer, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
