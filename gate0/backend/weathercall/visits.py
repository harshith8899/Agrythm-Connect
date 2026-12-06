"""Advisory-loop calls (Connect 2.0), triggered by Trust AI events. Two are built:
- call 01, field visit acknowledgement (event 'visit_completed'), described below;
- the prescription call (event 'prescription_approved'): the same steps, but the agent reads out the farmer's approved
  prescription, word for word from Trust AI, and checks it was understood. Only an approved prescription is ever spoken.

Trigger: Trust AI sends a signed 'visit_completed' event when the agronomist completes a field visit. Connect then
1. records the event once (the event id makes a repeat harmless),
2. reads the farmer's context from Trust AI and checks it: consent, active, a phone number, and that the event's crop
   cycle is the farmer's current one (Gate 1: the right farmer and crop cycle),
3. calls the farmer through the visit agent (Sarvam, its own agent and prompt): "<agronomist> visited your field today;
   your advisory is being prepared and you will get an update soon". The call does not say the voice is an AI and never
   claims to be human (decided 2 Nov and 1 Dec 2026). No observations, products or advice are spoken.
4. turns the result into one of four outcomes (Completed, Follow-up Required, Human Escalation, Unresolved) with a
   next action, and writes it back to Trust AI.

The weather call (Gate 0) is not touched by any of this.

Settings
  TRUST_AI_BASE_URL, TRUST_AI_TOKEN   where Trust AI is (adapters/trust_ai_http.py)
  TRUST_AI_WEBHOOK_SECRET             shared with Trust AI: every event must be signed with it (HMAC-SHA256 of the body)
  SARVAM_VISIT_APP_ID, SARVAM_VISIT_APP_VERSION   the Sarvam visit agent (adapters/dialers.py, docs/SARVAM_VISIT_AGENT.md)
  GATE0_VISIT_TEST_PHONE              testing: every visit call goes to this number instead of the farmer's

Calls placed by hand: the Farmer Directory's Call button can place either call for a Trust AI farmer
(place_by_hand). It is kept like an event (id AC-..., same checks, same outcome written back to Trust AI). A call of the
same kind already completed for the same visit or prescription is placed again only when asked (again=True).

Not built yet: retries for an unanswered visit call, the requested-time callback for visit calls, recovery of a visit call
lost to a server restart, and calls 02 to 04.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import uuid
from .script import format_now
from datetime import datetime

from .adapters.dialers import ScenarioVisitDialler, make_visit_dialler
from .adapters.sarvam_campaign import scrub
from .adapters.trust_ai_http import make_trust_ai, prescription_text  # noqa: F401 (prescription_text re-exported)
from .advisory_guardrail import evaluate_advisory_reply
from .call_states import CallStateStore, migrate_call_states
from .contracts import AttemptStatus, CallOutcome, CallState, Language
from .db import migrate_call_outcomes, validate_outcome
from .messages import KIND_ADVISORY, KIND_VISIT, trust_ai_whatsapp_values

CALL_TYPE = "visit_acknowledgement"
PRESCRIPTION = "prescription"
EVENT_CALLS = {"visit_completed": CALL_TYPE, "prescription_approved": PRESCRIPTION}   # Trust AI event -> call_type
EVENT_ALIASES = {"advisory_approved": "prescription_approved"}                     # the same event under the ticket's name
# FPO events (ACK-74): checked, stored with their source and time, never stored twice; no call yet (calls 02 to 04 are
# not built), so they go in their own table, fpo_events, and never into visit_calls or Call Logs
STORED_ONLY = {"bill_ready": "fpo", "handover_confirmed": "fpo"}
STORED = "stored"
COMPLETED, FOLLOW_UP, ESCALATION, UNRESOLVED = (
    CallOutcome.COMPLETED.value,
    CallOutcome.FOLLOW_UP_REQUIRED.value,
    CallOutcome.HUMAN_ESCALATION.value,
    CallOutcome.UNRESOLVED.value,
)
_LANG_NAMES = {Language.HI: "Hindi", Language.EN: "English", Language.KN: "Kannada", Language.TE: "Telugu"}

_SCHEMA = """
-- one row per Trust AI event; the event id stops the same event from causing a second call
CREATE TABLE IF NOT EXISTS visit_calls(
  event_id TEXT PRIMARY KEY, received_at TEXT, event_type TEXT, farmer_id TEXT, cycle_id TEXT, visit_id TEXT,
  agronomist TEXT, farmer_name TEXT, status TEXT,
  outcome TEXT CHECK (outcome IS NULL OR outcome IN ('Completed', 'Follow-up Required', 'Human Escalation', 'Unresolved')),
  call_state TEXT CHECK (call_state IS NULL OR call_state IN ('S01', 'S02', 'S03', 'S04', 'S05', 'S06', 'S07', 'S08', 'S09', 'S10', 'S11', 'S12', 'S13', 'S14')),
  acknowledged TEXT, farmer_issue TEXT,
  callback_time TEXT, summary TEXT, next_action TEXT, call_id TEXT, duration_s INT, transcript TEXT, note TEXT,
  written_back TEXT, updated_at TEXT, source TEXT);
-- FPO events (ACK-74): stored once, no call yet; kept apart so nothing that reads visit_calls sees them
CREATE TABLE IF NOT EXISTS fpo_events(
  event_id TEXT PRIMARY KEY, received_at TEXT, event_type TEXT, farmer_id TEXT, source TEXT);
-- ACK-81 pre-speech turn-level advisory decisions; kept strictly separate from visit_calls.outcome (ACK-75)
CREATE TABLE IF NOT EXISTS advisory_decisions(
  decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL,
  call_id TEXT,
  turn_no INT NOT NULL,
  idempotency_key TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('Approved', 'Clarify', 'Escalate')),
  allowed INT NOT NULL,
  blocked INT NOT NULL,
  farmer_utterance TEXT,
  proposed_reply TEXT,
  acknowledgement TEXT,
  reason TEXT,
  next_step TEXT,
  safe_reply TEXT,
  violations TEXT,
  created_at TEXT NOT NULL,
  UNIQUE(event_id, turn_no),
  UNIQUE(event_id, idempotency_key));
"""


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, header: str) -> bool:
    return bool(secret) and bool(header) and hmac.compare_digest(sign(secret, body), header.strip())


def classify(status: AttemptStatus, out: dict, call_type: str = CALL_TYPE) -> tuple[str, str]:
    """(outcome, next action) for a placed visit call. A farmer's report always reaches a person, whatever else was said."""
    if status is not AttemptStatus.ANSWERED:
        return UNRESOLVED, "Farmer not reached: call again or contact them (visit-call retries are not built yet)"
    issue = str(out.get("farmer_issue") or "").strip()
    if issue:
        return ESCALATION, "Agronomist to review what the farmer reported"
    callback = str(out.get("callback_time") or "").strip()
    if callback:
        return FOLLOW_UP, f"Farmer asked to be called at {callback}"
    if str(out.get("acknowledged") or "").lower() == "yes":
        if call_type == PRESCRIPTION:
            return COMPLETED, "Prescription understood: next, inputs to the farmer and the spray plan"
        return COMPLETED, "Advisory pending: approve the prescription"
    return FOLLOW_UP, "Farmer did not confirm: call again"


class VisitCalls:
    def __init__(self, service, env: dict | None = None, dialler=None, trust_ai=None, background: bool = True):
        e = env if env is not None else os.environ
        self.db, self.lock, self._now = service.db, service.lock, service._now
        self._service = service                            # for the WhatsApp after the call (ACK-71)
        self._clean_phone = service._clean_phone
        self.secret = (e.get("TRUST_AI_WEBHOOK_SECRET") or "").strip()
        try:
            self.test_phone = self._clean_phone(e.get("GATE0_VISIT_TEST_PHONE", "")) if e.get("GATE0_VISIT_TEST_PHONE") else ""
        except ValueError:
            self.test_phone = ""
        self.dialler, self.note = (dialler, "") if dialler is not None else make_visit_dialler(e)
        self.trust_ai = trust_ai if trust_ai is not None else make_trust_ai(e)
        self.background = background
        with self.lock:
            self.db.executescript(_SCHEMA)
            if "source" not in {r[1] for r in self.db.execute("PRAGMA table_info(visit_calls)").fetchall()}:
                self.db.execute("ALTER TABLE visit_calls ADD COLUMN source TEXT")      # where the event came from
                self.db.commit()
            migrate_call_outcomes(self.db)
            self.state_store = getattr(service, "state_store", None) or CallStateStore(self.db, self.lock, now_fn=self._now)
            migrate_call_states(self.db, now=self._now())

    # -- the webhook --------------------------------------------------------------------------------------------------
    def handle_event(self, body: bytes, signature: str) -> tuple[int, dict]:
        """Returns (HTTP code, answer). 202: accepted and the call is on its way; 200: a repeat of an event already taken."""
        if not self.secret:
            return 503, {"error": "TRUST_AI_WEBHOOK_SECRET is not set"}
        if not verify_signature(self.secret, body, signature):
            return 401, {"error": "bad signature"}
        try:
            ev = json.loads(body or b"{}")
        except ValueError:
            return 400, {"error": "body is not JSON"}
        if not isinstance(ev, dict):
            return 400, {"error": "body must be an object"}
        etype = EVENT_ALIASES.get(ev.get("type"), ev.get("type"))
        if etype not in EVENT_CALLS and etype not in STORED_ONLY:
            return 422, {"error": f"event type {str(etype)[:40]!r} is not handled"}
        fields = {k: str(ev.get(k) or "").strip()[:80] for k in ("event_id", "farmer_id", "cycle_id", "visit_id", "prescription_id",
                                                                  "agronomist_name")}
        if etype == "prescription_approved":
            fields["visit_id"] = fields["prescription_id"]   # the column keeps the event's reference: visit or prescription id
        needed = ("event_id", "farmer_id") if etype in STORED_ONLY else \
            ("event_id", "farmer_id", "cycle_id") + (("prescription_id",) if etype == "prescription_approved" else ())
        missing = [k for k in needed if not fields[k]]
        if missing:
            return 400, {"error": f"missing {', '.join(missing)}"}
        now = self._now().isoformat(timespec="seconds")
        if etype in STORED_ONLY:
            with self.lock:
                new = self.db.execute(
                    "INSERT OR IGNORE INTO fpo_events(event_id, received_at, event_type, farmer_id, source) VALUES(?,?,?,?,?)",
                    (fields["event_id"], now, etype, fields["farmer_id"], STORED_ONLY[etype])).rowcount
                self.db.commit()
            if new != 1:
                return 200, {"status": "duplicate", "event_id": fields["event_id"]}
            return 202, {"status": STORED, "event_id": fields["event_id"]}
        with self.lock:
            new = self.db.execute(
                "INSERT OR IGNORE INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, agronomist, "
                "status, call_state, updated_at, source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (fields["event_id"], now, etype, fields["farmer_id"], fields["cycle_id"], fields["visit_id"],
                 fields["agronomist_name"], "received", CallState.SCHEDULED.value, now, "trust_ai")).rowcount
            self.db.commit()
        if new != 1:
            self.state_store.record_ignored_event(
                fields["event_id"],
                reason="duplicate webhook event",
                actor_id="system",
                actor_role="telephony",
                event_source="trust_ai_webhook",
                provider_event_id=fields["event_id"],
            )
            return 200, {"status": "duplicate", "event_id": fields["event_id"]}
        self.state_store.ensure_case(
            fields["event_id"],
            source_table="visit_calls",
            farmer_id=fields["farmer_id"],
            call_date=now[:10],
            record_kind=etype,
            initial_state=CallState.SCHEDULED,
            reason=f"trust_ai_event:{etype}",
            actor_id="system",
            actor_role="system",
            event_source="trust_ai_webhook",
            provider_event_id=fields["event_id"],
        )
        if self.background:
            threading.Thread(target=self.process, args=(fields["event_id"],), daemon=True).start()
        else:
            self.process(fields["event_id"])
        return 202, {"status": "accepted", "event_id": fields["event_id"]}

    # -- placed by hand from the Farmer Directory ----------------------------------------------------------------------
    def last_completed(self, farmer_id: str, call_type: str, ref_id: str) -> str:
        """When a call of this kind was last completed for this visit (or prescription) of the farmer; "" if never."""
        etype = {v: k for k, v in EVENT_CALLS.items()}[call_type]
        with self.lock:
            r = self.db.execute("SELECT MAX(updated_at) FROM visit_calls WHERE farmer_id=? AND event_type=? AND visit_id=? "
                                "AND status='completed'", (farmer_id, etype, ref_id)).fetchone()
        return (r[0] or "") if r else ""

    def place_by_hand(self, farmer_id: str, call_type: str, cycle_id: str, ref_id: str, agronomist: str = "",
                      again: bool = False) -> dict:
        """One visit acknowledgement (ref_id: the visit) or prescription call (ref_id: the prescription), placed from the
        dashboard. Refused (ValueError) when the same call is already done for that visit or prescription, unless again."""
        if call_type not in EVENT_CALLS.values():
            raise ValueError("call type must be visit_acknowledgement or prescription")
        if not (farmer_id and cycle_id and ref_id):
            raise ValueError("no visit to acknowledge" if call_type == CALL_TYPE else "no prescription to read out")
        if not again and self.last_completed(farmer_id, call_type, ref_id):
            raise ValueError("this call is already done; confirm to call again")
        with self.lock:
            busy = self.db.execute("SELECT 1 FROM visit_calls WHERE farmer_id=? AND status IN ('received','calling')",
                                   (farmer_id,)).fetchone()
        if busy:
            raise ValueError("a call to this farmer is already in progress")
        etype = {v: k for k, v in EVENT_CALLS.items()}[call_type]
        event_id = "AC-" + uuid.uuid4().hex[:12].upper()            # AC: placed from Agrythm Connect, not sent by Trust AI
        now = self._now().isoformat(timespec="seconds")
        with self.lock:
            self.db.execute("INSERT INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, agronomist, "
                            "status, note, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (event_id, now, etype, farmer_id, cycle_id, ref_id, agronomist[:80], "received", "placed by hand", now))
            self.db.commit()
        if self.background:
            threading.Thread(target=self.process, args=(event_id,), daemon=True).start()
        else:
            self.process(event_id)
        return {"started": True, "event_id": event_id, "call_type": call_type}

    # -- the call -----------------------------------------------------------------------------------------------------
    def _update(self, event_id: str, **cols) -> None:
        cols["updated_at"] = self._now().isoformat(timespec="seconds")
        names = ", ".join(f"{k}=?" for k in cols)
        with self.lock:
            self.db.execute(f"UPDATE visit_calls SET {names} WHERE event_id=?", (*cols.values(), event_id))
            self.db.commit()

    def _row(self, event_id: str) -> dict:
        with self.lock:
            cur = self.db.execute("SELECT event_id, farmer_id, cycle_id, visit_id, agronomist, event_type FROM visit_calls "
                                  "WHERE event_id=?", (event_id,))
            r = cur.fetchone()
        return dict(zip(("event_id", "farmer_id", "cycle_id", "visit_id", "agronomist", "event_type"), r)) if r else {}

    def process(self, event_id: str) -> str:
        """Context, checks, call, outcome, write-back. Never raises; returns the final status."""
        ev = self._row(event_id)
        if not ev:
            return "unknown"
        try:
            self.state_store.ensure_case(
                event_id, source_table="visit_calls", farmer_id=ev["farmer_id"],
                call_date="", record_kind=ev["event_type"] or CALL_TYPE,
                initial_state=CallState.SCHEDULED, reason="visit_process_start",
            )
            if self.trust_ai is None:
                self.state_store.transition(event_id, CallState.CLOSED, reason="precheck_skipped: trust_ai_not_set", actor_id="system", actor_role="system")
                return self._finish(ev, "skipped", UNRESOLVED, "Trust AI is not set up (TRUST_AI_BASE_URL)", write_back=False)
            try:
                ctx = self.trust_ai.context(ev["farmer_id"])
            except Exception as exc:
                self.state_store.transition(event_id, CallState.PROCESSING_FAILED, reason="context_fetch_failed", actor_id="system", actor_role="system")
                self.state_store.route_to_awaiting_human(event_id, escalation_kind="ops", reason=f"Trust AI context failed: {type(exc).__name__}")
                return self._finish(ev, "failed", UNRESOLVED, f"Could not read the farmer's context ({getattr(exc, 'safe_text', type(exc).__name__)})",
                                    write_back=False)
            self._update(event_id, farmer_name=ctx["name"][:80])
            if self.state_store.is_suspended(ev["farmer_id"]):
                self.state_store.transition(event_id, CallState.CLOSED, reason="stop_suppressed: farmer suspended", actor_id="system", actor_role="system")
                return self._finish(ev, "skipped", UNRESOLVED, "Calls suspended pending stop-call decision")
            reason = self._why_not(ev, ctx)
            if reason:
                self.state_store.transition(event_id, CallState.CLOSED, reason=f"precheck_skipped: {reason}", actor_id="system", actor_role="system")
                return self._finish(ev, "skipped", UNRESOLVED, reason)
            try:
                language = Language(ctx["language"])
            except ValueError:
                language = Language.EN
            call_type = EVENT_CALLS.get(ev["event_type"], CALL_TYPE)
            demo = bool(ctx.get("is_demo"))                 # a demo (test) farmer is never really called: simulated result
            dialler = ScenarioVisitDialler(ctx.get("call_scenario") or "completed") if demo else self.dialler
            phone = "" if demo else (self.test_phone or ctx["phone"])
            variables = {"farmer_name": ctx["name"], "agronomist_name": ev["agronomist"] or ctx["agronomist"] or "the agronomist",
                         "crop_name": ctx["crop"] or "crop", "village_name": ctx["village"] or ctx["district"],
                         "call_type": call_type, "now_text": format_now(self._now()),
                         "prescription_text": ctx.get("prescription_text", "") if call_type == PRESCRIPTION else ""}
            self._update(event_id, status="calling",
                         note="simulated (demo farmer)" if demo else "test number" if self.test_phone else "")
            self.state_store.transition(event_id, CallState.CALLING, reason="dialling_begins (visit)", actor_id="system", actor_role="scheduler", event_source="visit_calls", attempt_no=1)
            try:
                res = dialler.place(phone, _LANG_NAMES[language], variables)
            except Exception as exc:
                self.state_store.transition(event_id, CallState.PROCESSING_FAILED, reason=f"provider_call_failed: {type(exc).__name__}", actor_id="system", actor_role="telephony")
                self.state_store.route_to_awaiting_human(event_id, escalation_kind="ops", reason=f"Visit call failed: {type(exc).__name__}")
                return self._finish(ev, "failed", UNRESOLVED, f"The call could not be placed ({type(exc).__name__})")
            out = {}
            if res.status is AttemptStatus.ANSWERED:
                self.state_store.transition(
                    event_id, CallState.CONNECTED, reason="farmer_answered_visit",
                    actor_id="system", actor_role="telephony", event_source="telephony",
                    provider_event_id=res.provider_call_id or f"visit-{event_id}", attempt_no=1, is_provider_event=True,
                )
            if res.status is AttemptStatus.ANSWERED and res.provider_call_id:
                try:
                    out = dialler.outputs(res.provider_call_id) or {}
                except Exception:
                    out = {}
            if not demo and res.status is not AttemptStatus.FAILED:
                # the written copy: a real farmer only, answered or not; none after a provider failure (as for weather)
                self._whatsapp_after(ev, ctx, call_type)
            outcome, next_action = classify(res.status, out, call_type)
            status = "completed" if res.status is AttemptStatus.ANSWERED else res.status.value
            transcript = out.get("transcript") or []
            self._update(event_id, call_id=res.provider_call_id or "", duration_s=int(res.duration_s or 0),
                         acknowledged=str(out.get("acknowledged") or ""), farmer_issue=scrub(str(out.get("farmer_issue") or ""))[:500],
                         callback_time=str(out.get("callback_time") or "")[:20], summary=scrub(str(out.get("call_summary") or ""))[:1000],
                         transcript=json.dumps(transcript, ensure_ascii=False) if transcript else "")
            if res.status is AttemptStatus.ANSWERED:
                if outcome == ESCALATION:
                    self.state_store.transition(
                        event_id, CallState.HUMAN_ESCALATION, reason="farmer_issue_reported",
                        actor_id="system", actor_role="agent", event_source="visit_calls",
                    )
                    self.state_store.route_to_awaiting_human(
                        event_id, escalation_kind="agronomy",
                        agronomist_hint=ev.get("agronomist") or ctx.get("agronomist") or "",
                        reason=scrub(str(out.get("farmer_issue") or "Farmer reported crop issue"))[:300],
                    )
                elif str(out.get("callback_time") or "").strip():
                    cb_time = str(out.get("callback_time") or "").strip()[:20]
                    self.state_store.create_callback_case(
                        parent_case_id=event_id,
                        farmer_id=ev["farmer_id"],
                        source_date=(self._now().date().isoformat()),
                        due_at=cb_time,
                        reason=f"farmer_requested_callback: {cb_time}",
                    )
                    self.state_store.transition(
                        event_id, CallState.COMPLETED, reason="visit_completed_callback_requested",
                        actor_id="system", actor_role="agent", event_source="visit_calls",
                    )
                elif str(out.get("acknowledged") or "").lower() == "yes":
                    self.state_store.transition(
                        event_id, CallState.COMPLETED, reason="visit_acknowledged",
                        actor_id="system", actor_role="agent", event_source="visit_calls",
                    )
                else:
                    self.state_store.transition(
                        event_id, CallState.CLARIFICATION_REQUIRED, reason="visit_acknowledgement_unclear",
                        actor_id="system", actor_role="agent", event_source="visit_calls",
                    )
            elif res.status is AttemptStatus.FAILED:
                self.state_store.transition(
                    event_id, CallState.PROCESSING_FAILED, reason=f"visit_failed: {res.error or 'provider_error'}",
                    actor_id="system", actor_role="telephony", event_source="visit_calls",
                )
                self.state_store.route_to_awaiting_human(
                    event_id, escalation_kind="ops", reason=f"Visit call failed: {res.error or 'provider_error'}",
                )
            else:
                self.state_store.transition(
                    event_id, CallState.NO_ANSWER, reason=f"visit_{res.status.value}",
                    actor_id="system", actor_role="telephony", event_source="visit_calls",
                )
            return self._finish(ev, status, outcome, next_action, error=res.error)
        except Exception as exc:                            # a bug must not leave the row stuck at 'calling'
            try:
                c = self.state_store.get_case(event_id)
                if c and c["call_state"] in (CallState.CALLING.value, CallState.CONNECTED.value, CallState.SCHEDULED.value):
                    self.state_store.transition(event_id, CallState.PROCESSING_FAILED, reason=f"visit_exception: {type(exc).__name__}", actor_id="system", actor_role="system")
                    self.state_store.route_to_awaiting_human(event_id, escalation_kind="ops", reason=f"Visit processing error: {type(exc).__name__}")
            except Exception:
                pass
            return self._finish(ev, "failed", UNRESOLVED, f"Processing failed ({type(exc).__name__})", write_back=False)

    def _whatsapp_after(self, ev: dict, ctx: dict, call_type: str) -> None:
        """After a visit call: 'the agronomist visited, the advisory is coming'. After an advisory call: the approved
        steps in writing. Off until WhatsApp is set up; a message problem never disturbs the call."""
        try:
            kind = KIND_ADVISORY if call_type == PRESCRIPTION else KIND_VISIT
            try:
                visit_day = datetime.fromisoformat(ctx.get("visit_date") or "").strftime("%d %b %Y")
            except ValueError:
                visit_day = self._now().strftime("%d %b %Y")        # Trust AI gave no visit date: the event is the visit
            values = trust_ai_whatsapp_values(kind, ctx["name"], ctx.get("crop", ""), ev.get("agronomist") or ctx.get("agronomist", ""),
                                              visit_date=visit_day,
                                              advisory_text=ctx.get("prescription_text", "") if kind == KIND_ADVISORY else "")
            self._service.send_whatsapp_once(ev["farmer_id"], self._now().date().isoformat(), f"{kind}:{ev['event_id']}", kind,
                                             values, self.test_phone or ctx.get("phone", ""))   # test mode: never the farmer
        except Exception:
            pass

    def _why_not(self, ev: dict, ctx: dict) -> str:
        if ctx["farmer_id"] and ctx["farmer_id"] != ev["farmer_id"]:
            return "Trust AI returned a different farmer"
        if not ctx["consent"]:
            return "No call consent"
        if not ctx["active"]:
            return "Farmer is inactive"
        if ctx["cycle_id"] != ev["cycle_id"]:
            return "The event's crop cycle is not the farmer's current one"
        if ev.get("event_type") == "prescription_approved":
            if ctx.get("prescription_id") != ev["visit_id"]:
                return "The event's prescription is not the farmer's current one in Trust AI"
            if ctx.get("prescription_status") != "approved" or not ctx.get("prescription_text"):
                return "No approved prescription in Trust AI: nothing is read out unless it is approved"
        if ctx.get("is_demo"):
            return ""                                       # simulated: no phone needed, none is ever dialled
        if not (self.test_phone or ctx["phone"]):
            return "No phone number in Trust AI"
        if not self.test_phone:
            try:
                self._clean_phone(ctx["phone"])
            except ValueError:
                return "Phone number in Trust AI is not a 10-digit mobile"
        return ""

    def _finish(self, ev: dict, status: str, outcome: str, next_action: str, error: str = "", write_back: bool = True) -> str:
        note = (error or "")[:120]
        checked_outcome = validate_outcome(outcome) or UNRESOLVED
        self._update(ev["event_id"], status=status, outcome=checked_outcome, next_action=next_action[:300],
                     **({"note": note} if note else {}))
        if write_back and self.trust_ai is not None:
            self._write_back(ev["event_id"])
        return status

    def _write_back(self, event_id: str) -> None:
        with self.lock:
            r = self.db.execute("SELECT event_id, cycle_id, farmer_id, status, outcome, acknowledged, farmer_issue, callback_time, "
                                "summary, next_action, call_id, updated_at, event_type FROM visit_calls WHERE event_id=?",
                                (event_id,)).fetchone()
        keys = ("event_id", "cycle_id", "farmer_id", "status", "outcome", "acknowledged", "farmer_issue", "callback_time",
                "summary", "next_action", "call_id", "at")
        payload = {"call_type": EVENT_CALLS.get(r[-1], CALL_TYPE), **{k: (v if v is not None else "") for k, v in zip(keys, r)}}
        try:
            self.trust_ai.post_outcome(payload)
            result = "sent"
        except Exception as exc:
            result = f"failed: {getattr(exc, 'safe_text', type(exc).__name__)}"[:80]
        self._update(event_id, written_back=result)

    # -- ACK-81: pre-speech turn-level advisory guardrail & decision ledger -----------------------------------------
    @staticmethod
    def _decision_row(r) -> dict:
        cols = ("decision_id", "event_id", "call_id", "turn_no", "idempotency_key", "decision",
                "allowed", "blocked", "farmer_utterance", "proposed_reply", "acknowledgement",
                "reason", "next_step", "safe_reply", "violations", "created_at")
        d = dict(zip(cols, r))
        d["allowed"] = bool(d["allowed"])
        d["blocked"] = bool(d["blocked"])
        try:
            d["violations"] = json.loads(d["violations"] or "[]")
        except (ValueError, TypeError):
            d["violations"] = []
        return d

    def advisory_decisions(self, event_id: str) -> list[dict]:
        """Ordered per-turn advisory decisions (Approved / Clarify / Escalate) for this call, separate from outcome."""
        with self.lock:
            rows = self.db.execute(
                "SELECT decision_id, event_id, call_id, turn_no, idempotency_key, decision, allowed, blocked, "
                "farmer_utterance, proposed_reply, acknowledgement, reason, next_step, safe_reply, violations, created_at "
                "FROM advisory_decisions WHERE event_id=? ORDER BY turn_no ASC, decision_id ASC",
                (event_id,),
            ).fetchall()
        return [self._decision_row(r) for r in rows]

    def evaluate_advisory_turn(
        self,
        event_id: str,
        proposed_reply: str,
        *,
        turn_no: int,
        farmer_utterance: str = "",
        prescription: dict | None = None,
        field_id: str = "",
        idempotency_key: str = "",
        call_id: str = "",
    ) -> dict:
        """Validate one proposed agent reply pre-speech and record Approved / Clarify / Escalate idempotently.

        Note on live Sarvam boundary: Sarvam Samvaad outbound calls currently speak from initial
        agent_variables without invoking a pre-speech turn hook on Connect. This method enforces
        the guardrail and records ordered decisions whenever invoked by a turn-level webhook or
        mock harness. Never alters the final ACK-75 call outcome in visit_calls.outcome.
        """
        if isinstance(turn_no, bool) or not isinstance(turn_no, int) or turn_no < 1:
            raise ValueError("turn_no must be a positive integer")
        idem = str(idempotency_key or "").strip()[:120] or f"turn-{turn_no}"
        with self.lock:
            ev_row = self.db.execute(
                "SELECT event_id, farmer_id, cycle_id, visit_id, agronomist, event_type, call_id "
                "FROM visit_calls WHERE event_id=?",
                (event_id,),
            ).fetchone()
            if not ev_row:
                raise KeyError(event_id)
            existing = self.db.execute(
                "SELECT decision_id, event_id, call_id, turn_no, idempotency_key, decision, allowed, blocked, "
                "farmer_utterance, proposed_reply, acknowledgement, reason, next_step, safe_reply, violations, created_at "
                "FROM advisory_decisions WHERE event_id=? AND (turn_no=? OR idempotency_key=?)",
                (event_id, turn_no, idem),
            ).fetchone()
            if existing:
                return {**self._decision_row(existing), "duplicate": True}

        ev = dict(zip(("event_id", "farmer_id", "cycle_id", "visit_id", "agronomist", "event_type", "call_id"), ev_row))
        if prescription is not None:
            rx = dict(prescription)
        elif self.trust_ai is not None:
            ctx = self.trust_ai.context(ev["farmer_id"])
            rx_status = ctx.get("prescription_status") or ""
            if ev["event_type"] == "prescription_approved" and ev["visit_id"] and ctx.get("prescription_id") != ev["visit_id"]:
                rx_status = "mismatch"
            rx = {
                "prescription_id": ctx.get("prescription_id") or "",
                "status": rx_status,
                "farmer_id": ctx.get("farmer_id") or ev["farmer_id"],
                "field_id": field_id or ctx.get("field_id") or "",
                "approved_by": ctx.get("prescription_approved_by") or ev["agronomist"] or ctx.get("agronomist") or "",
                "notes": ctx.get("prescription_notes") or "",
                "harvest_waiting_period": ctx.get("prescription_harvest_waiting_period") or "",
                "items": ctx.get("prescription_items") or [],
            }
        else:
            rx = {}

        prior = self.advisory_decisions(event_id)
        result = evaluate_advisory_reply(
            proposed_reply,
            rx,
            farmer_utterance=farmer_utterance,
            expected_farmer_id=ev["farmer_id"],
            expected_field_id=field_id or str(rx.get("field_id") or ""),
            agronomist_name=ev["agronomist"] or str(rx.get("approved_by") or ""),
            prior_decisions=prior,
        )
        now = self._now().isoformat(timespec="seconds")
        cid = str(call_id or ev.get("call_id") or "").strip()[:120]
        with self.lock:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO advisory_decisions("
                "event_id, call_id, turn_no, idempotency_key, decision, allowed, blocked, "
                "farmer_utterance, proposed_reply, acknowledgement, reason, next_step, safe_reply, violations, created_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    event_id, cid, turn_no, idem, result.decision,
                    1 if result.allowed else 0, 1 if result.blocked else 0,
                    str(farmer_utterance or "")[:1000], str(proposed_reply or "")[:2000],
                    result.acknowledgement[:500], result.reason[:1000], result.next_step[:500],
                    result.safe_reply[:2000],
                    json.dumps([v.to_dict() for v in result.violations], ensure_ascii=False),
                    now,
                ),
            )
            inserted = cur.rowcount == 1
            self.db.commit()
            stored = self.db.execute(
                "SELECT decision_id, event_id, call_id, turn_no, idempotency_key, decision, allowed, blocked, "
                "farmer_utterance, proposed_reply, acknowledgement, reason, next_step, safe_reply, violations, created_at "
                "FROM advisory_decisions WHERE event_id=? AND (turn_no=? OR idempotency_key=?)",
                (event_id, turn_no, idem),
            ).fetchone()
        return {**self._decision_row(stored), "duplicate": not inserted}

    # -- what the dashboard reads -------------------------------------------------------------------------------------
    def calls(self, limit: int = 100) -> list[dict]:
        cols = ("event_id", "received_at", "event_type", "farmer_id", "farmer_name", "cycle_id", "visit_id", "agronomist", "status", "outcome",
                "call_state", "acknowledged", "farmer_issue", "callback_time", "summary", "next_action", "call_id", "duration_s", "note",
                "written_back", "updated_at", "source")
        with self.lock:
            rows = self.db.execute(f"SELECT {', '.join(cols)} FROM visit_calls ORDER BY received_at DESC LIMIT ?", (limit,)).fetchall()
            dec_rows = self.db.execute(
                "SELECT decision_id, event_id, call_id, turn_no, idempotency_key, decision, allowed, blocked, "
                "farmer_utterance, proposed_reply, acknowledgement, reason, next_step, safe_reply, violations, created_at "
                "FROM advisory_decisions ORDER BY turn_no ASC, decision_id ASC"
            ).fetchall()
        by_event: dict[str, list[dict]] = {}
        for dr in dec_rows:
            d = self._decision_row(dr)
            by_event.setdefault(d["event_id"], []).append(d)
        cases = {c["case_id"]: c for c in self.state_store.list_cases()}
        out = []
        for r in rows:
            item = dict(zip(cols, r))
            c = cases.get(item["event_id"])
            if c:
                item["call_state"] = c["call_state"]
                item["call_state_label"] = c["call_state_label"]
                item["call_state_display"] = c["call_state_display"]
                item["assigned_owner"] = c["assigned_owner"]
                item["assigned_role"] = c["assigned_role"]
            item["advisory_decisions"] = by_event.get(item["event_id"], [])
            out.append(item)
        return out

    def status(self) -> dict:
        return {"webhook": bool(self.secret), "trust_ai": repr(self.trust_ai) if self.trust_ai else "",
                "calls": getattr(self.dialler, "mode", ""), "note": self.note, "test_mode": bool(self.test_phone),
                "checked_at": datetime.now().isoformat(timespec="seconds")}
