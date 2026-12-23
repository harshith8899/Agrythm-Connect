"""HTTP API for the React dashboard. Same routes the dashboard already calls, served from the real backend service.

    cd gate0/backend
    python -m weathercall.server            listens on http://127.0.0.1:8000  (PORT / GATE0_API_HOST to change)

    GET  /api/health                         GET  /api/orchestrator/status
    GET  /api/calls   GET /api/calls/<id>    POST /api/orchestrator/auto-dispatch   {"enabled": true|false}
    GET  /api/farmers                        POST /api/orchestrator/run-now         send today's calls now
    POST /api/tick             wake-up for an outside timer: runs one pass of what is due (retries, callbacks, the daily send)
    POST /api/farmers/<id>/call  place a call now for one farmer; body {"mode": "retry"} follows the retry rules (default),
                                 {"mode": "test"} is a test call kept as its own row, outside the retry rules
    POST /api/farmers          add one farmer;  PUT/PATCH /api/farmers/<id>  edit one (also active and consent)
    DELETE /api/farmers/<id>   remove one farmer and all their records, permanently
    POST /api/farmers/import   (CSV text)    POST /api/calls/send-now               (same; /trigger-demo kept as alias)
    GET  /api/callbacks                      GET  /api/weather?lat=..&lon=..
    GET  /api/farm-data/farmers  farmers from the farmer tables (ACK-106 reader), demo ones marked, phones masked
    GET  /api/farmers also lists the farmers from the farmer tables (source "Trust AI"), after the dashboard's own
    GET  /api/farmers/<id>/call-options  a Trust AI farmer: which visit acknowledgement / advisory call can be placed, done when
    POST /api/farmers/<id>/trust-ai-call {"call_type": "visit_acknowledgement" | "prescription", "again": false}
    POST /api/farmers/<id>/call also works for a Trust AI farmer (a weather call, kept like any other)
    GET  /api/system/checks                  connection checks: backend, database, weather API, Sarvam, phone line
    GET  /api/usage   POST /api/usage        calls, billed minutes and an estimated amount from Sarvam's records; POST sets the
                                             per-minute rate {"sarvam_rate": 3.5}, or the Credits Left from Sarvam's Billing page {"sarvam_balance": 500}
                                             (Sarvam has no API for the balance, so it is that figure minus the spend since)

Phone numbers are shown only to someone signed in (user, 18 Dec 2026), masked for anyone else and never logged. CORS allows only the origins in GATE0_CORS_ORIGINS
(default: the local dashboard); set it to the hosted dashboard's address in production. There is no login yet.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .call_log_delete import DeletedCalls
from .call_switch import CallSwitch
from .cli import ENV_FILE, load_env_file
from .consultation import ConnectFarmers, Consultations
from .db import is_postgres
from .preonboarding import File, PreOnboarding
from .service import SIM_PHONE, DashboardService, hide_phones
from .state_machine import ConcurrencyConflictError, InvalidTransitionError, UnauthorizedTransitionError
from .system import SystemChecks
from .adapters.farm_data_reader import FarmDataReader
from .visits import ADVISORY_FIRST, UNDERSTOOD_LABEL, VisitCalls

MAX_BODY = 2 * 1024 * 1024
MAX_UPLOAD = 15 * 1024 * 1024              # a 10 MB report as base64, from someone signed in
DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"

_SIGNING_SECRET = secrets.token_bytes(32)


def _get_signing_secret() -> bytes:
    secret = os.environ.get("GATE0_AUTH_SECRET") or os.environ.get("GATE0_API_TOKEN")
    if secret:
        return hashlib.sha256(secret.encode("utf-8")).digest()
    return _SIGNING_SECRET


def create_session_token(username: str, ttl_seconds: int = 86400 * 7, role: str = "ops_manager") -> str:
    """Creates an HMAC-signed session token containing username, role, and expiration timestamp."""
    exp = int(time.time()) + ttl_seconds
    payload = json.dumps({"u": username, "r": role, "exp": exp}, separators=(",", ":")).encode("utf-8")
    sig = hmac.new(_get_signing_secret(), payload, hashlib.sha256).digest()
    p_b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    s_b64 = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{p_b64}.{s_b64}"


def verify_session_claims(token_str: str) -> dict | None:
    """Verify HMAC signature and expiry, returning {'username', 'role'} or None."""
    try:
        parts = token_str.strip().split(".")
        if len(parts) != 2:
            return None
        p_b64 = parts[0] + "=" * (-len(parts[0]) % 4)
        s_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = base64.urlsafe_b64decode(p_b64.encode("ascii"))
        sig = base64.urlsafe_b64decode(s_b64.encode("ascii"))
        expected_sig = hmac.new(_get_signing_secret(), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        data = json.loads(payload.decode("utf-8"))
        if float(data.get("exp", 0)) <= time.time():
            return None
        return {"username": str(data.get("u") or ""), "role": str(data.get("r") or "ops_manager")}
    except Exception:
        return None


def verify_session_token(token_str: str) -> bool:
    """Verifies that the session token is signed with the server secret and has not expired."""
    return verify_session_claims(token_str) is not None


def trust_ai_directory_rows(summaries: list[dict], own_ids: set[str]) -> list[dict]:
    """Farmers from the farmer tables (Trust AI) shaped like the Farmer Directory's rows, so they show as cards with the
    rest. Marked source "Trust AI": they are changed in Trust AI (no edit or delete here) and never in the daily weather
    run. Their Call button offers a weather, visit acknowledgement or advisory call. A farmer already in the directory is
    not repeated."""
    return [{"farmer_id": s["farmer_id"], "farmer_name": s["name"], "phone_number": s["phone"],
             "preferred_language": s["language"], "village": s["village"], "district": s["district"],
             "state": s.get("state", ""), "located": bool(s.get("located")),
             "call_consent": "Yes" if s["consent"] else "No", "active": "Yes" if s["active"] else "No", "email": "",
             "source": "Trust AI", "is_demo": bool(s["is_demo"]), "crop": s.get("crop", ""), "agronomist": s.get("agronomist", ""), "fpo": s.get("fpo", ""),
             "advisory_status": s.get("advisory_status", "")}
            for s in summaries if s["farmer_id"] not in own_ids]


_VISIT_LABEL = {"visit_completed": "Observation call", "prescription_approved": "Advisory call",
                "bill_ready": "FPO products-ready call", "spray_check": "After-spray check call",
                "inbound_call": "Incoming call"}                     # ACK-114: the farmer rang about his advisory


_PART = (("visit_completed", "Observation"), ("prescription_approved", "Advisory"), ("bill_ready", "Products-ready"))
_LEAD = ("prescription_approved", "bill_ready", "visit_completed")      # whose record stands for the call
_TOLD_WITH = re.compile(r"evening call with the farmer's other plots \((.+?)\)")


def one_per_call(calls: list[dict], who: dict) -> list[tuple[dict, list[dict]]]:
    """(the record that stands for the call, every record told in it): a visit, an advisory and an FPO bill that go in
    one call are one line in Call Logs, not one each (user, 18 Dec 2026). Records not held for the set time stay alone."""
    by_id = {c["event_id"]: c for c in calls}
    lead_of: dict[str, str] = {}
    waiting: dict[tuple, list[dict]] = {}
    for c in calls:
        told = _TOLD_WITH.search(c.get("next_action") or "")
        if told and told.group(1) in by_id:                          # told, or being told, in that call
            lead_of[c["event_id"]] = told.group(1)
        elif c.get("waited") == "evening" and c.get("status") == "waiting" and c.get("next_try_at"):
            f = who.get(c["farmer_id"], {})                          # still queued: same farmer, same time, one call
            person = (f["phone"], c.get("farmer_name") or f.get("name")) if f.get("phone") else (c["farmer_id"],)
            waiting.setdefault((*person, c["next_try_at"]), []).append(c)
        elif c.get("status") == "skipped" and (c.get("next_action") or "").startswith(ADVISORY_FIRST):
            day = (c.get("received_at") or "")[:10]                  # the visit was told in that day's advisory call
            adv = [a for a in calls if a["event_type"] == "prescription_approved" and a["farmer_id"] == c["farmer_id"]
                   and a.get("waited") == "evening" and (a.get("received_at") or "")[:10] == day
                   and (a.get("received_at") or "") >= (c.get("received_at") or "")] if c.get("waited") == "evening" else []
            if adv:
                lead_of[c["event_id"]] = min(adv, key=lambda a: a["received_at"])["event_id"]
    for group in waiting.values():
        best = min(group, key=lambda c: _LEAD.index(c["event_type"]) if c["event_type"] in _LEAD else len(_LEAD))
        for c in group:
            if c is not best:
                lead_of[c["event_id"]] = best["event_id"]

    def top(eid: str) -> str:
        seen = set()
        while eid in lead_of and eid not in seen:
            seen.add(eid)
            eid = lead_of[eid]
        return eid
    groups: dict[str, list[dict]] = {}
    for c in calls:
        groups.setdefault(top(c["event_id"]), []).append(c)
    return [(by_id[eid], sorted(g, key=lambda c: c["event_id"] != eid)) for eid, g in groups.items()]


def _call_label(group: list[dict]) -> str:
    """'Observation call', 'Advisory call', or both: 'Observation + Advisory call' (named so by the user, 18 Dec 2026)."""
    kinds = {c.get("event_type") for c in group}
    if len(kinds) == 1:
        return _VISIT_LABEL.get(next(iter(kinds)), "Trust AI call")
    return " + ".join(name for kind, name in _PART if kind in kinds) + " call"


def visit_call_rows(calls: list[dict], summaries: list[dict], max_attempts: int = 3, today_date: str = "") -> list[dict]:
    """The visit acknowledgement and advisory calls (Trust AI loop) as Call Logs rows, next to the weather calls. The
    status is the dashboard's usual word; the disposition shows the standard outcome and the next action. Phone masked."""
    who = {f["farmer_id"]: f for f in summaries}
    out = []
    for c, group in one_per_call(calls, who):
        f = who.get(c["farmer_id"], {})
        st, outcome = c.get("status") or "", c.get("outcome") or ""
        if st == "skipped" and (c.get("next_action") or "").startswith(ADVISORY_FIRST):
            continue                                    # the advisory came first: no call was needed, nothing to log
        if st in ("received", "calling", "waiting", "retrying") and outcome == "Unresolved":
            outcome = ""                                # not finished yet: no outcome (it is not "Unresolved")
        if st in ("received", "calling", "waiting"):     # waiting: held until 05:00 (ACK-79)
            status = "In Call" if st == "calling" else "In Queue"
        elif st == "retrying":
            status = "Retrying"
        elif st == "cancelled":
            status = "Cancelled"
        elif st == "skipped":
            status = "Skipped"
        elif st in ("no_answer", "busy"):
            status = "Unanswered"
        elif st == "failed":
            status = "Failed"
        elif outcome == "Completed":
            status = "Completed"
        elif outcome == "Follow-up Required":
            status = "Callback Requested"
        else:
            status = "Needs Attention"                  # Human Escalation, or answered but not confirmed
        disposition = f"{outcome}: {c.get('next_action') or ''}".strip(": ") if outcome else (c.get("note") or st)
        if st in ("waiting", "retrying"):
            disposition = c.get("next_action") or disposition
        if st == "calling" and c.get("duration_s"):
            disposition = "Call ended, reading what the agent recorded"
        next_at = c.get("next_try_at") or ""
        day = (c.get("received_at") or "")[:10]
        w = c.get("weather") or {}
        out.append({
            "call_id": c["event_id"], "call_type": _call_label(group),
            "event_ids": [x["event_id"] for x in group],               # every record this one call covers
            "farmer_ids": list(dict.fromkeys(x["farmer_id"] for x in group)),      # one per plot
            "outcome": outcome, "farmer_id": c["farmer_id"], "farmer_name": c.get("farmer_name") or f.get("name") or c["farmer_id"],
            "phone_number": f.get("phone", ""), "village": f.get("village", ""), "district": f.get("district", ""),
            "location": ", ".join(x for x in (f.get("village"), f.get("district")) if x), "language": f.get("language", ""),
            "call_date": day, "created_at": c.get("updated_at") or c.get("received_at"), "status": status,
            "disposition": disposition, "note": c.get("note") or "", "summary": c.get("summary") or "",
            "duration_seconds": c.get("duration_s") or 0, "attempts_used": c.get("attempts") or (0 if st in ("received", "waiting") else 1),
            "max_attempts": max_attempts, "retry_count": max(0, (c.get("attempts") or 1) - 1),
            "next_attempt_at": datetime.fromisoformat(next_at).strftime("%d %b, %I:%M %p") if next_at else None, "call_packet": c.get("packet"),
            "weather_given": bool(w), "weather_temp": f"{w['temp_min']}-{w['temp_max']}" if w else None,   # only when it was told
            "weather_windspeed": w.get("wind"), "weather_rainfall": w.get("rain"), "weather_humidity": w.get("humidity"),
            "weather_source": w.get("source", ""), "callback_requested_text": c.get("callback_time") or "", "transcript": c.get("transcript") or [],
            "attempts_log": [], "is_test": False,
            "direction": "incoming" if c.get("event_type") == "inbound_call" else "outgoing", "agronomist": c.get("agronomist") or "",
            "farmer_issue": c.get("farmer_issue") or "", "written_back": c.get("written_back") or "",
            "attempt_id": c.get("call_id") or "",
            "is_today": bool(today_date and day == today_date), "messages_sent": 0, "message_sent": c.get("message_sent") or "",
            "understood": UNDERSTOOD_LABEL.get(c.get("understood") or "", ""),   # ACK-83, advisory calls only
            "spray_record": _spray_lines(c.get("spray"))})                     # ACK-89
    return out


_SPRAY_LABEL = (("planned_spray_at", "Plans to spray"), ("spray_time", "Sprayed at"),
                ("deviation", "Not as advised"), ("spray_notes", "Other details"), ("barrier", "Not sprayed because"))


def _spray_lines(spray) -> list[str]:
    """ACK-89: what the farmer said about spraying, as short lines for the call's details."""
    if not isinstance(spray, dict):
        return []
    return [f"{label}: {str(spray[k]).replace('_', ' ')}" for k, label in _SPRAY_LABEL if spray.get(k)]



MOCK_PREFIX = "/api/mock-trust-ai"


def mock_settings(env, port: int) -> bool:
    """MOCK_TRUST_AI=on: the mock Trust AI runs inside this server until the real one is given (user, 11 Dec 2026). Fills in
    what connects the two, in env, and says whether to start it. A real TRUST_AI_BASE_URL always wins: then no mock."""
    if str(env.get("MOCK_TRUST_AI") or "").strip().lower() not in ("1", "on", "true", "yes"):
        return False
    base = f"http://127.0.0.1:{port}{MOCK_PREFIX}"
    if (env.get("TRUST_AI_BASE_URL") or "").strip() not in ("", base):
        return False
    env["TRUST_AI_BASE_URL"] = base
    for name in ("TRUST_AI_TOKEN", "TRUST_AI_WEBHOOK_SECRET"):       # between the two halves of this process only
        if not (env.get(name) or "").strip():
            env[name] = secrets.token_urlsafe(32)
    return True


def start_mock(db_target: str, env, port: int, dialler):
    """The mock on the same farmer tables; None (with the reason printed) if it cannot start: never stops the API."""
    try:
        from trust_ai_demo.server import MockTrustAI
        live = bool(getattr(dialler, "live", False))
        mode = "Calls: REAL for farmers you add" if live else "Calls: simulated (no phone rings)"
        return MockTrustAI(db_target=db_target, env={
            "CONNECT_EVENTS_URL": f"http://127.0.0.1:{port}/api/trust-ai/events",
            "CONNECT_BASE_URL": f"http://127.0.0.1:{port}",
            "CONNECT_API_TOKEN": env.get("GATE0_API_TOKEN", ""),
            "MOCK_CALL_MODE": mode,
            "TRUST_AI_WEBHOOK_SECRET": env["TRUST_AI_WEBHOOK_SECRET"], "TRUST_AI_TOKEN": env["TRUST_AI_TOKEN"],
            "GATE0_VISIT_TEST_PHONE": env.get("GATE0_VISIT_TEST_PHONE", ""),
            "GEMINI_API_KEY": env.get("GEMINI_API_KEY", ""),
            "GOOGLE_API_KEY": env.get("GOOGLE_API_KEY", ""),
            "GOOGLE_SHEETS_KEY": env.get("GOOGLE_SHEETS_KEY", ""), "FIELD_SHEET": env.get("FIELD_SHEET", ""),
            "GEMINI_OCR_MODEL": env.get("GEMINI_OCR_MODEL", ""),
            "GEMINI_NOTES_MODEL": env.get("GEMINI_NOTES_MODEL", ""),
            "FPO_OCR_PROVIDER": env.get("FPO_OCR_PROVIDER", ""),
            "TESSERACT_CMD": env.get("TESSERACT_CMD", "")})
    except Exception as exc:
        print(f"Mock Trust AI not started: {type(exc).__name__}", flush=True)
        return None


def start_consultation(service, visits, target: str, farm_target: str, env, **kw):
    """Farmer consultation (consultation.py). target: where its tables are; farm_target: where the farmer tables are.
    None (with the reason printed) if it cannot start: never stops the API."""
    try:
        consult = Consultations(target, ConnectFarmers(service, FarmDataReader(farm_target)), env=env, **kw)
        consult.connect(service, visits)
        return consult
    except Exception as exc:
        print(f"Consultation not started: {type(exc).__name__}", flush=True)
        return None


def make_handler(
    service: DashboardService,
    origins: set[str],
    system: SystemChecks | None = None,
    token: str = "",
    admin_user: str | None = None,
    admin_password: str | None = None,
    require_auth: bool | None = None,
    visits: VisitCalls | None = None,
    farm_target: str | None = None,
    operators: dict[str, dict] | None = None,
    mock=None,
    pre=None,
):
    """token: when set, every /api call except /api/health must send it as the X-API-Token header or Bearer token."""
    system = system or SystemChecks(service)
    visits = visits or VisitCalls(service)               # call 01 of the advisory loop, started by Trust AI events
    if pre is not None:                                  # Meta's delivery reports also tell us who is not on WhatsApp
        pre.on_other_status = service.whatsapp_status
    # ACK-106: farmers from the farmer tables (read only, phones masked); farm_target: where those tables are, when
    # not in the dashboard's own database (run_demo keeps its call records in a local file, the farmer tables in Supabase)
    farm_reader = FarmDataReader(farm_target or service.db_path, include_demo=True)
    farm_reader.prepare()                                # creates any missing farmer table (ACK-104)
    if service.state_store.farm_reader is None:
        service.state_store.farm_reader = farm_reader
    if visits.farmers is None:
        visits.farmers = farm_reader                     # ACK-79: visit calls read these tables when Trust AI is not connected
    def trust_ai_options(fid: str) -> dict:
        """What the Call chooser offers a Trust AI farmer besides the weather call: each call, why it cannot be placed
        (if so), what it is about, and when it was last completed for that same visit or prescription."""
        p = farm_reader.get_profile(fid)
        if p is None:
            raise KeyError(fid)
        base = "" if p.consent else "No call consent"
        base = base or ("" if p.active else "Farmer is inactive")
        cycle = p.crop_cycle.cycle_id if p.crop_cycle else ""
        v, a = p.last_visit, p.advisory
        ack_ref, rx_ref = (v.visit_id if v else ""), (a.advisory_id if a else "")
        return {
            "farmer_id": fid,
            "trust_ai_calls_live": bool(getattr(visits.dialler, "live", False)),   # real visit/advisory calls, or simulated
            "visit_acknowledgement": {
                "why": base or ("" if v and cycle else "No field visit recorded yet"),
                "detail": (f"Visit on {v.done_at[:10]} by {v.visited_by or p.agronomist or 'the agronomist'}" if v else ""),
                "done_at": visits.last_completed(fid, "visit_acknowledgement", ack_ref) if ack_ref else ""},
            "prescription": {
                "why": base or ("" if a and a.status == "approved" and cycle else
                                "The advisory is not approved yet" if a else "No advisory yet"),
                "detail": (f"Advisory version {a.version} ({a.status})" if a else ""),
                "done_at": visits.last_completed(fid, "prescription", rx_ref) if rx_ref else ""},
        }

    deleted_calls = DeletedCalls(service)

    def all_call_rows() -> list[dict]:
        return service.calls() + visit_call_rows(visits.calls(500), farm_reader.summaries(), visits.max_attempts,
                                                 today_date=service._now().date().isoformat())

    def visit_row(cid: str) -> dict | None:
        return next((c for c in visit_call_rows(visits.calls(500), farm_reader.summaries(), visits.max_attempts)
                     if cid in c["event_ids"]), None)

    def is_deleted(call: dict | None) -> bool:
        return call is not None and not deleted_calls.split([call])[0]

    def trust_ai_call(fid: str, call_type: str, again: bool) -> dict:
        p = farm_reader.get_profile(fid)
        if p is None:
            raise KeyError(fid)
        why = trust_ai_options(fid).get(call_type, {}).get("why") if call_type in ("visit_acknowledgement", "prescription") else ""
        if why:
            raise ValueError(why)
        ref = (p.last_visit.visit_id if p.last_visit else "") if call_type == "visit_acknowledgement" else               (p.advisory.advisory_id if p.advisory else "")
        agronomist = (p.last_visit.visited_by if p.last_visit else "") or p.agronomist
        return visits.place_by_hand(fid, call_type, p.crop_cycle.cycle_id if p.crop_cycle else "", ref, agronomist, again)

    def keep_trust_ai_copy(fid: str) -> None:
        """Before a weather call by hand: a Trust AI farmer gets (or refreshes) its copy among the dashboard's farmers."""
        if any(f["farmer_id"] == fid for f in service.farmers()):
            return
        p, ctx = farm_reader.get_profile(fid), farm_reader.get_context(fid)
        if p is not None and ctx is not None and p.is_demo and not ctx.phone:   # a demo farmer has no phone: placeholder
            from dataclasses import replace
            ctx = replace(ctx, phone=SIM_PHONE)
        if p is not None and ctx is not None:
            service.keep_trust_ai_farmer(ctx, p.village, p.district, p.state, simulated=p.is_demo)

    def line_copies(fids: list[str] | None) -> None:
        """Real Trust AI farmers get a copy here before the incoming line is told who may ring: they get our observation and
        advisory calls, so they ring back (20 Dec 2026). A copy is never in the daily weather run. One deleted in Trust AI
        is switched off, so his number is not greeted by name any more."""
        if farm_reader is None:
            return
        there = farm_reader.list_farmer_ids()
        if getattr(farm_reader, "last_error", ""):
            return                                           # the tables could not be read: nothing is changed
        for fid in there:
            if fids is None or fid in fids:
                ctx = farm_reader.get_context(fid)
                if ctx is not None and ctx.phone:
                    keep_trust_ai_copy(fid)
        if fids is None and there:
            with service.lock:
                for (fid,) in service.db.execute("SELECT farmer_id FROM dash_farmers WHERE source='trust_ai' AND active=1").fetchall():
                    if fid not in there:
                        service.db.execute("UPDATE dash_farmers SET active=0 WHERE farmer_id=?", (fid,))
                service.db.commit()
    service.line_copies = line_copies

    consult = getattr(service, "consult", None)
    if consult is not None:
        def line_knows(fid: str) -> None:                    # a farmer with a plan rings us: the line must know the number
            keep_trust_ai_copy(fid)
            service._refresh_inbound_later([fid], force=True)   # at once: the farmer may ring right after getting the plan
        consult.on_subscribed = line_knows

    effective_admin_user = admin_user if admin_user is not None else os.environ.get("GATE0_ADMIN_USER", "")
    effective_admin_pass = admin_password if admin_password is not None else os.environ.get("GATE0_ADMIN_PASSWORD", "")
    effective_token = token or os.environ.get("GATE0_API_TOKEN", "")
    op_map: dict[str, dict] = {}
    if operators:
        op_map.update(operators)
    elif os.environ.get("GATE0_OPERATORS"):
        try:
            loaded = json.loads(os.environ["GATE0_OPERATORS"])
            if isinstance(loaded, dict):
                op_map.update(loaded)
        except ValueError:
            pass
    if require_auth is None:
        require_auth = bool(effective_token or effective_admin_user or effective_admin_pass or op_map)

    def is_valid_token(cand: str) -> bool:
        if not cand:
            return False
        cand_bytes = cand.strip().encode("utf-8")
        if effective_token and hmac.compare_digest(cand_bytes, effective_token.encode("utf-8")):
            return True
        return verify_session_token(cand)

    def actor_from_request(headers) -> tuple[str, str]:
        auth = headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            claims = verify_session_claims(auth[7:].strip())
            if claims and claims.get("username"):
                return claims["username"], claims.get("role", "ops_manager")
        if effective_admin_user.strip():
            return effective_admin_user.strip(), "ops_manager"
        return "ops_admin", "ops_manager"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):            # no request logging: URLs and bodies could hold farmer data
            pass

        def _cors(self):
            origin = self.headers.get("Origin", "")
            if "*" in origins or origin in origins:
                self.send_header("Access-Control-Allow-Origin", "*" if "*" in origins else origin)
                self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, Accept, X-API-Token, X-Activity-Snapshot")

        def _extract_token(self) -> str:
            auth = self.headers.get("Authorization", "").strip()
            if auth.lower().startswith("bearer "):
                return auth[7:].strip()
            return self.headers.get("X-API-Token", "").strip()

        def _denied(self, path: str) -> bool:
            """True (after answering 401) when a token is required and the request does not carry it."""
            if path in ("/api/health", "/api/auth/login", "/api/trust-ai/events", "/api/agent/weather",
                        "/api/agent/consultation", "/api/agent/dose-conversion"):                                  # own signature / token
                return False
            if not require_auth:
                return False
            sent = self._extract_token()
            if sent and is_valid_token(sent):
                return False
            self._send(401, {"error": "unauthorized"})
            return True

        def _send_audio(self, data: bytes, filename: str = "recording.wav") -> None:
            safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", filename or "recording.wav")
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'inline; filename="{safe_name}"')
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            self.wfile.write(data)

        def _send_file(self, f: File) -> None:
            self.send_response(200)
            self.send_header("Content-Type", f.mime)
            self.send_header("Content-Length", str(len(f.data)))
            self.send_header("Content-Disposition", f'attachment; filename="{f.name}"')
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self._cors()
            self.end_headers()
            self.wfile.write(f.data)

        def _whatsapp(self, query: dict | None = None) -> None:
            """Meta's webhook: its one-time check of our address (GET), and what farmers send us (POST, signed)."""
            if query is not None:
                challenge = pre.verify(query) if pre else None
                return self._send_file(File(challenge.encode(), "challenge.txt", "text/plain")) if challenge else \
                    self._send(403, {"error": "forbidden"})
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, {"error": "request body is too large"})
            try:
                code = pre.webhook(self.rfile.read(n), self.headers.get("X-Hub-Signature-256", "")) if pre else 503
            except Exception:
                code = 500                               # Meta sends it again later
            return self._send(code, {"ok": code == 200})
        def _signed_in(self) -> bool:
            """A person signed in on the dashboard. The API token alone is not one: the Cloudflare Worker adds it to every
            request, also a stranger's, so it never shows phone numbers."""
            auth = self.headers.get("Authorization", "").strip()
            return bool(auth.lower().startswith("bearer ") and verify_session_claims(auth[7:]))

        def _send(self, code: int, body, phones: bool = False) -> None:
            if not phones and not self._signed_in():
                body = hide_phones(body)
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self._cors()
            self.end_headers()
            self.wfile.write(data)

        def _body(self, limit: int = MAX_BODY) -> str:
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise ValueError("request body is too large")
            return self.rfile.read(n).decode("utf-8-sig") if n else ""

        def _settings_user(self) -> tuple[str, bool] | None:
            """(who, may change settings) for the Settings page, or None after answering 401. It wants the session of someone
            signed in, never the API token alone: the Cloudflare Worker adds that to every request, also a stranger's."""
            auth = self.headers.get("Authorization", "").strip()
            claims = verify_session_claims(auth[7:]) if auth.lower().startswith("bearer ") else None
            if claims and claims.get("username"):
                return claims["username"], claims.get("role") == "ops_manager"
            if not require_auth:
                return "ops_admin", True
            self._send(401, {"error": "unauthorized"})
            return None

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def _mock_trust_ai(self, path: str, post: bool = False, query: dict | None = None) -> None:
            """The live Mock Trust AI (MOCK_TRUST_AI=on). Its buttons can ring real phones, so it wants the session of
            someone signed in: the Cloudflare Worker adds the API token to every request, also a stranger's. Connect's own
            reads (/api/v1/) carry TRUST_AI_TOKEN instead: they hold phone numbers and no browser may ask for them."""
            sub, auth = path[len(MOCK_PREFIX):], self.headers.get("Authorization", "").strip()
            if sub.startswith("/api/v1/"):
                allowed = mock is not None and bool(mock.token) and mock.authorized(auth)
            else:
                allowed = not require_auth or (auth.lower().startswith("bearer ") and verify_session_token(auth[7:]))
            if not allowed:
                return self._send(401, {"error": "unauthorized"})
            if mock is None:
                return self._send(404, {"error": "it is switched off on the server (MOCK_TRUST_AI)"})
            if post and sub.startswith("/api/activities/"):
                from .activity_review import PREFIX, review_request
                user = self._settings_user()
                if user is None:
                    return
                return review_request(self, sub[len(PREFIX):], user, service.db_path, MAX_BODY, File)
            from trust_ai_demo.server import route_get, route_post
            hdrs = dict(self.headers)
            if not post:
                code, answer = route_get(mock, sub, auth, hdrs, query)
                return self._send_file(answer) if isinstance(answer, File) else \
                    self._send(code, answer, phones=sub.startswith("/api/v1/"))      # Connect's own read: it dials
            try:                                         # a report photo (base64) or FPO bill is bigger than anything else sent here
                is_big = sub.startswith(("/api/pre-onboarding", "/api/import")) or sub.endswith("/bills")
                body = json.loads(self._body(MAX_UPLOAD if is_big else MAX_BODY) or "{}")
            except ValueError:
                return self._send(400, {"error": "bad request"})
            if sub == "/api/demo-mode" and isinstance(mock.demo_mode, CallSwitch):     # it decides whether farmers are rung
                user = self._settings_user()
                if not user:
                    return None
                if not user[1]:
                    return self._send(403, {"error": "Only an administrator can switch between real and simulated calls"})
                if not isinstance(body, dict) or not isinstance(body.get("real"), bool):
                    return self._send(400, {"error": "real must be true or false"})
                return self._send(200, mock.demo_mode.set(body["real"], user[0]))
            if sub.startswith(("/api/agronomists", "/api/fpos")) or sub.endswith(("/reassign", "/set-fpo")):      # who looks after whom: administrators
                user = self._settings_user()
                if not user:
                    return None
                if not user[1]:
                    return self._send(403, {"error": "Only an administrator can add, delete or change agronomists and FPOs"})
            return self._send(*route_post(mock, sub, body if isinstance(body, dict) else {}, auth, hdrs))

        def _consultation(self, path: str, body: dict | None = None, farmer_id: str = "") -> None:
            """The Consultation page: only for the session of someone signed in, like Settings."""
            user = self._settings_user()
            if not user:
                return None
            if consult is None:
                return self._send(503, {"error": "Consultation could not start on the server"})
            parts = [urllib.parse.unquote(p) for p in path[len("/api/consultation/"):].split("/")]
            code, answer = consult.route(parts, body, user[0], user[1], farmer_id)
            return self._send_file(answer) if isinstance(answer, File) else self._send(code, answer)

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            path = u.path.rstrip("/")
            if path.startswith(MOCK_PREFIX + "/"):
                return self._mock_trust_ai(path, query=q)
            if path == "/api/whatsapp/webhook":
                return self._whatsapp(q)
            if self._denied(path):
                return
            try:
                if path == "/api/health":
                    # which build is running: Render sets RENDER_GIT_COMMIT on every deploy (a commit id, nothing secret)
                    return self._send(200, {"status": "ok", "service": "Agrythm Connect API",
                                            "version": (os.environ.get("RENDER_GIT_COMMIT") or "")[:7]})
                if path.startswith("/api/consultation/"):
                    return self._consultation(path, farmer_id=(q.get("farmer_id") or [""])[0])
                if path == "/api/farm-data/farmers":     # ACK-106: farmers from the farmer tables, demo ones marked
                    rows = farm_reader.summaries()
                    return self._send(200, {"farmers": rows, "error": farm_reader.last_error})
                if path == "/api/agent/weather":         # the Sarvam agent, during a call: its own token (user, 10 Dec 2026)
                    code, answer = visits.weather_for_call((q.get("call_ref") or [""])[0],
                                                         self.headers.get("X-Agent-Token", "") or self._extract_token())
                    return self._send(code, answer)
                if path == "/api/visit-calls":           # call 01 (visit acknowledgement) results, newest first
                    return self._send(200, visits.calls())
                if path == "/api/visit-calls/status":
                    return self._send(200, visits.status())
                if path.startswith("/api/visit-calls/") and path.endswith("/advisory-decisions"):
                    eid = urllib.parse.unquote(path[len("/api/visit-calls/"):-len("/advisory-decisions")])
                    if not visits._row(eid):
                        return self._send(404, {"error": "Visit call not found"})
                    return self._send(200, visits.advisory_decisions(eid))
                if path == "/api/calls":
                    calls, gone = deleted_calls.split(all_call_rows())
                    if "with_deleted" in q:                  # the cost page: the money was spent, whatever is deleted
                        calls = calls + gone
                    calls.sort(key=lambda c: ((c.get("call_date") or (c.get("created_at") or "")[:10]), c.get("created_at") or ""), reverse=True)
                    limit = int(q["limit"][0]) if "limit" in q else None
                    return self._send(200, calls[:limit] if limit else calls)
                if path == "/api/calls/deleted":             # Trust AI's farmer page leaves these out too
                    return self._send(200, {"call_ids": deleted_calls.deleted_ids()})
                if path == "/api/cases":
                    states = [s for item in q.get("state", []) for s in item.split(",") if s.strip()]
                    owner = q["owner"][0] if "owner" in q else None
                    unassigned = str(q.get("unassigned", [""])[0]).lower() in ("1", "true", "yes")
                    queue = q["queue"][0] if "queue" in q else None
                    fid = q["farmer_id"][0] if "farmer_id" in q else None
                    return self._send(200, deleted_calls.cases(service.state_store.list_cases(
                        states=states or None, owner=owner, unassigned_only=unassigned, farmer_id=fid, queue=queue,
                    ), all_call_rows))
                if path == "/api/cases/owners":
                    return self._send(200, service.state_store.eligible_owners())
                if path.startswith("/api/cases/") and path.endswith("/history"):
                    cid = urllib.parse.unquote(path[len("/api/cases/"):-len("/history")])
                    c = service.state_store.get_case(cid)
                    if not c:
                        return self._send(404, {"error": "Case not found"})
                    return self._send(200, c.get("history", []))
                if path.startswith("/api/cases/"):
                    cid = urllib.parse.unquote(path[len("/api/cases/"):])
                    c = service.state_store.get_case(cid)
                    return self._send(200, c) if c else self._send(404, {"error": "Case not found"})
                if path.startswith("/api/calls/") and path.endswith(("/translation", "/transcript")):
                    cid, _, what = path[len("/api/calls/"):].rpartition("/")
                    cid = urllib.parse.unquote(cid)
                    call, dialler = service.call(cid), service.dialler
                    if call is None:
                        call, dialler = visit_row(cid), visits.dialler
                    if call is None or is_deleted(call):
                        return self._send(404, {"error": "Call not found"})
                    if require_auth and not self._signed_in():     # it may be asked from Sarvam: never for a stranger
                        return self._send(401, {"error": "unauthorized"})
                    got = service.call_transcript(call, dialler)
                    return self._send(200, got if what == "transcript" else service.transcript_english(cid, {**call, "transcript": got["turns"]}))
                if path.startswith("/api/calls/") and path.endswith("/recording"):
                    cid = urllib.parse.unquote(path[len("/api/calls/"):-len("/recording")])
                    call = service.call(cid)
                    dialler = service.dialler
                    if call is None:
                        call = visit_row(cid)
                        dialler = visits.dialler
                    if call is None or is_deleted(call):
                        return self._send(404, {"error": "Call not found", "available": False})
                    attempt_id = str(call.get("attempt_id") or "").strip()
                    if not attempt_id:
                        return self._send(200, {"available": False, "reason": "No recording is available because this call did not connect."})
                    fetch_rec = getattr(dialler, "recording", None)
                    if not callable(fetch_rec):
                        return self._send(200, {"available": False, "reason": "Call recording is not supported by the active telephony mode."})
                    try:
                        audio_bytes = fetch_rec(attempt_id)
                    except Exception:
                        return self._send(502, {"available": False, "reason": "Could not fetch recording from telephony provider."})
                    if audio_bytes:
                        return self._send_audio(audio_bytes, f"{cid}.wav")
                    is_sim = (not getattr(dialler, "live", False)) or attempt_id.startswith("SIM-") or "simulated" in str(call.get("note") or "").lower()
                    reason = "Simulated call — no live audio recording." if is_sim else "No recording available for this call."
                    return self._send(200, {"available": False, "reason": reason})
                if path.startswith("/api/calls/"):
                    cid = urllib.parse.unquote(path[len("/api/calls/"):])
                    call = service.call(cid) or visit_row(cid)
                    return self._send(200, call) if call and not is_deleted(call) else self._send(404, {"error": "Call not found"})
                if path.startswith("/api/farmers/") and path.endswith("/call-options"):
                    return self._send(200, trust_ai_options(urllib.parse.unquote(path[len("/api/farmers/"):-len("/call-options")])))
                if path == "/api/farmers":
                    own = service.farmers()
                    return self._send(200, own + trust_ai_directory_rows(farm_reader.summaries(), {f["farmer_id"] for f in own}))
                if path == "/api/callbacks":
                    return self._send(200, service.callbacks())
                if path == "/api/alerts":
                    return self._send(200, service.alerts())
                if path == "/api/messages":
                    return self._send(200, service.messages())
                if path == "/api/incoming":
                    return self._send(200, service.incoming())
                if path == "/api/inbound":
                    return self._send(200, service.inbound())
                if path == "/api/orchestrator/status":
                    return self._send(200, service.status())
                if path == "/api/settings":
                    user = self._settings_user()
                    return self._send(200, service.app_settings.page(user[1])) if user else None
                if path == "/api/system/checks":
                    return self._send(200, system.checks(refresh="refresh" in q))
                if path == "/api/usage":
                    return self._send(200, system.usage(refresh="refresh" in q))
                if path == "/api/weather":
                    w = service.weather_for(float(q["lat"][0]), float(q["lon"][0]))
                    return self._send(200, w) if w else self._send(404, {"error": "No weather for these coordinates"})
            except (KeyError, ValueError):
                return self._send(400, {"error": "bad request"})
            except Exception:
                return self._send(500, {"error": "server error"})
            self._send(404, {"error": "not found"})

        def do_PUT(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/")
            if self._denied(path):
                return
            try:
                body = self._body()
                if path.startswith("/api/farmers/") and path != "/api/farmers/import":
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    return self._send(200, service.update_farmer(urllib.parse.unquote(path[len("/api/farmers/"):]), fields))
            except UnauthorizedTransitionError as exc:
                return self._send(403, {"error": str(exc)})
            except ConcurrencyConflictError as exc:
                return self._send(409, {"error": str(exc)})
            except InvalidTransitionError as exc:
                return self._send(400, {"error": str(exc)})
            except KeyError:
                return self._send(404, {"error": "Farmer or case not found"})
            except json.JSONDecodeError:
                return self._send(400, {"error": "invalid JSON"})
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception:
                return self._send(500, {"error": "server error"})
            self._send(404, {"error": "not found"})

        do_PATCH = do_PUT

        def do_DELETE(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/")
            if self._denied(path):
                return
            try:
                if path.startswith("/api/farmers/") and path != "/api/farmers/import":
                    return self._send(200, service.delete_farmer(urllib.parse.unquote(path[len("/api/farmers/"):])))
            except UnauthorizedTransitionError as exc:
                return self._send(403, {"error": str(exc)})
            except ConcurrencyConflictError as exc:
                return self._send(409, {"error": str(exc)})
            except InvalidTransitionError as exc:
                return self._send(400, {"error": str(exc)})
            except KeyError:
                return self._send(404, {"error": "Farmer or case not found"})
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception:
                return self._send(500, {"error": "server error"})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/")
            if path.startswith(MOCK_PREFIX + "/"):
                return self._mock_trust_ai(path, post=True)
            if path == "/api/whatsapp/webhook":
                return self._whatsapp()
            if self._denied(path):
                return
            if path == "/api/trust-ai/activities/inspect":
                from .activity_upload import inspect_upload
                claims = verify_session_claims(self._extract_token()) or {}
                role = claims.get("role") if claims.get("username") else None
                return self._send(*inspect_upload(self, role, MAX_BODY))
            if path == "/api/trust-ai/events":           # signed by Trust AI: the signature is checked on the exact bytes sent
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                    if n > MAX_BODY:
                        return self._send(413, {"error": "request body is too large"})
                    code, answer = visits.handle_event(self.rfile.read(n) if n else b"", self.headers.get("X-TrustAI-Signature", ""))
                    return self._send(code, answer)
                except Exception:
                    return self._send(500, {"error": "server error"})
            try:
                body = self._body()
                if path == "/api/agent/dose-conversion":
                    from .dose_conversion import calculate_for_call
                    fields = json.loads(body or "{}")
                    return self._send(*calculate_for_call(visits, fields, self.headers.get("X-Agent-Token", "") or self._extract_token()))
                if path == "/api/agent/consultation":        # the Sarvam agent, during a call: the farmer's signed reference
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    if consult is None:
                        return self._send(503, {"error": "the consultation tool is not set up"})
                    return self._send(*consult.agent_tool(fields))
                if path.startswith("/api/consultation/"):
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    return self._consultation(path, fields)
                if path == "/api/trust-ai/advisory/guardrail":
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    eid = str(fields.get("event_id") or "").strip()
                    if not eid:
                        raise ValueError("missing event_id")
                    turn_no = fields.get("turn_no")
                    if isinstance(turn_no, bool) or not isinstance(turn_no, int) or turn_no < 1:
                        raise ValueError("turn_no must be a positive integer")
                    ans = visits.evaluate_advisory_turn(
                        eid,
                        str(fields.get("proposed_reply") or ""),
                        turn_no=turn_no,
                        farmer_utterance=str(fields.get("farmer_utterance") or ""),
                        prescription=fields.get("prescription") if isinstance(fields.get("prescription"), dict) else None,
                        field_id=str(fields.get("field_id") or ""),
                        idempotency_key=str(fields.get("idempotency_key") or ""),
                        call_id=str(fields.get("call_id") or ""),
                        language=str(fields.get("language") or ""),
                        registered_caller=fields["registered_caller"] if isinstance(fields.get("registered_caller"), bool) else True,
                        alternate_phone_verified=fields.get("alternate_phone_verified") if isinstance(fields.get("alternate_phone_verified"), bool) else None,
                        third_party_caller=bool(fields.get("third_party_caller")),
                        farmer_absent_at_visit=bool(fields.get("farmer_absent_at_visit")),
                        procurement_confirmed=fields.get("procurement_confirmed") if isinstance(fields.get("procurement_confirmed"), bool) else None,
                        procurement_attempts=int(fields.get("procurement_attempts") or 0),
                        procurement_gate_required=bool(fields.get("procurement_gate_required")),
                        callback_window=str(fields.get("callback_window") or ""),
                        owner_name=str(fields.get("owner_name") or ""),
                    )
                    return self._send(200, ans)
                if path == "/api/auth/login":
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        return self._send(400, {"error": "expected a JSON object"})
                    u = str(fields.get("username", "")).strip()
                    p = str(fields.get("password", "")).strip()
                    admin_u = effective_admin_user.strip()
                    admin_p = effective_admin_pass.strip()
                    op = op_map.get(u)
                    if op and str(op.get("password", "")) and hmac.compare_digest(p.encode("utf-8"), str(op["password"]).encode("utf-8")):
                        role = str(op.get("role") or "operator")
                        session_token = create_session_token(u, role=role)
                        return self._send(200, {"token": session_token, "username": u, "role": role})
                    if (admin_u and admin_p and
                            hmac.compare_digest(u.encode("utf-8"), admin_u.encode("utf-8")) and
                            hmac.compare_digest(p.encode("utf-8"), admin_p.encode("utf-8"))):
                        session_token = create_session_token(admin_u, role="ops_manager")
                        return self._send(200, {"token": session_token, "username": admin_u, "role": "ops_manager"})
                    return self._send(401, {"error": "Invalid username or password"})
                if path.startswith("/api/farmers/") and path.endswith("/trust-ai-call"):
                    fid = urllib.parse.unquote(path[len("/api/farmers/"):-len("/trust-ai-call")])
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    return self._send(202, trust_ai_call(fid, str(fields.get("call_type") or ""), fields.get("again") is True))
                if path == "/api/calls/delete":              # call logs (user, 18 Dec 2026): administrators only, for good
                    user = self._settings_user()
                    if not user:
                        return None
                    if not user[1]:
                        return self._send(403, {"error": "Only an administrator can delete call logs"})
                    fields = json.loads(body or "{}")
                    ids = fields.get("call_ids") if isinstance(fields, dict) else None
                    if not isinstance(ids, list) or not ids or len(ids) > 500:
                        raise ValueError("call_ids must be a list of 1 to 500 calls")
                    return self._send(200, deleted_calls.delete(ids, deleted_calls.split(all_call_rows())[0], user[0]))
                if path.startswith("/api/farmers/") and path.endswith("/cancel-waiting"):    # the farmer is deleted in Trust AI
                    user = self._settings_user()
                    if not user:
                        return None
                    if not user[1]:
                        return self._send(403, {"error": "Only an administrator can cancel these calls"})
                    fid = urllib.parse.unquote(path[len("/api/farmers/"):-len("/cancel-waiting")])
                    if consult is not None:
                        consult.farmer_removed(fid)          # their plan ends, or stays with their other record
                    return self._send(200, {"cancelled": visits.cancel_for_farmer(fid, user[0], "the farmer was deleted in Trust AI")})
                if path == "/api/queue/cancel-all" or (path.startswith("/api/calls/") and path.endswith("/cancel")):
                    by, _ = actor_from_request(self.headers)     # cancel waiting calls (user, 7 Dec 2026)
                    fields = json.loads(body or "{}")
                    reason = str((fields.get("reason") if isinstance(fields, dict) else "") or "")[:200]
                    if path == "/api/queue/cancel-all":
                        n = visits.cancel_all(by, reason) + service.cancel_all_queued(by, reason)
                        return self._send(200, {"cancelled": n})
                    cid = urllib.parse.unquote(path[len("/api/calls/"):-len("/cancel")])
                    if visits._row(cid):
                        rows = visit_call_rows(visits.calls(500), farm_reader.summaries(), visits.max_attempts)
                        whole = next((r["event_ids"] for r in rows if cid in r["event_ids"]), [cid])
                        done, why = 0, None
                        for eid in whole:                # the whole call: what it was to say must not ring by itself
                            try:
                                visits.cancel(eid, by, reason)
                                done += 1
                            except ValueError as exc:
                                why = why or exc
                        if not done:
                            raise why
                        return self._send(200, {"cancelled": ["visit call"], "call_id": cid})
                    if len(cid) > 11 and cid[-11] == "-":      # a weather call: <farmer>-<YYYY-MM-DD>
                        return self._send(200, {"cancelled": service.cancel_queued(cid[:-11], cid[-10:], by, reason),
                                                "call_id": cid})
                    raise ValueError("unknown call")
                if path.startswith("/api/cases/"):
                    actor_id, actor_role = actor_from_request(self.headers)
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    sub = path[len("/api/cases/"):]
                    if sub.endswith("/assign"):
                        cid = urllib.parse.unquote(sub[:-len("/assign")])
                        return self._send(200, service.state_store.assign_case(
                            cid,
                            str(fields.get("owner") or ""),
                            actor_id=actor_id,
                            actor_role=actor_role,
                            reason=str(fields.get("reason") or ""),
                            new_role=str(fields.get("role") or ""),
                        ))
                    if sub.endswith("/resolve"):
                        cid = urllib.parse.unquote(sub[:-len("/resolve")])
                        res = service.state_store.resolve_case(
                            cid,
                            actor_id=actor_id,
                            actor_role=actor_role,
                            resolution_note=str(fields.get("resolution_note") or fields.get("note") or ""),
                            expected_version=fields.get("expected_version"),
                        )
                        return self._send(200, service.state_store.get_case(res.case_id))
                    if sub.endswith("/close"):
                        cid = urllib.parse.unquote(sub[:-len("/close")])
                        c = service.state_store.get_case(cid)
                        if not c:
                            return self._send(404, {"error": "Case not found"})
                        if c["call_state"] == "S09":
                            res = service.state_store.close_unresolved(
                                cid, actor_id=actor_id, actor_role=actor_role,
                                reason=str(fields.get("verification_note") or fields.get("reason") or ""),
                            )
                        else:
                            res = service.state_store.close_case(
                                cid,
                                actor_id=actor_id,
                                actor_role=actor_role,
                                verified=bool(fields.get("verified")),
                                verification_note=str(fields.get("verification_note") or fields.get("note") or ""),
                                expected_version=fields.get("expected_version"),
                            )
                        return self._send(200, service.state_store.get_case(res.case_id))
                    if sub.endswith("/reopen"):
                        cid = urllib.parse.unquote(sub[:-len("/reopen")])
                        res = service.state_store.reopen_case(
                            cid,
                            actor_id=actor_id,
                            actor_role=actor_role,
                            reopen_reason=str(fields.get("reason") or ""),
                            expected_version=fields.get("expected_version"),
                        )
                        return self._send(200, service.state_store.get_case(res.case_id))
                    if sub.endswith("/approve-stop"):
                        cid = urllib.parse.unquote(sub[:-len("/approve-stop")])
                        c = service.state_store.get_case(cid)
                        if not c:
                            return self._send(404, {"error": "Case not found"})
                        ans = service.state_store.approve_stop_request(
                            c["farmer_id"],
                            actor_id=actor_id,
                            actor_role=actor_role,
                            approval_note=str(fields.get("note") or ""),
                            case_id=cid,
                        )
                        return self._send(200, ans)
                    if sub.endswith("/cancel-callback"):
                        cid = urllib.parse.unquote(sub[:-len("/cancel-callback")])
                        res = service.state_store.cancel_callback(
                            cid,
                            actor_id=actor_id,
                            actor_role=actor_role,
                            reason=str(fields.get("reason") or ""),
                        )
                        return self._send(200, service.state_store.get_case(res.case_id))
                    if sub.endswith("/transition"):
                        cid = urllib.parse.unquote(sub[:-len("/transition")])
                        res = service.state_store.transition(
                            cid,
                            str(fields.get("target_state") or ""),
                            reason=str(fields.get("reason") or ""),
                            actor_id=actor_id,
                            actor_role=actor_role,
                            event_source="api",
                            expected_version=fields.get("expected_version"),
                            verified=bool(fields.get("verified")),
                        )
                        return self._send(200, service.state_store.get_case(res.case_id))
                    if sub.endswith("/events"):
                        cid = urllib.parse.unquote(sub[:-len("/events")])
                        res = service.state_store.transition(
                            cid,
                            str(fields.get("target_state") or ""),
                            reason=str(fields.get("reason") or "provider_webhook"),
                            actor_id="system",
                            actor_role="telephony",
                            event_source=str(fields.get("event_source") or "provider_webhook"),
                            provider_event_id=str(fields.get("provider_event_id") or ""),
                            event_ts=str(fields.get("event_ts") or ""),
                            attempt_no=fields.get("attempt_no"),
                            is_provider_event=True,
                        )
                        return self._send(200, {"applied": res.applied, "status": res.status, "reason": res.reason, "current_state": res.current_state.value})
                if path.startswith("/api/farmers/") and path.endswith("/resume"):
                    actor_id, actor_role = actor_from_request(self.headers)
                    fid = urllib.parse.unquote(path[len("/api/farmers/"):-len("/resume")])
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    return self._send(200, service.state_store.resume_calls(
                        fid, actor_id=actor_id, actor_role=actor_role, reason=str(fields.get("reason") or ""),
                    ))
                if path.startswith("/api/farmers/") and path.endswith("/call"):
                    fid = urllib.parse.unquote(path[len("/api/farmers/"):-len("/call")])
                    fields = json.loads(body or "{}")
                    mode = fields.get("mode", "retry") if isinstance(fields, dict) else "retry"
                    keep_trust_ai_copy(fid)
                    return self._send(202, service.manual_call(fid, mode))
                if path == "/api/mail/test":            # sends one sample email to the test address and reports what happened
                    return self._send(200, service.send_test_email())
                if path == "/api/messages/dismiss":      # {"key": "F1|2026-11-16|weather"}, {"keys": [...]} or {"all": true}
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    if fields.get("all") is True:
                        return self._send(200, {"removed": service.dismiss_messages(None)})
                    keys = fields.get("keys") if isinstance(fields.get("keys"), list) else [fields.get("key")]
                    return self._send(200, {"removed": service.dismiss_messages([k for k in keys if k])})
                if path == "/api/alerts/dismiss":       # {"id": 5}, {"ids": [5, 6]} or {"all": true}
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    if fields.get("all") is True:
                        return self._send(200, {"removed": service.dismiss_alerts(None)})
                    ids = fields.get("ids") if isinstance(fields.get("ids"), list) else [fields.get("id")]
                    return self._send(200, {"removed": service.dismiss_alerts([i for i in ids if i is not None])})
                if path == "/api/farmers":
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    return self._send(201, service.add_farmer(fields))
                if path == "/api/farmers/batch-delete":
                    fields = json.loads(body or "{}")
                    if not isinstance(fields, dict):
                        raise ValueError("expected a JSON object")
                    ids = fields.get("farmer_ids") or fields.get("ids") or []
                    if not isinstance(ids, list):
                        raise ValueError("farmer_ids must be a list")
                    return self._send(200, service.delete_farmers(ids))
                if path == "/api/farmers/import":
                    try:
                        return self._send(200, service.import_csv(body))
                    except ValueError as exc:         # messages name rows and IDs, never phone numbers
                        return self._send(400, {"error": str(exc)})
                if path in ("/api/calls/send-now", "/api/calls/trigger-demo", "/api/orchestrator/run-now"):
                    day = service._now().date()
                    if not service.start_fire(day):
                        return self._send(409, {"error": "a send is already in progress"})
                    return self._send(202, {"started": True, "date": day.isoformat(), "callMode": service.dialler.mode})
                if path in ("/api/settings", "/api/settings/test-email"):
                    user = self._settings_user()
                    if not user:
                        return None
                    if not user[1]:
                        return self._send(403, {"error": "Only an administrator can change settings"})
                    fields = json.loads(body or "{}")
                    fields = fields if isinstance(fields, dict) else {}
                    if path.endswith("test-email"):
                        return self._send(200, service.app_settings.test_email(fields.get("email")))
                    service.app_settings.save(fields.get("changes"), by=user[0])
                    return self._send(200, service.app_settings.page(True))
                if path == "/api/tick":
                    return self._send(202, {"started": service.start_tick(), "at": service._now().isoformat(timespec="seconds")})
                if path == "/api/usage":
                    fields = json.loads(body or "{}")
                    if isinstance(fields, dict) and "sarvam_balance" in fields:
                        return self._send(200, system.set_balance(fields["sarvam_balance"]))
                    if not isinstance(fields, dict) or "sarvam_rate" not in fields:
                        return self._send(400, {"error": 'Field "sarvam_rate" (rupees a minute) or "sarvam_balance" (Credits Left, rupees) is required'})
                    return self._send(200, system.set_rate(fields["sarvam_rate"]))
                if path == "/api/orchestrator/auto-dispatch":
                    enabled = json.loads(body or "{}").get("enabled")
                    if enabled is None:
                        return self._send(400, {"error": 'Field "enabled" (boolean) is required'})
                    return self._send(200, service.set_auto_dispatch(bool(enabled)))
            except UnauthorizedTransitionError as exc:
                return self._send(403, {"error": str(exc)})
            except ConcurrencyConflictError as exc:
                return self._send(409, {"error": str(exc)})
            except InvalidTransitionError as exc:
                return self._send(400, {"error": str(exc)})
            except KeyError:
                return self._send(404, {"error": "Farmer or case not found"})
            except json.JSONDecodeError:
                return self._send(400, {"error": "invalid JSON"})
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception:
                return self._send(500, {"error": "server error"})
            self._send(404, {"error": "not found"})

    return Handler


def run(port: int | None = None) -> None:
    load_env_file(ENV_FILE)
    # GATE0_DATABASE_URL (a postgres:// address, Supabase) wins; otherwise the SQLite file in GATE0_DB
    db = (os.environ.get("GATE0_DATABASE_URL") or os.environ.get("GATE0_DB")
          or str(Path(__file__).resolve().parent.parent / "weathercall.db"))
    token = os.environ.get("GATE0_API_TOKEN", "")
    admin_user = os.environ.get("GATE0_ADMIN_USER", "")
    admin_password = os.environ.get("GATE0_ADMIN_PASSWORD", "")
    host = os.environ.get("GATE0_API_HOST", "127.0.0.1")
    if host not in ("127.0.0.1", "localhost", "::1") and not token and not (admin_user and admin_password):
        raise SystemExit("GATE0_API_TOKEN or admin credentials (GATE0_ADMIN_USER/GATE0_ADMIN_PASSWORD) must be set when the API listens on a public address (GATE0_API_HOST).")
    port = port or int(os.environ.get("PORT", 8000))
    mock_on = mock_settings(os.environ, port)            # before VisitCalls reads the Trust AI settings
    service = DashboardService(db)
    visits = VisitCalls(service)
    start_consultation(service, visits, db, db, os.environ)
    mock = start_mock(db, os.environ, port, visits.dialler) if mock_on else None
    switch = CallSwitch(service, visits)                 # Real or Simulated, as last chosen; also when the page is off
    if mock:
        mock.demo_mode = switch
        mock.visit_wait = lambda: visits.call_delay      # the page says the real wait, as set in Settings
    pre = PreOnboarding(db)                              # soil test messages on WhatsApp; its page is in the mock Trust AI
    service.tick_jobs.append(pre.start_tick)
    service.app_settings.bind_pre(pre)
    if mock:
        mock.pre = pre
    origins = {o.strip() for o in os.environ.get("GATE0_CORS_ORIGINS", DEFAULT_ORIGINS).split(",") if o.strip()}
    server = ThreadingHTTPServer((host, port), make_handler(service, origins, token=token, admin_user=admin_user, admin_password=admin_password, require_auth=True, visits=visits, mock=mock, pre=pre))
    threading.Thread(target=service.scheduler_loop, daemon=True).start()   # callbacks, and the daily send if switched on
    threading.Thread(target=service.inbound_loop, daemon=True).start()     # calls to the inbound line, looked at every 10 s
    print(f"Agrythm Connect API on http://{host}:{port}  (database: {'Postgres (Supabase)' if is_postgres(db) else 'SQLite file'}; calls: {service.dialler.mode}; "
          f"weather: {getattr(service._weather, 'label', 'Open-Meteo') if service.real_weather else 'mock'}; daily auto-send: "
          f"{'ON' if service.auto_dispatch_enabled() else 'off'})" + (f"\n  note: {service.note}" if service.note else ""))
    # The host (Render) stops the process on every deploy: stop taking new calls, let the ones on the phone finish (their
    # results are then saved as usual), and only then exit. render.yaml gives the host time to wait (maxShutdownDelaySeconds).
    import signal

    def _stop(signum, frame):
        service.draining = True

        def finish():
            service.wait_idle(float(os.environ.get("GATE0_DRAIN_SECONDS", 240)))
            server.shutdown()
        threading.Thread(target=finish, daemon=True).start()
    try:
        signal.signal(signal.SIGTERM, _stop)
    except (ValueError, OSError, AttributeError):
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nAPI stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    run()

