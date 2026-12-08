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

The call details packet (ACK-79, call_packet.py): before every attempt the farmer, crop cycle and visit are read once
into one packet (Trust AI when connected, otherwise Agrythm Connect's farmer tables) and checked. A missing or wrong value
skips the call with the reason saved; the call then uses only the packet, and the packet is saved with the call.

Gate 0 rules, the same as the weather call (service.py): calls only from 05:00 to 22:00 IST when
GATE0_VISIT_CALL_HOURS=on (off until production, user 6 Dec 2026; then an event at night is called at 05:00 and demo
farmers, whose calls are simulated, are not held), and retries: not picked
up, busy, or heard but not confirmed is tried again after 30 minutes, then after 1 hour (3 attempts); a provider failure
once after 30 minutes; a network drop after 5 minutes without counting (twice a day). No retry on another day, after
22:00 (when calling hours are on), after a farmer's report, or once confirmed; a retry missed by more than 30 minutes is dropped, not placed late.
The result goes back to Trust AI once, when the last attempt is done.

Not built yet: the requested-time callback for visit calls (not wanted for the acknowledgement call), recovery of a visit
call lost to a server restart, and calls 02 to 04.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import uuid
from dataclasses import replace
from .script import format_now
from datetime import date, datetime, time as dtime, timedelta

from .adapters.dialers import MockVisitDialler, ScenarioVisitDialler, make_visit_dialler
from .adapters.sarvam_campaign import scrub
from .adapters.trust_ai_http import make_trust_ai, prescription_text  # noqa: F401 (prescription_text re-exported)
from .advisory_guardrail import evaluate_advisory_reply
from .call_packet import (RECENT_CALLS, CallPacket, RecentCall, can_wait, check as check_packet,
                          from_profile, from_trust_ai, visit_max_age_days, with_event)
from .call_states import CallStateStore, migrate_call_states
from .contracts import AttemptStatus, CallOutcome, CallState, Language
from .db import migrate_call_outcomes, validate_outcome
from .messages import KIND_ADVISORY, KIND_FPO_READY, KIND_VISIT, build_trust_ai_email, trust_ai_whatsapp_values

CALL_TYPE = "visit_acknowledgement"
PRESCRIPTION = "prescription"
FPO_READY = "fpo_ready"
EVENT_CALLS = {"visit_completed": CALL_TYPE, "prescription_approved": PRESCRIPTION,   # Trust AI event -> call_type
               "bill_ready": FPO_READY}                                           # ACK-118: the FPO has the products ready
EVENT_ALIASES = {"advisory_approved": "prescription_approved"}                     # the same event under the ticket's name
# FPO events (ACK-74): checked, stored with their source and time, never stored twice; no call yet (calls 02 to 04 are
# not built), so they go in their own table, fpo_events, and never into visit_calls or Call Logs
STORED_ONLY = {"handover_confirmed": "fpo"}       # bill_ready became a call (ACK-118, 8 Dec 2026)
STORED = "stored"
COMPLETED, FOLLOW_UP, ESCALATION, UNRESOLVED = (
    CallOutcome.COMPLETED.value,
    CallOutcome.FOLLOW_UP_REQUIRED.value,
    CallOutcome.HUMAN_ESCALATION.value,
    CallOutcome.UNRESOLVED.value,
)
_LANG_NAMES = {Language.HI: "Hindi", Language.EN: "English", Language.KN: "Kannada", Language.TE: "Telugu"}

# Gate 0 calling rules (service.py, team decisions of 5 Nov 2026), applied to visit and advisory calls (ACK-79)
CALL_FROM, CALL_TO = dtime(5, 0), dtime(22, 0)
RETRY_GAPS_MIN = (30, 60)          # not picked up, busy, or heard but not confirmed: 30 min, then 1 hour (3 attempts)
FAILURE_RETRY_GAPS_MIN = (30,)     # a provider or number failure: once, after 30 min
NETWORK_DROP = "network_drop"      # set by the Sarvam adapter when a connected call was cut by the network
MAX_FREE_RETRIES = 2               # a dropped call is retried twice a day without counting as an attempt
NETWORK_RETRY_MIN = 5
GRACE_MINUTES = 30                 # a retry not placed within this long after its time is dropped, not placed late
MAX_ATTEMPTS = 3
WAITING, RETRYING = "waiting", "retrying"     # visit_calls.status while a first call or a retry waits for its time
# Missing data (user, 7 Dec 2026, after Sai's Sprint 1 review): checked again every 30 minutes for up to 4 hours from
# when the event came in, then a person is asked to look. It never loops for ever. GATE0_VISIT_DATA_WAIT_HOURS sets the 4.
DATA_WAIT_HOURS = 4
DATA_RECHECK_MIN = 30
# ACK-80, the event planner (user, 7 Dec 2026): one button in Trust AI (Visit done), the rest automatic. The visit
# acknowledgement waits CALL_DELAY_HOURS; if the advisory is approved by then it is skipped (the advisory call tells the
# farmer instead); otherwise it is placed (with observations, ACK-79) between PLAN_FROM and PLAN_TO (Sai: no calls at
# night), a later time moving to PLAN_FROM the next morning. GATE0_VISIT_CALL_DELAY_HOURS=0 calls at once. The advisory
# call and the Call button are never delayed.
CALL_DELAY_HOURS = 4
PLAN_FROM, PLAN_TO = dtime(9, 0), dtime(18, 0)   # the default; GATE0_CALL_WINDOW="HH:MM-HH:MM" changes it


def call_window(text) -> tuple:
    """GATE0_CALL_WINDOW, e.g. "09:00-18:00": when planned visit, FPO and advisory calls may go. Bad or missing: default."""
    try:
        a, b = (dtime.fromisoformat(x.strip()) for x in str(text or "").split("-", 1))
        return (a, b) if a < b else (PLAN_FROM, PLAN_TO)
    except ValueError:
        return PLAN_FROM, PLAN_TO
VISIT_DELAY = "planned_visit_call"   # visit_retries.error of the planned first call
CALL_NAMES = {"visit_completed": "Visit acknowledgement call", "prescription_approved": "Advisory call",
              "bill_ready": "FPO products-ready call"}
# ACK-118 (agreed 8 Dec 2026): an approved advisory first waits for the FPO until the next morning (FPO_WAIT, setting
# GATE0_ADVISORY_FPO_WAIT: "morning", a number of hours, or 0). The FPO's "Products ready" (bill_ready) calls the farmer
# with the bill; the time he gives to collect moves the advisory call to then. The advisory call always asks first
# whether the farmer has the products (guardrails GR-07 to GR-10): no -> called again when he says he will have them
# (next morning if he gives no time); after PROCURE_MAX_CHECKS "not yet" a person is asked to help.
WAIT_FPO = "waiting_for_fpo"            # visit_retries.error of the advisory's wait for the FPO
PROCURE_CHECK = "procurement_follow_up" # visit_retries.error of the next advisory call after "not yet"
IN_WINDOW = "planned_in_window"         # visit_retries.error of a call moved into 09:00 to 18:00
PROCURE_MAX_CHECKS = 3
IDENTITY_CHECK_CALLS = 3               # ask 'am I speaking with ...' on the first 3 answered calls only
DATA_WAIT = "waiting_for_data"     # visit_retries.error of a re-check (not an attempt: the attempt number does not move)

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
-- ACK-79: each attempt still to be placed (a retry, or a first call held until 05:00), like dash_retries
CREATE TABLE IF NOT EXISTS visit_retries(
  event_id TEXT, attempt_no INT, due_at TEXT, status TEXT, note TEXT, error TEXT,
  PRIMARY KEY(event_id, attempt_no));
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
        return UNRESOLVED, "Farmer not reached: call again or contact them"
    issue = str(out.get("farmer_issue") or "").strip()
    if issue:
        return ESCALATION, "Agronomist to review what the farmer reported"
    callback = str(out.get("callback_time") or "").strip()
    if callback:
        return FOLLOW_UP, f"Farmer asked to be called at {callback}"
    if str(out.get("acknowledged") or "").lower() == "yes":
        if call_type == PRESCRIPTION:
            return COMPLETED, "Prescription understood: next, inputs to the farmer and the spray plan"
        if call_type == FPO_READY:
            return COMPLETED, "Farmer told the products are ready and the bill"
        return COMPLETED, "Advisory pending: approve the prescription"
    return FOLLOW_UP, "Farmer did not confirm: call again"


class VisitCalls:
    def __init__(self, service, env: dict | None = None, dialler=None, trust_ai=None, background: bool = True,
                 farmers=None):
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
        self.farmers = farmers                             # ACK-106 farmer data reader: used when Trust AI is not connected
        self.max_visit_age = visit_max_age_days(e)
        self.call_hours = str(e.get("GATE0_VISIT_CALL_HOURS") or "").strip().lower() in ("1", "on", "true", "yes")
        try:
            hours = float(str(e.get("GATE0_VISIT_DATA_WAIT_HOURS") or DATA_WAIT_HOURS).strip())
        except ValueError:
            hours = DATA_WAIT_HOURS
        self.data_wait = timedelta(hours=hours if hours >= 0 else DATA_WAIT_HOURS)
        try:
            delay = float(str(e.get("GATE0_VISIT_CALL_DELAY_HOURS") or CALL_DELAY_HOURS).strip())
        except ValueError:
            delay = CALL_DELAY_HOURS
        self.call_delay = timedelta(hours=delay if delay >= 0 else CALL_DELAY_HOURS)
        self.fpo_wait = str(e.get("GATE0_ADVISORY_FPO_WAIT") or "morning").strip().lower()
        self.plan_from, self.plan_to = call_window(e.get("GATE0_CALL_WINDOW"))   # 09:00-18:00 unless set (MoM 7 Dec)
        try:
            self.procure_max = max(1, int(str(e.get("GATE0_PROCURE_MAX_CHECKS") or PROCURE_MAX_CHECKS).strip()))
        except ValueError:
            self.procure_max = PROCURE_MAX_CHECKS
        # the observations are spoken only once the Sarvam visit agent declares observations_text (it refuses others)
        self.send_observations = str(e.get("SARVAM_VISIT_OBSERVATIONS") or "").strip().lower() in ("1", "on", "true", "yes")
        # ask 'am I speaking with ...' only on a farmer's first calls (user, 8 Dec 2026): after this many answered calls
        # of any kind the call opens with 'do you have a few minutes to talk about ...'. Sent to the Sarvam agent only
        # once it declares identity_check and call_topic (SARVAM_VISIT_IDENTITY=on); simulated calls always get them.
        try:
            self.identity_calls = max(0, int(str(e.get("GATE0_IDENTITY_CHECK_CALLS") or IDENTITY_CHECK_CALLS).strip()))
        except ValueError:
            self.identity_calls = IDENTITY_CHECK_CALLS
        self.send_identity = str(e.get("SARVAM_VISIT_IDENTITY") or "").strip().lower() in ("1", "on", "true", "yes")
        self.max_attempts = getattr(getattr(service, "settings", None), "max_attempts", MAX_ATTEMPTS)
        if hasattr(service, "tick_jobs"):                  # visit retries run on the dashboard service's tick
            service.tick_jobs.append(self.run_due_retries)
        self.background = background
        with self.lock:
            self.db.executescript(_SCHEMA)
            have = {r[1] for r in self.db.execute("PRAGMA table_info(visit_calls)").fetchall()}
            for col in ("source TEXT", "packet TEXT", "attempts INT", "next_try_at TEXT", "occurred_at TEXT",
                        "details TEXT", "procure_checks INT", "waited TEXT"):
                if col.split()[0] not in have:             # source: where the event came from; the rest: ACK-79
                    self.db.execute(f"ALTER TABLE visit_calls ADD COLUMN {col}")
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
                                                                  "agronomist_name", "occurred_at")}
        if etype in ("prescription_approved", "bill_ready"):
            fields["visit_id"] = fields["prescription_id"]   # the column keeps the event's reference: visit or prescription id
        details = ""
        if etype == "bill_ready":                            # the FPO's bill: digits only, pickup or delivery
            amount = "".join(ch for ch in str(ev.get("bill_amount") or "") if ch.isdigit() or ch == ".").strip(".")
            fields["bill_amount"] = amount[:12]
            details = json.dumps({"bill_amount": amount[:12], "fulfilment": str(ev.get("fulfilment") or "pickup").strip().lower()[:20],
                                  "ready_on": str(ev.get("ready_on") or "").strip()[:10],
                                  "fpo_name": str(ev.get("fpo_name") or "").strip()[:60]})
        needed = ("event_id", "farmer_id") if etype in STORED_ONLY else \
            ("event_id", "farmer_id", "cycle_id") + (("prescription_id",) if etype in ("prescription_approved", "bill_ready") else ()) \
            + (("bill_amount",) if etype == "bill_ready" else ())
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
                "status, call_state, updated_at, source, occurred_at, details) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fields["event_id"], now, etype, fields["farmer_id"], fields["cycle_id"], fields["visit_id"],
                 fields["agronomist_name"], "received", CallState.SCHEDULED.value, now, "trust_ai",
                 fields["occurred_at"], details)).rowcount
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
            busy = self.db.execute("SELECT 1 FROM visit_calls WHERE farmer_id=? AND status IN ('received','calling','waiting','retrying')",
                                   (farmer_id,)).fetchone()
        if busy:
            raise ValueError("a call to this farmer is already in progress")
        etype = {v: k for k, v in EVENT_CALLS.items()}[call_type]
        # no calling-hours check: a call placed by hand can be made at any time, as for the weather call (team, 15 Nov)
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
            cur = self.db.execute("SELECT event_id, farmer_id, cycle_id, visit_id, agronomist, event_type, occurred_at "
                                  "FROM visit_calls WHERE event_id=?", (event_id,))
            r = cur.fetchone()
        return dict(zip(("event_id", "farmer_id", "cycle_id", "visit_id", "agronomist", "event_type", "occurred_at"), r)) if r else {}

    def process(self, event_id: str, attempt_no: int = 1) -> str:
        """Packet, checks, call, outcome, then a retry or the write-back (ACK-79). Never raises; returns the status."""
        ev = self._row(event_id)
        if not ev:
            return "unknown"
        try:
            self.state_store.ensure_case(
                event_id, source_table="visit_calls", farmer_id=ev["farmer_id"],
                call_date="", record_kind=ev["event_type"] or CALL_TYPE,
                initial_state=CallState.SCHEDULED, reason="visit_process_start",
            )
            if self.trust_ai is None and self.farmers is None:
                self.state_store.transition(event_id, CallState.CLOSED, reason="precheck_skipped: trust_ai_not_set", actor_id="system", actor_role="system")
                return self._finish(ev, "skipped", UNRESOLVED, "No farmer source: Trust AI is not set up (TRUST_AI_BASE_URL) "
                                    "and no farmer tables", write_back=False)
            try:
                packet = self._packet(ev)
            except Exception as exc:
                why = f"Could not read the farmer's details ({getattr(exc, 'safe_text', type(exc).__name__)})"
                return self._missing_data(ev, attempt_no, why, write_back=False)
            if packet is not None:                          # saved with the call: what it was based on (never the phone)
                self._update(event_id, farmer_name=packet.name[:80], packet=json.dumps(packet.record(), ensure_ascii=False))
            if self.state_store.is_suspended(ev["farmer_id"]):
                self.state_store.transition(event_id, CallState.CLOSED, reason="stop_suppressed: farmer suspended", actor_id="system", actor_role="system")
                return self._finish(ev, "skipped", UNRESOLVED, "Calls suspended pending stop-call decision")
            reason = self._why_not(ev, packet)
            if reason and can_wait(reason) and attempt_no == 1:
                return self._missing_data(ev, attempt_no, reason)
            if reason:
                self.state_store.transition(event_id, CallState.CLOSED, reason=f"precheck_skipped: {reason}", actor_id="system", actor_role="system")
                return self._finish(ev, "skipped", UNRESOLVED, reason)
            demo = packet.is_demo                           # a demo (test) farmer is never really called: simulated result
            by_hand = ev["event_id"].startswith("AC-") and attempt_no == 1   # the Call button: any time (team, 15 Nov)
            if EVENT_CALLS.get(ev["event_type"]) == CALL_TYPE and attempt_no == 1 and not by_hand and self.call_delay:
                planned = self._planned_time(self._received(event_id))       # ACK-80: not at once
                if self._now() < planned:
                    self._queue(event_id, 1, planned, VISIT_DELAY)
                    self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=planned.isoformat(timespec="seconds"),
                                 next_action=f"Visit done: calling at {planned:%d %b %H:%M}, unless the advisory is "
                                             "approved before then (the advisory call then tells the farmer)")
                    return WAITING
                if self._advisory_since(ev):
                    self._safe_state(event_id, CallState.CLOSED, "precheck_skipped: advisory ready")
                    self._update(event_id, next_try_at="")
                    return self._finish(ev, "skipped", UNRESOLVED, "No call: the advisory was approved before this call "
                                        "was due, so the advisory call tells the farmer instead")
            etype_call = EVENT_CALLS.get(ev["event_type"])
            if etype_call == PRESCRIPTION and attempt_no == 1 and not by_hand and not self._waited(event_id):
                until = self._fpo_deadline(self._received(event_id))         # ACK-118: the FPO gets a chance first
                if until is not None and self._now() < until:
                    self._queue(event_id, 1, until, WAIT_FPO)
                    self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=until.isoformat(timespec="seconds"),
                                 waited="fpo", next_action=f"Waiting for the FPO to get the products ready (until "
                                 f"{until:%d %b %H:%M}); then the advisory call checks with the farmer")
                    return WAITING
            if etype_call == FPO_READY and attempt_no == 1 and not self._in_plan_window(self._now()):
                at = self._window_fit(self._now())                           # products ready late: next morning
                self._queue(event_id, 1, at, IN_WINDOW)
                self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=at.isoformat(timespec="seconds"),
                             next_action=f"Products ready: calling the farmer at {at:%d %b %H:%M} (calls 09:00 to 18:00)")
                return WAITING
            if not demo and not by_hand and not self._in_hours(self._now()):
                return self._hold(ev, attempt_no)           # Gate 0: what the system places itself, 05:00 to 22:00 only
            language, call_type = packet.language, packet.call_type
            dialler = ScenarioVisitDialler(packet.call_scenario or "completed") if demo else self.dialler
            phone = "" if demo else (self.test_phone or packet.phone)
            identity = None
            if self.send_identity or isinstance(dialler, MockVisitDialler):   # simulated calls script both openings
                identity = self._confirmed_calls(ev["farmer_id"], event_id) < self.identity_calls
            variables = packet.variables(format_now(self._now()), self.send_observations, identity)   # only the packet's values
            self._update(event_id, status="calling", attempts=attempt_no, next_try_at="",
                         note="simulated (demo farmer)" if demo else "test number" if self.test_phone else "")
            self.state_store.transition(event_id, CallState.CALLING, reason="dialling_begins (visit)", actor_id="system", actor_role="scheduler", event_source="visit_calls", attempt_no=1)
            try:
                res = dialler.place(phone, _LANG_NAMES[language], variables)
            except Exception as exc:
                due = self._plan_retry(ev, attempt_no, AttemptStatus.FAILED, {}, "")   # Gate 0: a failure is retried once
                self.state_store.transition(event_id, CallState.PROCESSING_FAILED, reason=f"provider_call_failed: {type(exc).__name__}", actor_id="system", actor_role="telephony")
                if due:
                    return self._retry_later(ev, attempt_no, due, UNRESOLVED, f"The call could not be placed ({type(exc).__name__})")
                self.state_store.route_to_awaiting_human(event_id, escalation_kind="ops", reason=f"Visit call failed: {type(exc).__name__}")
                return self._finish(ev, "failed", UNRESOLVED, f"The call could not be placed ({type(exc).__name__})")
            out = {}
            if res.status is AttemptStatus.ANSWERED:
                with self.lock:
                    rnd = self.db.execute("SELECT procure_checks FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
                rnd = int((rnd[0] if rnd else 0) or 0)          # a new advisory call after "not yet" is a new event
                self.state_store.transition(
                    event_id, CallState.CONNECTED, reason="farmer_answered_visit",
                    actor_id="system", actor_role="telephony", event_source="telephony",
                    provider_event_id=(res.provider_call_id or f"visit-{event_id}") + (f"#{rnd}" if rnd else ""),
                    attempt_no=1, is_provider_event=True,
                )
            if res.status is AttemptStatus.ANSWERED and res.provider_call_id:
                try:
                    out = dialler.outputs(res.provider_call_id) or {}
                except Exception:
                    out = {}
            if (res.status is AttemptStatus.ANSWERED and call_type == PRESCRIPTION
                    and str(out.get("procured") or "").strip().lower() == "no" and not str(out.get("farmer_issue") or "").strip()):
                return self._not_procured(ev, res, out)                       # GR-09 / GR-10: no advice read yet
            due = self._plan_retry(ev, attempt_no, res.status, out, res.error)   # Gate 0 retry rules
            if not demo and res.status is not AttemptStatus.FAILED and not due:
                # the written copy: a real farmer only, answered or after the last attempt; none after a provider
                # failure (as for weather), and none while a retry is still coming
                self._whatsapp_after(ev, packet, call_type)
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
                        agronomist_hint=ev.get("agronomist") or packet.agronomist or "",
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
                if not due:                                 # a retry is coming: the team is told only after the last one
                    self.state_store.route_to_awaiting_human(
                        event_id, escalation_kind="ops", reason=f"Visit call failed: {res.error or 'provider_error'}",
                    )
            else:
                self.state_store.transition(
                    event_id, CallState.NO_ANSWER, reason=f"visit_{res.status.value}",
                    actor_id="system", actor_role="telephony", event_source="visit_calls",
                )
            if due:
                return self._retry_later(ev, attempt_no, due, outcome, res.error)
            if call_type == FPO_READY and res.status is AttemptStatus.ANSWERED:
                moved = self._move_advisory(ev, str(out.get("procure_date") or ""))
                if moved:
                    next_action = f"{next_action}; advisory call at {moved:%d %b %H:%M}"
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

    def _whatsapp_after(self, ev: dict, packet: CallPacket, call_type: str) -> None:
        """After a visit call: 'the agronomist visited, the advisory is coming'. After an advisory call: the approved
        steps in writing. After a products-ready call: the bill and pickup or delivery. WhatsApp when it is set up, email
        until then (ACK-118); a message problem never disturbs the call."""
        try:
            kind = {PRESCRIPTION: KIND_ADVISORY, FPO_READY: KIND_FPO_READY}.get(call_type, KIND_VISIT)
            try:
                visit_day = datetime.fromisoformat(packet.visit_date or "").strftime("%d %b %Y")
            except ValueError:
                visit_day = self._now().strftime("%d %b %Y")        # an advisory has no visit date of its own
            facts = dict(visit_date=visit_day,
                         advisory_text=packet.prescription_text if kind == KIND_ADVISORY else "",
                         bill_amount=packet.bill_amount if kind == KIND_FPO_READY else "",
                         fulfilment_text=packet.fulfilment_text if kind == KIND_FPO_READY else "")
            values = trust_ai_whatsapp_values(kind, packet.name, packet.crop, packet.agronomist_spoken, **facts)
            email = build_trust_ai_email(kind, packet.name, packet.crop, packet.agronomist_spoken, **facts)
            self._service.send_whatsapp_once(ev["farmer_id"], self._now().date().isoformat(), f"{kind}:{ev['event_id']}", kind,
                                             values, self.test_phone or packet.phone,   # test mode: never the farmer
                                             email=email, test_mode=bool(self.test_phone))
        except Exception:
            pass

    # -- the call details packet (ACK-79) -------------------------------------------------------------------------------
    def _packet(self, ev: dict) -> CallPacket | None:
        """The farmer, crop cycle and visit, read once. None: the farmer is not found. Raises when the source cannot be
        read (Trust AI down, database unreachable): that is a failure, not a missing farmer."""
        call_type = EVENT_CALLS.get(ev["event_type"], CALL_TYPE)
        recent = self._recent_calls(ev["farmer_id"], ev["event_id"])
        if self.trust_ai is not None:
            try:
                ctx = self.trust_ai.context(ev["farmer_id"])
            except Exception as exc:
                if getattr(exc, "safe_text", "") == "HTTP 404":
                    return None                             # Trust AI does not know this farmer
                raise
            if not ctx or not (ctx.get("farmer_id") or ctx.get("name")):
                return None
            packet = from_trust_ai(ctx, call_type, recent)
        else:
            profile = self.farmers.get_profile(ev["farmer_id"])
            if profile is None:
                if getattr(self.farmers, "last_error", ""):
                    raise RuntimeError(self.farmers.last_error)
                return None
            rx = profile.advisory
            packet = from_profile(profile, call_type, recent, prescription_text(list(rx.items), rx.notes) if rx else "")
        if not packet.farmer_id:
            packet = replace(packet, farmer_id=ev["farmer_id"])
        if call_type == CALL_TYPE and ev.get("visit_id"):
            if packet.visit_id and packet.visit_id != ev["visit_id"]:
                packet = replace(packet, observations="")                # those were recorded at another visit
            packet = replace(packet, visit_id=ev["visit_id"])            # the event's own visit wins over the last one
        if call_type == CALL_TYPE and (ev.get("occurred_at") or "")[:10]:
            packet = replace(packet, visit_date=ev["occurred_at"][:10])   # and so does its date
        if call_type == FPO_READY:                              # the FPO's bill, from its bill_ready event
            with self.lock:
                r = self.db.execute("SELECT details FROM visit_calls WHERE event_id=?", (ev["event_id"],)).fetchone()
            try:
                d = json.loads(r[0]) if r and r[0] else {}
            except ValueError:
                d = {}
            when = f" on {d['ready_on']}" if d.get("ready_on") else ""
            how = (f"Will be delivered to the farm{when}" if d.get("fulfilment") == "delivery"
                   else f"Ready to pick up at the FPO{when}")
            packet = replace(packet, bill_amount=str(d.get("bill_amount") or ""), fulfilment_text=how)
        return with_event(packet, ev.get("agronomist") or "")

    def _recent_calls(self, farmer_id: str, exclude_event: str) -> tuple:
        """The farmer's last RECENT_CALLS finished calls of any kind (weather, visit, advisory), newest first."""
        found = []
        with self.lock:
            try:
                for etype, when, outcome, status in self.db.execute(
                        "SELECT event_type, updated_at, outcome, status FROM visit_calls WHERE farmer_id=? AND event_id<>? "
                        "AND status NOT IN ('received','calling','waiting','retrying')", (farmer_id, exclude_event)).fetchall():
                    kind = "advisory" if EVENT_CALLS.get(etype) == PRESCRIPTION else "visit acknowledgement"
                    found.append(RecentCall((when or "")[:16], kind, outcome or status or ""))
            except Exception:
                pass
            try:
                for day, when, outcome, status in self.db.execute(
                        "SELECT call_date, updated_at, outcome, status FROM dash_results WHERE farmer_id=?", (farmer_id,)).fetchall():
                    found.append(RecentCall((when or day or "")[:16], "weather", outcome or status or ""))
            except Exception:
                pass                                        # no weather calls table here: nothing to add
        found.sort(key=lambda c: c.when, reverse=True)
        return tuple(found[:RECENT_CALLS])

    def _confirmed_calls(self, farmer_id: str, exclude_event: str) -> int:
        """How many earlier calls of any kind (weather, visit, advisory, products ready) the farmer answered and took
        part in: the person on this number has been the farmer that many times."""
        n = 0
        with self.lock:
            try:
                n += self.db.execute(
                    "SELECT COUNT(*) FROM visit_calls WHERE farmer_id=? AND event_id<>? AND status='completed' "
                    "AND (LOWER(COALESCE(acknowledged,'')) IN ('yes','no') OR outcome='Completed')",
                    (farmer_id, exclude_event)).fetchone()[0]
            except Exception:
                pass
            try:
                n += self.db.execute("SELECT COUNT(*) FROM dash_results WHERE farmer_id=? AND "
                                     "LOWER(COALESCE(understood_weather,'')) IN ('yes','no')", (farmer_id,)).fetchone()[0]
            except Exception:
                pass                                        # no weather calls table here: nothing to add
        return n

    def _why_not(self, ev: dict, packet: CallPacket | None) -> str:
        return check_packet(packet, event_farmer_id=ev["farmer_id"], event_cycle_id=ev["cycle_id"], event_ref=ev["visit_id"],
                            call_type=EVENT_CALLS.get(ev["event_type"], CALL_TYPE), today=self._now().date(),
                            max_age_days=self.max_visit_age, test_phone=self.test_phone, clean_phone=self._clean_phone)

    # -- Gate 0 calling hours and retries, the same rules as the weather call (ACK-79) ----------------------------------
    def _in_hours(self, at: datetime) -> bool:
        """Calling hours are off until production (user, 6 Dec 2026): GATE0_VISIT_CALL_HOURS=on turns them on."""
        return not self.call_hours or CALL_FROM <= at.timetz().replace(tzinfo=None) <= CALL_TO

    def _safe_state(self, event_id: str, target: CallState, reason: str, **updates) -> None:
        """A state change for a retry or a held call; a change the state machine does not allow is left out, never fatal."""
        try:
            self.state_store.transition(event_id, target, reason=reason, actor_id="system", actor_role="scheduler",
                                        event_source="visit_retries", **({"updates": updates} if updates else {}))
        except Exception:
            pass

    def _queue(self, event_id: str, attempt_no: int, due: datetime, error: str = "") -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO visit_retries VALUES(?,?,?,?,?,?)",
                            (event_id, attempt_no, due.isoformat(timespec="seconds"), "pending", "", error or ""))
            self.db.commit()

    def _hold(self, ev: dict, attempt_no: int) -> str:
        """Outside 05:00 to 22:00. A first call waits for 05:00 (the packet is read and checked again then); a retry that
        came too late is not moved to another day (Gate 0)."""
        now = self._now()
        if attempt_no > 1:
            return self._finish(ev, "no_answer", UNRESOLVED, "Farmer not reached: the next try fell outside calling hours")
        due = datetime.combine(now.date() + timedelta(days=1 if now.timetz().replace(tzinfo=None) > CALL_TO else 0),
                               CALL_FROM, tzinfo=now.tzinfo)
        self._queue(ev["event_id"], 1, due)
        self._update(ev["event_id"], status=WAITING, outcome=UNRESOLVED, next_try_at=due.isoformat(timespec="seconds"),
                     next_action=f"Outside calling hours (05:00 to 22:00): calling at {due:%d %b %H:%M}")
        return WAITING

    def _received(self, event_id: str) -> datetime:
        """When the event came in (the start of the 4-hour waits)."""
        with self.lock:
            r = self.db.execute("SELECT received_at FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        try:
            return datetime.fromisoformat(r[0]) if r and r[0] else self._now()
        except ValueError:
            return self._now()

    def _planned_time(self, received: datetime) -> datetime:
        """ACK-80: CALL_DELAY_HOURS after Visit done, moved inside the call window (a later time: next morning)."""
        at = received + self.call_delay
        clock = at.timetz().replace(tzinfo=None)
        if clock < self.plan_from:
            return datetime.combine(at.date(), self.plan_from, tzinfo=at.tzinfo)
        if clock > self.plan_to:
            return datetime.combine(at.date() + timedelta(days=1), self.plan_from, tzinfo=at.tzinfo)
        return at

    def _advisory_since(self, ev: dict) -> bool:
        """An advisory (prescription) call for the same farmer and crop cycle came in after this visit."""
        with self.lock:
            r = self.db.execute("SELECT received_at FROM visit_calls WHERE event_id=?", (ev["event_id"],)).fetchone()
            return bool(r and self.db.execute(
                "SELECT 1 FROM visit_calls WHERE farmer_id=? AND cycle_id=? AND event_type='prescription_approved' "
                "AND received_at>=? AND event_id<>?", (ev["farmer_id"], ev["cycle_id"], r[0], ev["event_id"])).fetchone())

    # -- ACK-118: the FPO, and the procurement check -------------------------------------------------------------------
    def _waited(self, event_id: str) -> bool:
        with self.lock:
            r = self.db.execute("SELECT waited FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        return bool(r and r[0])

    def _fpo_deadline(self, received: datetime) -> datetime | None:
        """Until when an approved advisory waits for the FPO: the start of the call window next morning by default."""
        if self.fpo_wait in ("0", "off", "no", ""):
            return None
        if self.fpo_wait == "morning":
            return datetime.combine(received.date() + timedelta(days=1), self.plan_from, tzinfo=received.tzinfo)
        try:
            return self._window_fit(received + timedelta(hours=float(self.fpo_wait)))
        except ValueError:
            return datetime.combine(received.date() + timedelta(days=1), self.plan_from, tzinfo=received.tzinfo)

    def _in_plan_window(self, at: datetime) -> bool:
        return self.plan_from <= at.timetz().replace(tzinfo=None) <= self.plan_to

    def _window_fit(self, at: datetime) -> datetime:
        """The same time if inside the call window; earlier -> its start that day; later -> its start next day."""
        clock = at.timetz().replace(tzinfo=None)
        if clock < self.plan_from:
            return datetime.combine(at.date(), self.plan_from, tzinfo=at.tzinfo)
        if clock > self.plan_to:
            return datetime.combine(at.date() + timedelta(days=1), self.plan_from, tzinfo=at.tzinfo)
        return at

    def _when_farmer_said(self, text: str) -> datetime:
        """The time the farmer gave ('2026-12-04', '2026-12-04 10:30', '16:30'), inside the calling window. Nothing
        usable or already past: the next morning."""
        now = self._now()
        text = (text or "").strip()
        at = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d", "%H:%M"):
            try:
                d = datetime.strptime(text[:16], fmt)
            except ValueError:
                continue
            if fmt == "%H:%M":
                d = datetime.combine(now.date(), d.time())
            elif fmt == "%Y-%m-%d":
                d = datetime.combine(d.date(), self.plan_from)
            at = d.replace(tzinfo=now.tzinfo)
            break
        if at is None or at <= now:
            at = datetime.combine(now.date() + timedelta(days=1), self.plan_from, tzinfo=now.tzinfo)
        return self._window_fit(at)

    def _move_advisory(self, ev: dict, said: str) -> datetime | None:
        """After the products-ready call: the farmer's collection time moves the waiting advisory call to then. No time
        given: the next morning, as the agent tells him, never straight after the products-ready call."""
        with self.lock:
            r = self.db.execute("SELECT c.event_id FROM visit_calls c JOIN visit_retries r ON r.event_id=c.event_id "
                                "WHERE c.farmer_id=? AND c.cycle_id=? AND c.visit_id=? AND c.event_type='prescription_approved' "
                                "AND r.status='pending' AND r.error=? ORDER BY c.received_at DESC LIMIT 1",
                                (ev["farmer_id"], ev["cycle_id"], ev["visit_id"], WAIT_FPO)).fetchone()
        if not r:
            return None
        at = self._when_farmer_said(said)
        with self.lock:
            self.db.execute("UPDATE visit_retries SET due_at=? WHERE event_id=? AND status='pending' AND error=?",
                            (at.isoformat(timespec="seconds"), r[0], WAIT_FPO))
            self.db.commit()
        self._update(r[0], next_try_at=at.isoformat(timespec="seconds"),
                     next_action=f"Products ready at the FPO: the advisory call goes at {at:%d %b %H:%M}, when the farmer "
                                 "said he will have them")
        return at

    def _not_procured(self, ev: dict, res, out: dict) -> str:
        """The farmer has not got the products yet: no advice now (it could not be used). Called again when he said he
        will have them; after procure_max such answers a person is asked to help (guardrails GR-09, GR-10)."""
        event_id = ev["event_id"]
        transcript = out.get("transcript") or []
        with self.lock:
            r = self.db.execute("SELECT procure_checks FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        checks = int((r[0] if r else 0) or 0) + 1
        self._update(event_id, call_id=res.provider_call_id or "", duration_s=int(res.duration_s or 0), procure_checks=checks,
                     acknowledged=str(out.get("acknowledged") or ""), summary=scrub(str(out.get("call_summary") or ""))[:1000],
                     transcript=json.dumps(transcript, ensure_ascii=False) if transcript else "")
        if checks >= self.procure_max:
            text = (f"Farmer still does not have the products after {checks} calls: please contact them to see what is "
                    "stopping them")
            self._safe_state(event_id, CallState.HUMAN_ESCALATION, "not_procured_after_checks")
            try:
                self.state_store.route_to_awaiting_human(event_id, escalation_kind="ops", reason=text[:200])
            except Exception:
                pass
            try:
                self._service._alert("advisory_not_procured", ev["farmer_id"], f"Advisory call: {text}")
            except Exception:
                pass
            self._update(event_id, next_try_at="")
            return self._finish(ev, "failed", ESCALATION, text)
        due = self._when_farmer_said(str(out.get("procure_date") or ""))
        self._queue(event_id, 1, due, PROCURE_CHECK)
        self._safe_state(event_id, CallState.CLARIFICATION_REQUIRED, "products_not_procured")
        self._safe_state(event_id, CallState.RETRY_SCHEDULED, f"procurement_follow_up: {due:%d %b %H:%M}",
                         pending_retry_at=due.isoformat(timespec="seconds"))
        self._update(event_id, status=WAITING, outcome=FOLLOW_UP, next_try_at=due.isoformat(timespec="seconds"),
                     next_action=f"Farmer has not got the products yet (check {checks} of {self.procure_max}): calling "
                                 f"again at {due:%d %b %H:%M} to read the advisory")
        return WAITING

    def _missing_data(self, ev: dict, attempt_no: int, reason: str, write_back: bool = True) -> str:
        """Data the call needs is missing but may still arrive. Checked again every 30 minutes until 4 hours after the
        event came in; then no observations means no acknowledgement call, and anything else goes to a person."""
        now = self._now()
        deadline = self._received(ev["event_id"]) + self.data_wait
        if now < deadline:
            due = min(now + timedelta(minutes=DATA_RECHECK_MIN), deadline)
            self._queue(ev["event_id"], attempt_no, due, DATA_WAIT)
            self._update(ev["event_id"], status=WAITING, outcome=UNRESOLVED, next_try_at=due.isoformat(timespec="seconds"),
                         next_action=f"Waiting: {reason}. Checking again at {due:%H:%M} (until {deadline:%H:%M})"[:300])
            return WAITING
        secs = self.data_wait.total_seconds()
        hours = f"{secs / 3600:g} hours" if secs >= 3600 else f"{round(secs / 60)} minutes"
        self._update(ev["event_id"], next_try_at="")
        self._safe_state(ev["event_id"], CallState.PROCESSING_FAILED, f"data_missing: {reason}"[:200])
        try:
            self.state_store.route_to_awaiting_human(ev["event_id"], escalation_kind="ops",
                                                     reason=f"Data still missing after {hours}: {reason}"[:200])
        except Exception:
            pass
        text = f"Data still missing after {hours}: {reason}. Please check it in Trust AI, then call from the Farmer Directory"
        try:                                           # the same alert as in Trust AI, on Agrythm Connect's alert list
            self._service._alert("visit_data_missing", ev["farmer_id"], f"{CALL_NAMES.get(ev['event_type'], 'Visit call')}: {text}")
        except Exception:
            pass
        return self._finish(ev, "failed", ESCALATION, text, write_back=write_back)

    def _plan_retry(self, ev: dict, attempt_no: int, status: AttemptStatus, out: dict, error: str = "") -> datetime | None:
        """The time of the next attempt, or None when none is due. Gate 0 rules (service._plan_retry): not picked up,
        busy, or heard but not confirmed -> 30 min, then 1 hour (3 attempts); a provider failure -> once after 30 min;
        a network drop -> 5 min without counting, twice; never after 22:00 or on another day. No retry once the farmer
        confirmed, reported a problem or asked for a time."""
        if str(out.get("farmer_issue") or "").strip() or str(out.get("callback_time") or "").strip():
            return None
        heard = str(out.get("acknowledged") or "").strip().lower() == "yes"
        if status is AttemptStatus.ANSWERED and heard:
            return None
        with self.lock:
            earlier = [r[0] for r in self.db.execute("SELECT error FROM visit_retries WHERE event_id=?",
                                                     (ev["event_id"],)).fetchall()]
        drops = sum(1 for e in earlier if e == NETWORK_DROP) + (1 if error == NETWORK_DROP else 0)
        counted = attempt_no - min(drops, MAX_FREE_RETRIES)
        if error == NETWORK_DROP and drops <= MAX_FREE_RETRIES:
            minutes = NETWORK_RETRY_MIN                     # cut off: ring again soon, the attempt does not count
        else:
            if error == NETWORK_DROP or status in (AttemptStatus.NO_ANSWER, AttemptStatus.BUSY, AttemptStatus.ANSWERED):
                gaps = RETRY_GAPS_MIN
            elif status is AttemptStatus.FAILED:
                gaps = FAILURE_RETRY_GAPS_MIN
            else:
                return None
            if counted >= self.max_attempts or counted > len(gaps):
                return None
            minutes = gaps[counted - 1]
        now = self._now()
        due = now + timedelta(minutes=minutes)
        if due.date() != now.date() or not self._in_hours(due):
            return None
        self._queue(ev["event_id"], attempt_no + 1, due, error)
        return due

    def _retry_later(self, ev: dict, attempt_no: int, due: datetime, outcome: str, error: str = "") -> str:
        """This attempt is saved; the next one waits in visit_retries. Trust AI hears the result after the last one."""
        self._update(ev["event_id"], status=RETRYING, outcome=validate_outcome(outcome) or UNRESOLVED,
                     next_try_at=due.isoformat(timespec="seconds"),
                     next_action=f"Not reached yet: trying again at {due:%H:%M} (attempt {attempt_no} done)",
                     **({"note": error[:120]} if error else {}))
        self._safe_state(ev["event_id"], CallState.RETRY_SCHEDULED, f"visit_retry_scheduled: due {due:%H:%M}",
                         pending_retry_at=due.isoformat(timespec="seconds"))
        return RETRYING

    def _retry_set(self, event_id: str, attempt_no: int, status: str, note: str = "") -> None:
        with self.lock:
            self.db.execute("UPDATE visit_retries SET status=?, note=? WHERE event_id=? AND attempt_no=?",
                            (status, note[:200], event_id, attempt_no))
            self.db.commit()

    def cancel(self, event_id: str, by: str = "", reason: str = "") -> str:
        """Takes a waiting visit or advisory call out of the queue: a retry still to come, or a call held until 05:00.
        A call on the phone is not stopped. Trust AI is told it was cancelled. ValueError when nothing is waiting."""
        ev = self._row(event_id)
        if not ev:
            raise KeyError(event_id)
        note = f"Cancelled by {by or 'the team'}" + (f": {reason}" if reason else "")
        with self.lock:
            n = self.db.execute("UPDATE visit_retries SET status='cancelled', note=? WHERE event_id=? AND status='pending'",
                                (note[:200], event_id)).rowcount
            self.db.commit()
        if not n:
            raise ValueError("this call is not waiting in the queue")
        self._safe_state(event_id, CallState.NO_ANSWER, f"cancelled: {note}"[:200], pending_retry_at="")
        self._update(event_id, next_try_at="")
        return self._finish(ev, "cancelled", UNRESOLVED, note)

    def cancel_all(self, by: str = "", reason: str = "") -> int:
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT DISTINCT event_id FROM visit_retries WHERE status='pending'")]
        count = 0
        for eid in ids:
            try:
                self.cancel(eid, by, reason)
                count += 1
            except (KeyError, ValueError):
                pass
        return count

    def run_due_retries(self, now: datetime | None = None) -> int:
        """Places the visit and advisory attempts whose time has come (retries, and first calls held until 05:00). Like
        Gate 0: one missed by more than 30 minutes is dropped, not placed late; the farmer is read and checked again
        first. Runs on every tick of the dashboard service. Returns how many calls were placed."""
        now = now or self._now()
        with self.lock:
            due = self.db.execute("SELECT event_id, attempt_no, due_at, error FROM visit_retries WHERE status='pending' "
                                  "AND due_at<=? ORDER BY due_at", (now.isoformat(timespec="seconds"),)).fetchall()
        placed = 0
        for event_id, attempt_no, due_at, kind in due:
            ev = self._row(event_id)
            if not ev:
                self._retry_set(event_id, attempt_no, "dropped", "call record not found")
                continue
            if kind in (DATA_WAIT, VISIT_DELAY, WAIT_FPO, PROCURE_CHECK, IN_WINDOW):   # a re-check for missing data, or the planned call: run the call again
                self._retry_set(event_id, attempt_no, "done", "data checked again")
                if self.process(event_id, attempt_no) not in (WAITING, "skipped", "failed"):
                    placed += 1
                continue
            if datetime.fromisoformat(due_at) < now - timedelta(minutes=GRACE_MINUTES):
                self._retry_set(event_id, attempt_no, "missed", f"not placed within {GRACE_MINUTES} min")
                self._safe_state(event_id, CallState.NO_ANSWER, "retry_missed_window")
                self._finish(ev, "no_answer", UNRESOLVED, f"Farmer not reached: the next try was not placed within "
                             f"{GRACE_MINUTES} min of its time")
                continue
            reason = "Calls suspended pending stop-call decision" if self.state_store.is_suspended(ev["farmer_id"]) else ""
            if not reason:
                try:
                    reason = self._why_not(ev, self._packet(ev))
                except Exception as exc:
                    reason = f"Could not read the farmer's details ({getattr(exc, 'safe_text', type(exc).__name__)})"
            if reason:
                self._retry_set(event_id, attempt_no, "dropped", reason)
                case = self.state_store.get_case(event_id) or {}
                self._safe_state(event_id, CallState.CLOSED if case.get("call_state") == CallState.SCHEDULED.value
                                 else CallState.NO_ANSWER, f"precheck_skipped: {reason}")
                self._finish(ev, "skipped", UNRESOLVED, reason)
                continue
            self._retry_set(event_id, attempt_no, "calling", now.isoformat(timespec="seconds"))
            status = self.process(event_id, attempt_no)
            self._retry_set(event_id, attempt_no, "done", status)
            placed += 1
        return placed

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
                "written_back", "updated_at", "source", "packet", "attempts", "next_try_at", "transcript")
        with self.lock:
            rows = self.db.execute(f"SELECT {', '.join(cols)} FROM visit_calls ORDER BY received_at DESC LIMIT ?", (limit,)).fetchall()
            dec_rows = self.db.execute(
                "SELECT decision_id, event_id, call_id, turn_no, idempotency_key, decision, allowed, blocked, "
                "farmer_utterance, proposed_reply, acknowledgement, reason, next_step, safe_reply, violations, created_at "
                "FROM advisory_decisions ORDER BY turn_no ASC, decision_id ASC"
            ).fetchall()
        sent: dict[str, str] = {}                        # event id -> how its written message went (email, whatsapp)
        try:
            with self._service.lock:
                for kind, ch in self._service.db.execute("SELECT kind, channel FROM dash_messages WHERE status='sent' "
                                                         "AND kind LIKE '%:%'"):
                    sent[kind.split(":", 1)[1]] = ch
        except Exception:
            pass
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
            item["message_sent"] = sent.get(item["event_id"], "")
            try:
                item["packet"] = json.loads(item["packet"]) if item["packet"] else None   # ACK-79: what the call was based on
            except ValueError:
                item["packet"] = None
            try:                                         # what was said on the call (real or simulated), for the dashboard
                item["transcript"] = json.loads(item["transcript"]) if item["transcript"] else []
            except ValueError:
                item["transcript"] = []
            out.append(item)
        return out

    def status(self) -> dict:
        return {"webhook": bool(self.secret), "trust_ai": repr(self.trust_ai) if self.trust_ai else "",
                "calls": getattr(self.dialler, "mode", ""), "note": self.note, "test_mode": bool(self.test_phone),
                "checked_at": datetime.now().isoformat(timespec="seconds")}
