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

A call that was on the phone when the server restarted is looked up at Sarvam afterwards and finished from its record; the
farmer is never rung again for it (recover_interrupted, 20 Dec 2026).

Not built yet: the requested-time callback for visit calls (not wanted for the acknowledgement call) and calls 02 to 04.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
import uuid
from dataclasses import replace
from types import SimpleNamespace
from .script import format_now
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time as dtime, timedelta

from .adapters.dialers import MockVisitDialler, ScenarioVisitDialler, make_visit_dialler
from .adapters.sarvam_campaign import scrub
from .adapters.weather_store import StoredWeather
from .weather_said import weather_given
from .adapters.trust_ai_http import make_trust_ai, prescription_text  # noqa: F401 (prescription_text re-exported)
from .advisory_guardrail import evaluate_advisory_reply
from .call_openings import call_opening
from .products import called, for_call, product_name, spoken_steps, with_full_names
from . import product_script
from .message_words import local
from . import one_way as ow
from .call_script import Script, ScriptError, blanks, goodbye, text_language, translate_advice, write_script
def _farmer_time(out: dict) -> str:
    """When to call the farmer back about the products: when he said he will have them, as before, unless that is only a
    date and an agreed call-back time has a clock time: a date alone loses to a time (Ganesh, 13 Dec 2026: procure_date
    '2026-12-13' and callback_time '2026-12-13 20:27' ("call me at 8:27", read back to him) -> 20:27, not next morning)."""
    said = [str(out.get(k) or "").strip() for k in ("procure_date", "callback_time")]
    timed = [t for t in said if re.search(r"\d{1,2}:\d{2}|\bin\s+\d+\s*(?:min|hour|hr)", t, re.I)]
    return (timed or [t for t in said if t] or [""])[0]


_AMOUNT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:kg|g|gm|grams?|ml|litres?|liters?|l|ಗ್ರಾಂ|ಮಿಲಿ|ಲೀಟರ್|ಕೆಜಿ|ग्राम|मिली|लीटर|किलो|గ్రాము|మిల్లీ|లీటర)",
                     re.I)


def _amount_not_approved(transcript: list, approved: str) -> str:
    """An amount the agent said ('5 g') whose number is nowhere in the approved advice; '' when there is none. Advice in
    plain words has no product steps, and checking it as a prescription called every good call 'no approved prescription'
    (field test, 18 Dec 2026)."""
    known = {"1", *re.findall(r"\d+(?:\.\d+)?", approved or "")}       # '2.5 g per litre' may be said '1 litre: 2.5 g'
    for turn in transcript or []:
        if isinstance(turn, dict) and str(turn.get("speaker") or "").strip().lower() in ("agent", "bot", "assistant", "sarvam"):
            for m in _AMOUNT.finditer(str(turn.get("text") or "")):
                if m.group(1) not in known:
                    return m.group(0)
    return ""


def _spoken_advice(text: str) -> str:
    """An approved advice as plain sentences: 'Advice: drain the water' -> 'drain the water'; product steps
    '1. Mancozeb 75% WP; 2.5 g per litre; spray; today evening.' -> 'Use Mancozeb 75% WP, 2.5 g per litre, spray, today
    evening.' (field test, 18 Dec 2026: numbered steps were skipped)."""
    t = re.sub(r"^\s*Advice:\s*", "", str(text or "").strip())
    steps = [m.strip() for m in re.split(r"(?:^|\s)\d{1,2}\.\s+", t) if m.strip()]
    if len(steps) > 1 or re.match(r"^\s*1\.\s", t):
        out = []
        for st in steps:
            st, *more = spoken_steps(st)                 # the mixing order and the note come after the last product
            st = st.rstrip(".").replace("; ", ", ")
            if st:
                out.append(f"Use {st}.")
            for also in more:
                also = also.removeprefix("Also:").strip()
                also = also[:1].upper() + also[1:]
                out.append(also if also.endswith(".") else also + ".")
        return " ".join(out)
    return t


HUNG_UP = "picked up, but the call ended before the message was heard"


def _not_reached_why(res) -> str:
    """The provider's reason a call was not reached, in plain words, for the dashboard (field test, 18 Dec 2026)."""
    if str(res.error or "") == NETWORK_DROP:
        return "call dropped"
    if str(res.error or "") == "outcome_not_reported_in_time":
        return "no result from the provider in time"
    if res.status is AttemptStatus.ANSWERED:                 # picked up, then cut before the message was heard
        return HUNG_UP
    return {AttemptStatus.NO_ANSWER: "no answer", AttemptStatus.BUSY: "line busy",
            AttemptStatus.FAILED: "call failed" + (f" ({res.error})" if res.error else "")}.get(res.status, "not reached")


DAY_STARTS = dtime(6, 0)        # a call window that opens before this is open at night
NEXT_MORNING = dtime(8, 0)      # "tomorrow morning" for a time already past, whatever the call hours (13 Dec 2026)
from .call_packet import (RECENT_CALLS, RECOMMENDATION, SPRAY_CHECK, CallPacket, RecentCall, can_wait, check as check_packet,
                          from_profile, from_trust_ai, visit_max_age_days, with_event)
from .call_states import CallStateStore, migrate_call_states
from .contracts import AttemptStatus, CallOutcome, CallState, Language
from .db import migrate_call_outcomes, table_columns, validate_outcome
from .messages import (KIND_ADVISORY, KIND_FPO_READY, KIND_VISIT, KIND_VISIT_SUMMARY, MISSED_OF,
                       build_trust_ai_email, trust_ai_whatsapp_values)

CALL_TYPE = "visit_acknowledgement"
PRESCRIPTION = "prescription"
FPO_READY = "fpo_ready"
EVENT_CALLS = {"visit_completed": CALL_TYPE, "prescription_approved": PRESCRIPTION,   # Trust AI event -> call_type
               "bill_ready": FPO_READY,                                           # ACK-118: the FPO has the products ready
               "spray_check": SPRAY_CHECK}                                       # planned by Agrythm Connect (GR-11)
# events Agrythm Connect makes itself: never accepted from Trust AI, never written back to it
INTERNAL_EVENTS = {"spray_check"}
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
# the visit call that was not needed because the advisory came first: not a call, so Call Logs leave it out (user, 9 Dec 2026)
ADVISORY_FIRST = "No call: the advisory was approved before this call was due, so the advisory call tells the farmer instead"
PLAN_FROM, PLAN_TO = dtime(8, 0), dtime(20, 0)   # the default (user, 9 Dec 2026); GATE0_CALL_WINDOW="HH:MM-HH:MM" changes it
# A call may be PLACED up to and including PLAN_TO (20:00 exactly is allowed) and then runs to its natural end, even past
# 20:00: the window limits when we dial, not how long the farmer talks (user, 9 Dec 2026).


def call_window(text) -> tuple:
    """GATE0_CALL_WINDOW, e.g. "08:00-20:00": when planned visit, FPO and advisory calls may go. Bad or missing: default."""
    try:
        a, b = (dtime.fromisoformat(x.strip()) for x in str(text or "").split("-", 1))
        return (a, b) if a < b else (PLAN_FROM, PLAN_TO)
    except ValueError:
        return PLAN_FROM, PLAN_TO
VISIT_DELAY = "planned_visit_call"   # visit_retries.error of the planned first call
CALL_NAMES = {"visit_completed": "Observation call", "prescription_approved": "Advisory call",
              "bill_ready": "FPO products-ready call", "spray_check": "After-spray check call",
              "inbound_call": "Incoming call"}
# ACK-114 (user, 10 Dec 2026): the farmer rings the Agrythm Connect number. The advisory agent answers every incoming
# call (SARVAM_INBOUND_ADVISORY=on, once the line is moved to it). A farmer whose advisory was called in the last
# INBOUND_DAYS days (missed, waiting for a retry, or finished) hears the newest approved advisory first, with the
# same understanding check; then today's weather is offered. Anything outside our limits is escalated to a person.
INBOUND = "inbound"                     # the agent's call_type on the incoming line
INBOUND_EVENT = "inbound_call"          # visit_calls.event_type of an incoming call about the advisory (IN-...)
INBOUND_DAYS = 7
LINE_VARS = ("farmer_name", "agronomist_name", "crop_name", "village_name", "prescription_text", "observations_text",
             "call_topic", "call_ref")  # the advisory columns of the incoming line's roster (blank: no advisory)
# ACK-118 (agreed 8 Dec 2026): an approved advisory first waits for the FPO until the next morning (FPO_WAIT, setting
# GATE0_ADVISORY_FPO_WAIT: "morning", a number of hours, or 0). The FPO's "Products ready" (bill_ready) calls the farmer
# with the bill; the time he gives to collect moves the advisory call to then. The advisory call always asks first
# whether the farmer has the products (guardrails GR-07 to GR-10): no -> called again when he says he will have them
# (next morning if he gives no time); after PROCURE_MAX_CHECKS "not yet" a person is asked to help.
# ACK-83 (user, 9 Dec 2026): the FPO may never press Products ready, so the advisory waits a fixed 12 hours after the
# approval, then Agrythm Connect calls the farmer itself (a time outside the call window moves to its next start, so in
# practice the next morning at 09:00). 12, not 24 (user, 9 Dec 2026): the wait is only the FPO's chance to go first.
FPO_WAIT_HOURS = "t+1"
# T+1 / T+2 (MoM 13 Dec 2026, confirmed by the user 15 Dec): T is the day the advisory is approved in the agronomist's
# hours, 06:00-18:00 (approved after 18:00: T is the next day). The FPO has until 21:00 on T+1 to upload the bill, with
# a reminder email every 3 hours in working hours and no extension. A bill in time: the farmer is called at once. No bill
# by then: Agrythm Connect calls the farmer at 08:00 on T+2 to check whether he got the products.
T_DAY_ENDS = dtime(18, 0)
FPO_BILL_BY = dtime(21, 0)
T2_CHECK_AT = dtime(8, 0)
FPO_REMIND_EVERY = timedelta(hours=3)
FPO_REMIND_HOURS = (dtime(6, 0), dtime(21, 0))
WAIT_FPO = "waiting_for_fpo"            # visit_retries.error of the advisory's wait for the FPO
PROCURE_CHECK = "procurement_follow_up" # visit_retries.error of the next advisory call after "not yet"
IN_WINDOW = "planned_in_window"         # visit_retries.error of a call moved into the call window
PROCURE_MAX_CHECKS = 3
# A farmer who asks to be called back ("call me in 10 minutes", "at 4 pm") is called again then by Agrythm Connect, not
# left for a person (user, 9 Dec 2026: calls only). At most CALLBACK_MAX such calls per event; then Follow-up Required.
FARMER_CALLBACK = "farmer_callback"     # visit_retries.error of a call back the farmer asked for
CALLBACK_MAX = 2
_IN_TIME = re.compile(r"\b(?:in|after)?\s*(\d{1,3})\s*(min|minute|minutes|mins|hour|hours|hr|hrs)\b", re.I)
# After an advisory the farmer understood, Agrythm Connect calls him to ask whether he sprayed and how the crop looks: 6
# hours after the time he said, or after the advisory call when he said none (user, 23 Dec 2026; a setting. Before, GR-11:
# always the next morning). The agent never names the hour of that call.
CHECK_AFTER_MIN = 360
SHORT_CHECK = timedelta(hours=1)           # a shorter wait does not go to the next morning when he names no clock time
BATCH = "batch"                          # visit_calls.waited: sent with others by 'Call all' (23 Dec 2026)
EVENING = "evening_call_planned"         # visit_retries.error: held for the one call at the set time (17 Dec 2026)
WEATHER_FROM_VERSION = 25                # the advisory agent has the weather variables from this version on
BUY_AT_FPO = "If you do not have these products yet, you can buy them from your FPO."   # product advice, evening call
INTERRUPTED = timedelta(minutes=10)      # still 'calling' after this long, and not by this process: lost to a restart
EVENING_WORKERS = 4                      # calls ringing at the same time: what Sarvam's basic plan allows (user, 23 Dec 2026: the most
                                         # available; before: 2). GATE0_CALL_LINES changes it, for example on a bigger plan
SPRAY_WAIT = "spray_check_planned"     # visit_retries.error of the planned after-spray check call
CHECK_HOLD = timedelta(minutes=2)       # a check call waits this long for a newer advisory call to finish, then looks again
FOLLOW_ROUNDS = 3                      # "did you do it?" at most this many times: the first call and two more (user, 23 Dec 2026)
FOLLOW_MAX_DAYS = 60                   # a day further away than this was misheard
SPRAYED = {"yes": (COMPLETED, "Farmer sprayed as advised and reported no problem"),
           "no": (FOLLOW_UP, "Farmer has not sprayed yet: check with him when he will")}
# ACK-89: why a farmer has not sprayed (anything else is saved as "other"). Only "did_not_understand" notifies a person
# (user, 10 Dec 2026); the others are recorded, with no automatic follow-up call.
BARRIERS = ("input_unavailable", "labour", "weather", "money", "did_not_understand", "other")
# deviation: only a higher dose or another product mixed in (escalated); spray_notes: smaller differences, recorded only
# (user, 10 Dec 2026: do not escalate every small detail)
SPRAY_FIELDS = ("planned_spray_at", "spray_time", "deviation", "spray_notes", "barrier")


def _said_day(text, today: date) -> date | None:
    """The day the farmer plans to do it ('2026-12-25 17:00', 'tomorrow evening'); None when none was said, or it cannot be right."""
    t = str(text or "").strip().lower()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    try:
        day = (date(*map(int, m.groups())) if m else today + timedelta(days=2) if "day after tomorrow" in t
               else today + timedelta(days=1) if "tomorrow" in t else today if "today" in t or "tonight" in t else None)
    except ValueError:
        return None
    return day if day and today <= day <= today + timedelta(days=FOLLOW_MAX_DAYS) else None


def _said_at(text, today: date) -> dtime | None:
    """The clock time in it ('2026-12-25 17:00'); None when he only gave a day (midnight counts as no time)."""
    m = re.search(r"\d{4}-\d{2}-\d{2}[ T](\d{1,2}):(\d{2})", str(text or ""))
    if not m or _said_day(text, today) is None or int(m[1]) > 23 or int(m[2]) > 59:
        return None
    return dtime(int(m[1]), int(m[2])) if int(m[1]) or int(m[2]) else None


def barrier_of(out: dict) -> str:
    b = str(out.get("barrier") or "").strip().lower().replace(" ", "_")
    return b if b in BARRIERS else ("other" if b else "")
IDENTITY_CHECK_CALLS = 2  # "Am I speaking with ..." on the first 2 answered calls only (user, 20 Dec 2026; was 3)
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
-- ACK-91 escalated advisory cases: exact farmer question, call & transcript refs, plot context, owner & alert state
CREATE TABLE IF NOT EXISTS advisory_escalations(
  escalation_id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT NOT NULL,
  event_id TEXT NOT NULL,
  decision_id INT,
  idempotency_key TEXT NOT NULL,
  guardrail_decision TEXT NOT NULL,
  rule_ids TEXT,
  reason TEXT NOT NULL,
  farmer_question TEXT NOT NULL,
  call_id TEXT,
  transcript_ref TEXT,
  farmer_id TEXT NOT NULL,
  field_id TEXT,
  farm_context TEXT,
  assigned_owner TEXT,
  assigned_role TEXT,
  alert_sent INT DEFAULT 0,
  email_status TEXT DEFAULT '',
  post_call_audit INT DEFAULT 0,
  created_at TEXT NOT NULL,
  UNIQUE(event_id, idempotency_key));
"""


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, header: str) -> bool:
    return bool(secret) and bool(header) and hmac.compare_digest(sign(secret, body), header.strip())


# ACK-83 (user, 9 Dec 2026): after the steps the agent asks whether the farmer understood; if not, it explains once more
# in simpler words and asks again. No repeat-back of the plan. The agent's output variable understood says which.
UNDERSTOOD = {
    "yes": (COMPLETED, "Advisory understood"),               # the after-spray call is added only when planned
    "after_repeat": (COMPLETED, "Advisory understood after one more explanation"),
    "no": (FOLLOW_UP, "Farmer did not understand the advisory: the agronomist to explain it"),
}
HEARD = ("yes", "after_repeat")     # the doses were explained, also to a farmer who still has to buy (23 Dec 2026)
UNDERSTOOD_LABEL = {"yes": "Understood", "after_repeat": "Understood after one repeat", "no": "Not understood"}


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
    if call_type == INBOUND:                               # ACK-114: the farmer rang us
        understood = str(out.get("understood") or "").strip().lower()
        if str(out.get("procured") or "").strip().lower() == "no" and understood not in HEARD:
            return FOLLOW_UP, "Farmer does not have the products yet: the advisory is read when he has them"
        if understood in UNDERSTOOD:
            return UNDERSTOOD[understood]
        return COMPLETED, "Farmer called the line: answered within his advisory"
    sprayed = str(out.get("sprayed") or "").strip().lower()
    if call_type == SPRAY_CHECK:
        deviation = str(out.get("deviation") or "").strip()
        if sprayed == "yes" and deviation:                 # ACK-89: dose, tank mix or method not as advised
            return ESCALATION, "Farmer sprayed differently from the advisory: agronomist to review"
        if sprayed == "no":
            barrier = barrier_of(out)
            if barrier:
                return FOLLOW_UP, f"Farmer has not sprayed yet (reason: {barrier.replace('_', ' ')})"
        return SPRAYED.get(sprayed, (FOLLOW_UP, "Not clear whether the farmer sprayed: call again or contact them"))
    understood = str(out.get("understood") or "").strip().lower()
    if call_type == PRESCRIPTION and understood in UNDERSTOOD:   # ACK-83: did the farmer understand the advisory?
        return UNDERSTOOD[understood]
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
        self.fpo_wait = str(e.get("GATE0_ADVISORY_FPO_WAIT") or FPO_WAIT_HOURS).strip().lower()
        self.plan_from, self.plan_to = call_window(e.get("GATE0_CALL_WINDOW"))   # 08:00-20:00 unless set (user, 9 Dec 2026)
        try:
            self.procure_max = max(1, int(str(e.get("GATE0_PROCURE_MAX_CHECKS") or PROCURE_MAX_CHECKS).strip()))
        except ValueError:
            self.procure_max = PROCURE_MAX_CHECKS
        # the observations are spoken only once the Sarvam visit agent declares observations_text (it refuses others)
        self.send_observations = str(e.get("SARVAM_VISIT_OBSERVATIONS") or "").strip().lower() in ("1", "on", "true", "yes")
        # the observation call read point by point from a script (call_script.py, 20 Dec 2026). On only once the Sarvam agent
        # declares call_script and call_goodbye: it refuses a call with a variable it does not know
        self.call_scripts = str(e.get("SARVAM_CALL_SCRIPT") or "").strip().lower() in ("1", "on", "true", "yes")
        self.write_script = lambda notes, **kw: write_script(notes, env=e, **kw)
        # the written message in the farmer's language (user, 24 Dec 2026), made while the phone rings: nobody waits for it
        self.translate = lambda text, **kw: translate_advice(text, env=e, **kw)
        self.product_words = lambda items, notes, lang: product_script.write(items, notes, language=lang, env=e)
        self._words, self._words_pool = {}, ThreadPoolExecutor(max_workers=8, thread_name_prefix="message-words")
        # ask 'am I speaking with ...' only on a farmer's first calls (user, 8 Dec 2026): after this many answered calls
        # of any kind the call opens with 'do you have a few minutes to talk about ...'. Sent to the Sarvam agent only
        # once it declares identity_check and call_topic (SARVAM_VISIT_IDENTITY=on); simulated calls always get them.
        try:
            self.identity_calls = max(0, int(str(e.get("GATE0_IDENTITY_CHECK_CALLS") or IDENTITY_CHECK_CALLS).strip()))
        except ValueError:
            self.identity_calls = IDENTITY_CHECK_CALLS
        self.send_identity = str(e.get("SARVAM_VISIT_IDENTITY") or "").strip().lower() in ("1", "on", "true", "yes")
        # weather during the call (user, 10 Dec 2026): the agent asks GET /api/agent/weather with the call's reference.
        # The reference is sent only once the Sarvam agent declares call_ref (SARVAM_VISIT_WEATHER_TOOL=on); the endpoint
        # answers only with GATE0_AGENT_TOOL_TOKEN.
        try:                                                # agents older than 25 do not know the weather variables: Sarvam
            self.send_weather = int(str(e.get("SARVAM_VISIT_APP_VERSION") or 0).strip()) >= WEATHER_FROM_VERSION   # would refuse the call
        except ValueError:
            self.send_weather = False
        self.send_call_ref = str(e.get("SARVAM_VISIT_WEATHER_TOOL") or "").strip().lower() in ("1", "on", "true", "yes")
        # custom advisories: the agent asks when he will do it, and later whether he did. Only an agent that knows this
        # (it declares ask_when) may get such a call: SARVAM_VISIT_FOLLOWUP=on
        self.send_follow_up = str(e.get("SARVAM_VISIT_FOLLOWUP") or "").strip().lower() in ("1", "on", "true", "yes")
        self.sheet = None                                   # the agronomist's Google Sheet: the answers go there (follow_sheet.py)
        self.tool_token = (e.get("GATE0_AGENT_TOOL_TOKEN") or "").strip()
        # ACK-114: the incoming line is answered by the advisory agent (set once the line is moved to it)
        self.inbound_line = str(e.get("SARVAM_INBOUND_ADVISORY") or "").strip().lower() in ("1", "on", "true", "yes")
        if self.inbound_line:
            service.advisory_line = self                   # the service asks it for each caller's advisory
        self.max_attempts = getattr(getattr(service, "settings", None), "max_attempts", MAX_ATTEMPTS)
        # changed on the Settings page (app_settings.py): "visits" or "advisory" in calls_off / messages_off
        self.retry_gaps, self.calls_off, self.messages_off = RETRY_GAPS_MIN, set(), set()
        self.env_retry_gaps: tuple[int, ...] | None = (
            (3, 3) if str(e.get("GATE0_TEST_RETRY_3M") or "").strip().lower() in ("1", "on", "true", "yes") else None
        )
        self.failure_retry_gaps: tuple[int, ...] = (3,) if self.env_retry_gaps == (3, 3) else FAILURE_RETRY_GAPS_MIN
        if self.env_retry_gaps is not None:
            self.retry_gaps = self.env_retry_gaps
        self.bypass_window: bool = False
        self.fpo_delay: timedelta | None = None
        # every visit and advisory call at one time of day, one call per farmer with all their plots (17 Dec 2026)
        try:
            self.evening_at = dtime.fromisoformat(str(e.get("GATE0_EVENING_CALL_AT") or "").strip()) \
                if (e.get("GATE0_EVENING_CALL_AT") or "").strip() else None
        except ValueError:
            self.evening_at = None
        try:
            self.call_lines = max(1, int(str(e.get("GATE0_CALL_LINES") or EVENING_WORKERS).strip()))
        except ValueError:
            self.call_lines = EVENING_WORKERS
        self._on_phone: set[str] = set()       # calls this process is placing now
        self._found: dict[str, object] = {}    # a call found again at Sarvam after a restart -> its result
        self._merged: dict[str, list] = {}     # the lead call's event -> [(event_id, packet)] told in the same call
        raw_spray = str(e.get("GATE0_SPRAY_DELAY_MIN") or CHECK_AFTER_MIN).strip().lower()
        self.check_from_call = False           # Testing mode: without a clock time the wait counts from the advisory call, whatever day he says
        if raw_spray in ("morning", "next_day", "-1"):
            self.spray_delay: timedelta | None = None
        else:
            try:
                sp_min = max(0, int(float(raw_spray)))
                self.spray_delay = timedelta(minutes=sp_min)
            except ValueError:
                self.spray_delay = None
        if hasattr(service, "tick_jobs"):                  # visit retries run on the dashboard service's tick
            service.tick_jobs.append(self.run_due_retries)
            service.tick_jobs.append(self.run_fpo_reminders)
            service.tick_jobs.append(self.push_sheet)
        self.background = background
        with self.lock:
            self.db.executescript(_SCHEMA)
            have = table_columns(self.db, "visit_calls")
            for col in ("source TEXT", "packet TEXT", "attempts INT", "next_try_at TEXT", "occurred_at TEXT",
                        "details TEXT", "procure_checks INT", "waited TEXT", "understood TEXT", "callbacks INT", "spray TEXT",
                        "fpo_deadline TEXT", "fpo_reminders INT", "fpo_reminded_at TEXT",
                        "weather TEXT", "script TEXT", "simulated INT", "one_way INT", "about TEXT", "sheet TEXT"):
                if col.split()[0] not in have:             # source: where the event came from; the rest: ACK-79
                    self.db.execute(f"ALTER TABLE visit_calls ADD COLUMN {col}")
            self.db.execute("UPDATE visit_calls SET simulated=1 WHERE simulated IS NULL AND (call_id LIKE ? OR call_id LIKE ?)",
                            ("mock-%", "SIM-%"))             # calls from before they were marked (20 Dec 2026)
            self.db.commit()
            migrate_call_outcomes(self.db)
            self.state_store = getattr(service, "state_store", None) or CallStateStore(self.db, self.lock, now_fn=self._now)
            migrate_call_states(self.db, now=self._now())
        if getattr(service, "app_settings", None) is not None:
            service.app_settings.bind_visits(self)

    # -- real and simulated calls are kept apart (user, 20 Dec 2026) ------------------------------------------------------
    def _sim(self) -> int:
        """1 while the Real / Simulated switch is on Simulated. A call is marked with it when it comes in. What was told in a
        simulated call was never told to the farmer, so it never stands in the way of a real one, and the other way round."""
        return int(bool(getattr(self.dialler, "simulate", False)))

    @property
    def one_way_ready(self) -> bool:
        """One-way calls need their own agent (SARVAM_ONE_WAY_APP_ID and _VERSIONS), unless calls are only simulated here."""
        real = getattr(self.dialler, "real", self.dialler)
        return not getattr(real, "live", False) or bool(getattr(real, "one_way_version", 0))

    def drop_simulated(self, by: str = "") -> int:
        """Back to Real: every simulated call still to come is cancelled, so none of them rings a farmer."""
        with self.lock:
            ids = [r[0] for r in self.db.execute(
                "SELECT DISTINCT r.event_id FROM visit_retries r JOIN visit_calls c ON c.event_id=r.event_id "
                "WHERE c.simulated=1 AND r.status IN ('pending','paused')").fetchall()]
        n = 0
        for eid in ids:
            try:
                self.cancel(eid, by, "calls were switched back to real")
                n += 1
            except (KeyError, ValueError):
                pass
        return n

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
        if etype in INTERNAL_EVENTS or (etype not in EVENT_CALLS and etype not in STORED_ONLY):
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
        if etype == "prescription_approved":                 # the version, to tell the same advisory sent again from a changed one
            details = json.dumps({"version": str(ev.get("prescription_version") or "").strip()[:20]})
        with self.lock:                                      # looked up and added in one go: two at the same moment make one call
            same = self._already_called_for(etype, fields, details)
            if same:
                return 200, {"status": "duplicate", "event_id": fields["event_id"], "duplicate_of": same}
            new = self.db.execute(
                "INSERT OR IGNORE INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, agronomist, "
                "status, call_state, updated_at, source, occurred_at, details, simulated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (fields["event_id"], now, etype, fields["farmer_id"], fields["cycle_id"], fields["visit_id"],
                 fields["agronomist_name"], "received", CallState.SCHEDULED.value, now, "trust_ai",
                 fields["occurred_at"], details, self._sim())).rowcount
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
        at = self._batch_time(ev.get("call_at")) if etype in ("prescription_approved", "visit_completed") else None
        if at is not None:                                   # one of many sent together: kept in the database until its time
            self._queue(fields["event_id"], 1, at, EVENING)
            self._update(fields["event_id"], status=WAITING, outcome=UNRESOLVED, next_try_at=at.isoformat(timespec="seconds"),
                         waited=BATCH, next_action=f"Calling from {at:%d %b %H:%M} with the others, {self.call_lines} at a time")
            return 202, {"status": "accepted", "event_id": fields["event_id"]}
        if self.background:
            threading.Thread(target=self.process, args=(fields["event_id"],), daemon=True).start()
        else:
            self.process(fields["event_id"])
        return 202, {"status": "accepted", "event_id": fields["event_id"]}

    def _batch_time(self, call_at) -> datetime | None:
        """When advisories approved together are called ('Call all', user, 23 Dec 2026): the same moment for all, so that the plots of
        one farmer are told in one call. A real call outside the calling hours waits for them."""
        try:
            at = datetime.fromisoformat(str(call_at or ""))
        except ValueError:
            return None
        if at.tzinfo is None:
            return None
        now = self._now()
        at = min(max(at.astimezone(now.tzinfo), now), now + timedelta(minutes=15))
        return at if self._sim() else self._window_fit(at)

    def _already_called_for(self, etype: str, fields: dict, details: str) -> str:
        """The call that already covers this event, or '' (user, 19 Dec 2026: pressing twice must not ring twice).
        - A visit: one observation call per farmer, crop cycle and day, whether still to come, ringing or answered.
        - An advisory: one call while it is still to come (it reads the newest approved text when it rings), and one per
          version once it rang. A changed advisory is a new call.
        A call that never reached the farmer (not answered, failed, skipped, cancelled) does not stand in the way.
        The caller holds the lock."""
        if etype not in ("visit_completed", "prescription_approved"):
            return ""
        day = fields["occurred_at"][:10] or self._now().date().isoformat()
        for eid, ref, at, status, was, text in self.db.execute(
                "SELECT event_id, visit_id, COALESCE(NULLIF(occurred_at, ''), received_at), status, details, next_action FROM visit_calls "
                "WHERE farmer_id=? AND cycle_id=? AND event_type=? AND event_id<>? AND COALESCE(simulated, 0)=? ORDER BY received_at DESC",
                (fields["farmer_id"], fields["cycle_id"], etype, fields["event_id"], self._sim())).fetchall():
            to_come = status in ("received", WAITING, RETRYING)
            if etype == "visit_completed":
                told = status in ("calling", "completed") or (status == "skipped" and (text or "").startswith(ADVISORY_FIRST))
                if (ref == fields["visit_id"] or (at or "")[:10] == day) and (to_come or told):
                    if to_come and fields["visit_id"] and ref != fields["visit_id"]:    # written down again: the call tells the newest
                        self.db.execute("UPDATE visit_calls SET visit_id=? WHERE event_id=?", (fields["visit_id"], eid))
                        self.db.commit()
                    return eid
            elif ref == fields["visit_id"]:
                if to_come or (status in ("calling", "completed") and was == details and json.loads(details)["version"]):
                    return eid
        return ""

    # -- placed by hand from the Farmer Directory ----------------------------------------------------------------------
    def last_completed(self, farmer_id: str, call_type: str, ref_id: str) -> str:
        """When a call of this kind was last completed for this visit (or prescription) of the farmer; "" if never."""
        etype = {v: k for k, v in EVENT_CALLS.items()}[call_type]
        with self.lock:
            r = self.db.execute("SELECT MAX(updated_at) FROM visit_calls WHERE farmer_id=? AND event_type=? AND visit_id=? "
                                "AND status='completed' AND COALESCE(simulated, 0)=?", (farmer_id, etype, ref_id, self._sim())).fetchone()
        return (r[0] or "") if r else ""

    def place_by_hand(self, farmer_id: str, call_type: str, cycle_id: str, ref_id: str, agronomist: str = "",
                      again: bool = False) -> dict:
        """One visit acknowledgement (ref_id: the visit) or prescription call (ref_id: the prescription), placed from the
        dashboard. Refused (ValueError) when the same call is already done for that visit or prescription, unless again."""
        if call_type not in EVENT_CALLS.values() or call_type == SPRAY_CHECK:
            raise ValueError("call type must be visit_acknowledgement or prescription")
        if not (farmer_id and cycle_id and ref_id):
            raise ValueError("no visit to acknowledge" if call_type == CALL_TYPE else "no prescription to read out")
        if not again and self.last_completed(farmer_id, call_type, ref_id):
            raise ValueError("this call is already done; confirm to call again")
        with self.lock:
            busy = self.db.execute("SELECT 1 FROM visit_calls WHERE farmer_id=? AND status IN ('received','calling','waiting','retrying') "
                                   "AND COALESCE(simulated, 0)=?", (farmer_id, self._sim())).fetchone()
            if busy:
                raise ValueError("a call to this farmer is already in progress")
            etype = {v: k for k, v in EVENT_CALLS.items()}[call_type]
            # no calling-hours check: a call placed by hand can be made at any time, as for the weather call (team, 15 Nov)
            event_id = "AC-" + uuid.uuid4().hex[:12].upper()        # AC: placed from Agrythm Connect, not sent by Trust AI
            now = self._now().isoformat(timespec="seconds")
            self.db.execute("INSERT INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, agronomist, "
                            "status, note, updated_at, simulated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (event_id, now, etype, farmer_id, cycle_id, ref_id, agronomist[:80], "received", "placed by hand", now, self._sim()))
            self.db.commit()
        if self.background:
            threading.Thread(target=self.process, args=(event_id,), daemon=True).start()
        else:
            self.process(event_id)
        return {"started": True, "event_id": event_id, "call_type": call_type}

    # -- the call -----------------------------------------------------------------------------------------------------
    @staticmethod
    def _opening_kind(call_type: str, packet: CallPacket) -> str:
        """A follow-up of advice that is not a spray (harvest, water, drip) must not open with "how the spraying went"."""
        if call_type != SPRAY_CHECK:
            return RECOMMENDATION if packet.recommends else call_type
        text = packet.prescription_text.lower()
        other = packet.advisory_kind == "custom" or re.search(r"\bdrip|fertigation|drench", text)
        return PRESCRIPTION if other and "spray" not in text else SPRAY_CHECK

    def _was_one_way(self, event_id: str) -> bool:
        with self.lock:
            r = self.db.execute("SELECT one_way FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        return bool(r and r[0])

    def _was_simulated(self, event_id: str) -> bool:
        with self.lock:
            r = self.db.execute("SELECT simulated FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        return bool(r and r[0])

    def _weather_told(self, event_id: str, transcript) -> str:
        """The weather the agent told on this call, as JSON; "" when it told none (user, 18 Dec 2026). Never raises."""
        try:
            turns = json.loads(transcript) if isinstance(transcript, str) and transcript else transcript
            if not weather_given(turns):
                return ""
            _, w = self._todays_weather(self._packet(self._row(event_id)))      # saved today already: the same figures
            return json.dumps({"temp_min": w.temp_min_c, "temp_max": w.temp_max_c, "wind": w.wind_kmh, "rain": w.rain_chance_pct,
                               "humidity": w.humidity_pct, "source": w.source}) if w else ""
        except Exception:
            return ""

    def _update(self, event_id: str, **cols) -> None:
        if "transcript" in cols:                           # what was said and the weather told always go together
            cols["weather"] = self._weather_told(event_id, cols["transcript"])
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
            if self._was_simulated(event_id) and not self._sim():      # switched back to Real in between: it must not ring
                self._safe_state(event_id, CallState.CLOSED, "cancelled: calls were switched back to real")
                return self._finish(ev, "cancelled", UNRESOLVED, "Simulated call: calls were switched back to real")
            demo = packet.is_demo                           # a demo (test) farmer is never really called: simulated result
            resumed = self._found.pop(event_id, None)       # it rang already, before a restart: only its result is still to come
            by_hand = resumed is not None or (ev["event_id"].startswith("AC-") and attempt_no == 1)   # the Call button: any time (team, 15 Nov)
            if (self.evening_at and attempt_no == 1 and not by_hand and not self._waited(event_id)
                    and EVENT_CALLS.get(ev["event_type"]) in (CALL_TYPE, PRESCRIPTION, FPO_READY)):
                at = self._evening_time(self._now())                  # held: one call per farmer at the set time
                self._queue(event_id, 1, at, EVENING)
                self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=at.isoformat(timespec="seconds"),
                             waited="evening", next_action=f"Calling at {at:%d %b %H:%M}: the day's observations, advisory and "
                                                           "products, every plot of the farmer, in one call")
                return WAITING
            evening = self._waited_how(event_id) == "evening"
            if EVENT_CALLS.get(ev["event_type"]) == CALL_TYPE and attempt_no == 1 and not by_hand and self.call_delay and self._waited_how(event_id) not in ("evening", BATCH):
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
                    return self._finish(ev, "skipped", UNRESOLVED, ADVISORY_FIRST)
            etype_call = EVENT_CALLS.get(ev["event_type"])
            if etype_call == SPRAY_CHECK and attempt_no == 1 and resumed is None and self._advisory_running(ev["farmer_id"]):
                at = self._now() + CHECK_HOLD           # that call replaces this question once its result is in
                self._queue(event_id, 1, at, SPRAY_WAIT)
                self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=at.isoformat(timespec="seconds"),
                             next_action="Waiting: a newer advisory call to this farmer is not finished yet")
                return WAITING
            if etype_call == PRESCRIPTION:              # the waiting visit call is dropped: the advisory call covers the visit
                self._cancel_pending_visits_for_advisory(ev)
            # ACK-118: an approved advisory always goes to the FPO first, also when a visit call was still waiting
            # (user, 13 Dec 2026): the farmer is called when the FPO presses Products ready, or after the FPO wait
            if (etype_call == PRESCRIPTION and attempt_no == 1 and not by_hand and not self._waited(event_id)
                    and packet.advisory_kind != "custom"):    # a custom advisory has no products: no FPO, call directly
                window = self.fpo_window(self._received(event_id))         # ACK-118: the FPO gets a chance first
                until = window[1] if window else None
                if until is not None and not packet.has_fpo:    # no FPO to wait for: called now (user, 19 Dec 2026)
                    until = None
                    if not self._in_plan_window(self._now()):   # but never at night, which the FPO wait used to prevent
                        at = self._window_fit(self._now())
                        self._queue(event_id, 1, at, IN_WINDOW)
                        self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=at.isoformat(timespec="seconds"),
                                     next_action=f"No FPO for this farmer: calling at {at:%d %b %H:%M} "
                                                 f"(calls {self.plan_from:%H:%M} to {self.plan_to:%H:%M})")
                        return WAITING
                if until is not None and self._now() < until:
                    self._queue(event_id, 1, until, WAIT_FPO)
                    self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=until.isoformat(timespec="seconds"),
                                 waited="fpo", fpo_deadline=window[0].isoformat(timespec="seconds"),
                                 next_action=f"Waiting for the FPO's bill until {window[0]:%d %b %H:%M}; no bill by then: "
                                 f"the farmer is called at {until:%d %b %H:%M} to check the products")
                    return WAITING
            if etype_call == FPO_READY and attempt_no == 1 and resumed is None and not self._in_plan_window(self._now()):
                at = self._window_fit(self._now())                           # products ready late: next morning
                self._queue(event_id, 1, at, IN_WINDOW)
                self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=at.isoformat(timespec="seconds"),
                             next_action=f"Products ready: calling the farmer at {at:%d %b %H:%M} (calls {self.plan_from:%H:%M} to {self.plan_to:%H:%M})")
                return WAITING
            if (attempt_no == 1 and not demo and not by_hand and not evening and not self._sim()
                    and not self._in_plan_window(self._now())):             # a farmer was rung at 22:20 (21 Dec 2026)
                at = self._window_fit(self._now())
                self._queue(event_id, 1, at, IN_WINDOW)
                self._update(event_id, status=WAITING, outcome=UNRESOLVED, next_try_at=at.isoformat(timespec="seconds"),
                             next_action=f"Outside calling hours: calling at {at:%d %b %H:%M} "
                                         f"(calls {self.plan_from:%H:%M} to {self.plan_to:%H:%M})")
                return WAITING
            if not demo and not by_hand and not self._in_hours(self._now()):
                return self._hold(ev, attempt_no)           # Gate 0: what the system places itself, 05:00 to 22:00 only
            if not by_hand and self._is_paused(ev):
                return self._wait_paused(ev, attempt_no, IN_WINDOW)
            if not by_hand and self._kind(ev) in self.calls_off:
                return self._message_instead(ev, packet, call_type, demo)
            language, call_type = packet.language, packet.call_type
            dialler = ScenarioVisitDialler(packet.call_scenario or "completed") if demo else self.dialler
            phone = "" if demo else (self.test_phone or packet.phone)
            identity = None
            if self.send_identity or isinstance(dialler, MockVisitDialler):   # simulated calls script both openings
                identity = self._confirmed_calls(ev["farmer_id"], event_id) < self.identity_calls
            goes_one_way = self._was_one_way(event_id) if resumed is not None else self.one_way_ready   # found again: as placed
            message = ow.message(packet) if goes_one_way else ""
            if evening and not message:                     # the one evening call: every plot, the advice read out at once
                packet = self._evening_packet(event_id, packet)
                call_type = packet.call_type
            variables = packet.variables(format_now(self._now()), self.send_observations, identity)   # only the packet's values
            # the whole greeting, in the farmer's language, like the weather call's: who, why, and one question (user,
            # 9 Dec 2026). Always sent: since agent v27 the agent's greeting is this opening (13 Dec 2026)
            variables["_opening"] = call_opening(
                self._opening_kind(call_type, packet), _LANG_NAMES[language], packet.name, packet.agronomist_spoken, packet.crop, bool(identity))
            self._update(event_id, one_way=1 if message else 0)
            if message:                                     # the approved text is the whole call (one_way.py)
                self._update(event_id, script=json.dumps({"text": message}, ensure_ascii=False))
                language = ow.language(message)
                variables.update(_opening=message, _one_way=True)
            elif self.call_scripts and call_type == CALL_TYPE:
                variables.update(self._script_variables(event_id, packet))
            elif self.call_scripts and packet.recommends and packet.product_script and packet.product_script_others:
                variables["call_script"] = packet.product_script_others       # he may ask for another language (24 Dec 2026)
            if self.send_call_ref and not demo:
                variables["call_ref"] = event_id            # for the weather tool; never a name or a number
            consult = getattr(self._service, "consult", None)
            if consult is not None and consult.send_ref and not demo:
                variables["consult_ref"] = consult.ref(ev["farmer_id"])    # so the farmer can ask a farming question
            if self.send_weather:                           # today's weather goes with the call: if he asks, the agent knows
                variables.update(self._weather_variables(packet))      # at once (18 Dec 2026: asking the server mid-call failed)
            self._update(event_id, status="calling", attempts=attempt_no, next_try_at="", duration_s=0,
                         note="simulated (demo farmer)" if demo else "test number" if self.test_phone else "")
            if resumed is None:
                self.state_store.transition(event_id, CallState.CALLING, reason="dialling_begins (visit)", actor_id="system", actor_role="scheduler", event_source="visit_calls", attempt_no=1)
            self._on_phone.add(event_id)
            if not demo and call_type != SPRAY_CHECK and self._kind(ev) not in self.messages_off:
                self._words_soon(event_id, packet, call_type)
            try:
                res = resumed if resumed is not None else dialler.place(phone, _LANG_NAMES[language], variables)
            except Exception as exc:
                offline = bool(getattr(exc, "not_sent", False))      # the call never left: again in 5 minutes, not counted
                due = self._plan_retry(ev, attempt_no, AttemptStatus.FAILED, {}, NETWORK_DROP if offline else "")   # else once
                self.state_store.transition(event_id, CallState.PROCESSING_FAILED, reason=f"provider_call_failed: {type(exc).__name__}", actor_id="system", actor_role="telephony")
                if due:
                    return self._retry_later(ev, attempt_no, due, UNRESOLVED, f"The call could not be placed ({type(exc).__name__})",
                                             why="no internet, the call did not go out" if offline else "the call could not be placed")
                self.state_store.route_to_awaiting_human(
                    event_id, escalation_kind="ops",
                    agronomist_hint=ev.get("agronomist") or packet.agronomist or "",
                    reason=f"Visit call failed: {type(exc).__name__}",
                )
                return self._finish(ev, "failed", UNRESOLVED, f"The call could not be placed ({type(exc).__name__})")
            out = {}
            if res.status is AttemptStatus.ANSWERED:
                with self.lock:
                    rnd = self.db.execute("SELECT procure_checks FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
                rnd = int((rnd[0] if rnd else 0) or 0) + self._callbacks(event_id)   # a new call after "not yet" or
                # a call back the farmer asked for is a new event
                self.state_store.transition(
                    event_id, CallState.CONNECTED, reason="farmer_answered_visit",
                    actor_id="system", actor_role="telephony", event_source="telephony",
                    provider_event_id=(res.provider_call_id or f"visit-{event_id}") + (f"#{rnd}" if rnd else ""),
                    attempt_no=1, is_provider_event=True,
                )
            if res.status is AttemptStatus.ANSWERED and res.provider_call_id:
                self._update(event_id, duration_s=int(res.duration_s or 0))      # the log says the call ended while the notes are read
                try:
                    out = dialler.outputs(res.provider_call_id) or {}
                except Exception:
                    out = {}
                if message:                                 # one-way: what the farmer says is not listened to (user, 20 Dec 2026)
                    out = {"transcript": [t for t in out.get("transcript") or [] if t.get("speaker") == "Agent"]}
                elif consult is not None:                   # a farming question asked on this call
                    consult.call_ended([ev["farmer_id"]], res.provider_call_id, self._now(), res.duration_s, out)
            if (res.status is AttemptStatus.ANSWERED and call_type == PRESCRIPTION and packet.advisory_kind != "custom"
                    and str(out.get("procured") or "").strip().lower() == "no"
                    and str(out.get("understood") or "").strip().lower() not in HEARD):
                return self._not_procured(ev, res, out)                       # GR-09 / GR-10: no advice read yet
            if (res.status is AttemptStatus.ANSWERED and str(out.get("callback_time") or "").strip()
                    and not str(out.get("farmer_issue") or "").strip() and self._callbacks(event_id) < CALLBACK_MAX):
                return self._call_back(ev, res, out)                          # the farmer asked to be called back
            told = False                                    # a one-way call that was played to the end
            if message and res.status is AttemptStatus.ANSWERED:
                told = (str(res.provider_call_id or "").startswith(("mock-", "SIM-")) or demo
                        or ow.heard_to_the_end(message, res.duration_s))
                out = {**out, "acknowledged": "yes" if told else "no_response", "understood": ""}
            due = self._plan_retry(ev, attempt_no, res.status, out, res.error)   # Gate 0 retry rules
            missed = (call_type in (CALL_TYPE, PRESCRIPTION) and res.status in (AttemptStatus.NO_ANSWER, AttemptStatus.BUSY)
                      and str(res.error or "") not in (NETWORK_DROP, "outcome_not_reported_in_time"))
            missed_note = ""
            if not demo and res.status is not AttemptStatus.FAILED and not due:
                # the written copy: a real farmer only, answered or after the last attempt; none after a provider
                # failure (as for weather), and none while a retry is still coming
                sent = self._whatsapp_after(ev, packet, call_type, missed=missed)
                missed_note = self._missed_note(ev, sent) if missed else ""
                if call_type == FPO_READY and packet.prescription_text.strip():
                    self._whatsapp_after(ev, packet, PRESCRIPTION)      # with the bill, the dosage in writing (MoM 13 Dec)
            outcome, next_action = classify(res.status, out, call_type)
            if missed_note:
                next_action = f"{next_action}; {missed_note}"
            if told and outcome == COMPLETED:
                next_action = ("One-way call: it lasted long enough to play the whole message. Whether the farmer "
                               "understood it is not known")
            status = "completed" if res.status is AttemptStatus.ANSWERED else res.status.value
            transcript = out.get("transcript") or []
            self._update(event_id, call_id=res.provider_call_id or "", duration_s=int(res.duration_s or 0),
                         acknowledged="" if told else str(out.get("acknowledged") or ""),       # he was not asked
                         understood=(lambda u: u if u in UNDERSTOOD else "")(str(out.get("understood") or "").strip().lower()),
                         farmer_issue=scrub(str(out.get("farmer_issue") or ""))[:500],
                         callback_time=str(out.get("callback_time") or "")[:20], summary=scrub(str(out.get("call_summary") or ""))[:1000],
                         transcript=json.dumps(transcript, ensure_ascii=False) if transcript else "")
            if res.status is AttemptStatus.ANSWERED and call_type in (PRESCRIPTION, SPRAY_CHECK):
                self._spray_record(ev, call_type, out)          # ACK-89
            if res.status is AttemptStatus.ANSWERED:
                if outcome == ESCALATION:
                    self.state_store.transition(
                        event_id, CallState.HUMAN_ESCALATION, reason="farmer_issue_reported",
                        actor_id="system", actor_role="agent", event_source="visit_calls",
                    )
                    self.state_store.route_to_awaiting_human(
                        event_id, escalation_kind="agronomy",
                        agronomist_hint=ev.get("agronomist") or packet.agronomist or "",
                        reason=scrub(str(out.get("farmer_issue") or out.get("deviation") or "Farmer reported crop issue"))[:300],
                    )
                    self._record_ack91_escalation(
                        event_id=event_id,
                        case_id=event_id,
                        decision_id=None,
                        idempotency_key=f"postcall-issue-{event_id}",
                        guardrail_decision="Escalate",
                        rule_ids=["FARMER_ISSUE"],
                        reason=scrub(str(out.get("farmer_issue") or "Farmer reported crop issue"))[:500],
                        farmer_question=scrub(str(out.get("farmer_issue") or ""))[:1000],
                        call_id=res.provider_call_id or "",
                        transcript=transcript,
                        farmer_id=ev["farmer_id"],
                        field_id="",
                        farm_context={
                            "cycle_id": ev.get("cycle_id") or "",
                            "visit_id": ev.get("visit_id") or "",
                            "field_id": "",
                            "crop": packet.crop or "",
                            "village": packet.place or "",
                            "prescription_id": packet.prescription_id or "",
                        },
                        agronomist_hint=ev.get("agronomist") or packet.agronomist or "",
                        farmer_name=packet.name or "",
                        post_call_audit=True,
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
                elif call_type == PRESCRIPTION and str(out.get("understood") or "").strip().lower() == "no":
                    self.state_store.transition(                 # ACK-83: not understood = Follow-up Required
                        event_id, CallState.CLARIFICATION_REQUIRED, reason="advisory_not_understood",
                        actor_id="system", actor_role="agent", event_source="visit_calls",
                    )
                elif (str(out.get("acknowledged") or "").lower() == "yes"
                      or (call_type == SPRAY_CHECK and str(out.get("sprayed") or "").strip().lower() == "yes")
                      or (call_type == PRESCRIPTION and str(out.get("understood") or "").strip().lower() in ("yes", "after_repeat"))):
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
                        event_id, escalation_kind="ops",
                        agronomist_hint=ev.get("agronomist") or packet.agronomist or "",
                        reason=f"Visit call failed: {res.error or 'provider_error'}",
                    )
            else:
                self.state_store.transition(
                    event_id, CallState.NO_ANSWER, reason=f"visit_{res.status.value}",
                    actor_id="system", actor_role="telephony", event_source="visit_calls",
                )
            if res.status is AttemptStatus.ANSWERED and call_type == PRESCRIPTION and transcript and outcome != ESCALATION:
                self._audit_completed_transcript(
                    event_id,
                    ev,
                    {**self._audit_ctx(ev, packet),
                     **({"plain_advice": packet.prescription_text} if packet.advisory_kind == "custom" else {})},
                    res.provider_call_id or "",
                    transcript,
                )
            if due:
                return self._retry_later(ev, attempt_no, due, outcome, res.error, why=_not_reached_why(res))
            if call_type == FPO_READY and res.status is AttemptStatus.ANSWERED:
                moved = self._move_advisory(ev, _farmer_time(out))
                if moved:
                    next_action = f"{next_action}; advisory call at {moved:%d %b %H:%M}"
            if call_type == PRESCRIPTION and res.status is AttemptStatus.ANSWERED and packet.follow_up and self._advice_heard(packet, out, told):
                check_at = self._plan_spray_check(ev, out, packet)
                if packet.advisory_kind != "custom" and str(out.get("procured") or "").strip().lower() == "no":      # the doses were explained anyway (23 Dec 2026)
                    next_action = f"{next_action}; he still has to get the products"
                if check_at:
                    next_action = f"{next_action}; {'after-spray check' if packet.advisory_kind != 'custom' else 'follow-up'} call at {check_at:%d %b %H:%M}"
            if call_type == SPRAY_CHECK and str(out.get("sprayed") or "").strip().lower() == "no":
                again = self._plan_again(ev, out)
                if again:
                    next_action = f"{next_action}; asking again at {again:%d %b %H:%M}"
            self._sheet_due(ev["event_id"], call_type, packet)
            if res.status is not AttemptStatus.ANSWERED and next_action.startswith("Farmer not reached:"):
                next_action = next_action.replace("not reached:", f"not reached ({_not_reached_why(res)}):", 1)   # the last try too
            return self._finish(ev, status, outcome, next_action, error=res.error)
        except Exception as exc:                            # a bug must not leave the row stuck at 'calling'
            try:
                c = self.state_store.get_case(event_id)
                if c and c["call_state"] in (CallState.CALLING.value, CallState.CONNECTED.value, CallState.SCHEDULED.value):
                    self.state_store.transition(event_id, CallState.PROCESSING_FAILED, reason=f"visit_exception: {type(exc).__name__}", actor_id="system", actor_role="system")
                    self.state_store.route_to_awaiting_human(
                        event_id, escalation_kind="ops",
                        agronomist_hint=ev.get("agronomist") or "",
                        reason=f"Visit processing error: {type(exc).__name__}",
                    )
            except Exception:
                pass
            return self._finish(ev, "failed", UNRESOLVED, f"Processing failed ({type(exc).__name__})", write_back=False)
        finally:
            self._on_phone.discard(event_id)

    # -- the visit notes and the advice of the written message, in the farmer's language (user, 24 Dec 2026) --------------------
    def _words_soon(self, event_id: str, packet: CallPacket, call_type: str) -> dict:
        """What has to be put into his language for this message, being made in the background: {'seen': ..., 'advice': ...}.
        The same text is made once, so a retry and the message after it use what is already there."""
        lang, out = local(packet.language.value), {}
        if not lang:
            return out
        def soon(what, text, make):
            key = hashlib.sha256(f"{lang}|{what}|{text}".encode()).hexdigest()
            with self.lock:
                if len(self._words) > 500:
                    self._words = {k: f for k, f in self._words.items() if not f.done()}
                if key not in self._words or (self._words[key].done() and self._words[key].exception()):
                    self._words[key] = self._words_pool.submit(make)
                out[what] = self._words[key]
        seen, advice = packet.observations.strip(), (packet.advice_only or packet.prescription_text).strip()
        names = tuple(dict.fromkeys(x for i in packet.advisory_items for x in (product_name(i), called(i), product_script.say_use(i)) if x))
        if seen and (call_type == CALL_TYPE or (advice and self._waited_how(event_id) == "evening")):
            points = self._script_points(event_id, packet, lang)
            soon("seen", seen, lambda: points or (seen if text_language(seen) == lang else self.translate(seen, language=lang)))
        if advice and call_type in (PRESCRIPTION, FPO_READY):
            soon("advice", f"{advice}|{packet.product_script}", lambda: self._advice_words(packet, advice, names, lang))
        return out

    def _advice_words(self, packet: CallPacket, advice: str, names: tuple, lang: str) -> str:
        """The approved advice in his language: the approved script when there is one, a text already in his language as it is,
        products from their table (checked against it), and anything else translated with every number checked."""
        plain = advice.removeprefix("Advice: ")
        if not packet.advice_only:
            if packet.recommends and packet.product_script:
                return packet.product_script
            if text_language(plain) == lang:
                return plain
            if packet.advisory_kind == "product" and packet.advisory_items:
                return self.product_words(list(packet.advisory_items), packet.advisory_notes, lang)
        return self.translate(plain, language=lang, keep=tuple(n for n in names if n in plain))

    def _script_points(self, event_id: str, packet: CallPacket, lang: str) -> str:
        """The visit notes as this call says them, when the script was written for the call."""
        with self.lock:
            r = self.db.execute("SELECT script FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        try:
            kept = json.loads(r[0]) if r and r[0] else {}
        except ValueError:
            return ""
        same = kept.get("key") == hashlib.sha256(packet.observations.encode()).hexdigest()[:16] and kept.get("language") == lang
        return "\n".join(kept.get("points") or []) if same else ""

    def _words_ready(self, ev: dict, packet: CallPacket, call_type: str) -> dict:
        """The same, finished. What could not be put into his language goes as the agronomist wrote it, and the team is told."""
        out = {}
        for what, made in self._words_soon(ev["event_id"], packet, call_type).items():
            try:
                out[what] = made.result(timeout=90)
            except Exception as exc:
                why = str(exc) if isinstance(exc, ScriptError) else type(exc).__name__
                self._service._alert("message_not_translated", ev["farmer_id"],
                                     f"Part of the message went in the language it was written in, not the farmer's ({why[:120]}).")
        return out

    def _missed_note(self, ev: dict, sent: str) -> str:
        """What the dashboard says about the message after an unanswered call: sent and how, or why not (ACK-112)."""
        if sent.startswith(("not sent", "error")):
            return f"missed-call message {sent}"
        kinds = [f"{k}:{ev['event_id']}" for k in MISSED_OF.values()]
        with self.lock:
            r = self.db.execute("SELECT channel, note FROM dash_messages WHERE farmer_id=? AND kind IN (?,?,?) ORDER BY at DESC "
                                "LIMIT 1", (ev["farmer_id"], *kinds)).fetchone()
        channel, note = (r[0], r[1]) if r else ("", "")
        if sent in ("sent", "held", "simulated"):
            return f"missed-call message {sent} by {channel}" if channel else f"missed-call message {sent}"
        return f"missed-call message not sent: {note or sent}"

    def _whatsapp_after(self, ev: dict, packet: CallPacket, call_type: str, no_call: bool = False, missed: bool = False) -> str:
        """After a visit call: 'the agronomist visited, the advisory is coming'. After an advisory call: the approved
        steps in writing. After a products-ready call: the bill and pickup or delivery. WhatsApp when it is set up, email
        until then (ACK-118); a message problem never disturbs the call. missed: nobody answered any try, so the same
        information goes after "we tried to call you" (ACK-112)."""
        if call_type == SPRAY_CHECK:
            return "none"                                   # a check call has no written message of its own
        if self._kind(ev) in self.messages_off:
            return "not sent: messages are off in Settings"
        try:
            kind = {PRESCRIPTION: KIND_ADVISORY, FPO_READY: KIND_FPO_READY}.get(call_type, KIND_VISIT)
            observations = packet.observations.strip()
            if kind == KIND_VISIT and not observations:
                return "not sent: no observations"          # the visit message tells what was seen, or nothing
            if (kind == KIND_ADVISORY and observations and packet.prescription_text.strip()
                    and self._waited_how(ev["event_id"]) == "evening"):
                kind = KIND_VISIT_SUMMARY                   # the one evening call: one message, seen and what to do
            try:
                visit_day = datetime.fromisoformat(packet.visit_date or "").strftime("%d %b %Y")
            except ValueError:
                visit_day = self._now().strftime("%d %b %Y")        # an advisory has no visit date of its own
            words, lang = self._words_ready(ev, packet, call_type), local(packet.language.value)
            observations = words.get("seen") or observations
            facts = dict(visit_date=visit_day, language=lang,
                         advisory_text=with_full_names(words.get("advice") or packet.advice_only or packet.prescription_text, packet.advisory_items)
                         if kind in (KIND_ADVISORY, KIND_VISIT_SUMMARY) else "",
                         observations=observations if kind in (KIND_VISIT, KIND_VISIT_SUMMARY) else "",
                         bill_amount=packet.bill_amount if kind == KIND_FPO_READY else "",
                         fulfilment_text=packet.fulfilment_text if kind == KIND_FPO_READY else "")
            if missed:
                kind = MISSED_OF.get(kind, kind)
            values = trust_ai_whatsapp_values(kind, packet.name, packet.crop, packet.agronomist_spoken, **facts)
            email = build_trust_ai_email(kind, packet.name, packet.crop, packet.agronomist_spoken, no_call=no_call, **facts)
            return self._service.send_whatsapp_once(ev["farmer_id"], self._now().date().isoformat(), f"{kind}:{ev['event_id']}", kind,
                                             values, self.test_phone or packet.phone,   # test mode: never the farmer
                                             email=email, test_mode=bool(self.test_phone),
                                             **({"language": lang} if lang else {}))
        except Exception as exc:
            return f"error: {type(exc).__name__}"

    # -- the call details packet (ACK-79) -------------------------------------------------------------------------------
    def _packet(self, ev: dict) -> CallPacket | None:
        """The farmer, crop cycle and visit, read once. None: the farmer is not found. Raises when the source cannot be
        read (Trust AI down, database unreachable): that is a failure, not a missing farmer."""
        call_type = EVENT_CALLS.get(ev["event_type"], CALL_TYPE)
        recent = lambda name: self._recent_calls(ev["farmer_id"], ev["event_id"], name)
        if self.trust_ai is not None:
            try:
                ctx = self.trust_ai.context(ev["farmer_id"])
            except Exception as exc:
                if getattr(exc, "safe_text", "") == "HTTP 404":
                    return None                             # Trust AI does not know this farmer
                raise
            if not ctx or not (ctx.get("farmer_id") or ctx.get("name")):
                return None
            packet = from_trust_ai(ctx, call_type, recent(ctx.get("name") or ""))
        else:
            profile = self.farmers.get_profile(ev["farmer_id"])
            if profile is None:
                if getattr(self.farmers, "last_error", ""):
                    raise RuntimeError(self.farmers.last_error)
                return None
            rx = profile.advisory
            packet = from_profile(profile, call_type, recent(profile.name), prescription_text(list(rx.items), rx.notes) if rx else "")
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
            # never a date: the FPO's ready_on is not a promise we can make to the farmer (user, 9 Dec 2026)
            how = ("It will be delivered to your farm" if d.get("fulfilment") == "delivery"
                   else "You can collect them at the FPO")
            packet = replace(packet, bill_amount=str(d.get("bill_amount") or ""), fulfilment_text=how)
        if call_type == SPRAY_CHECK:                            # several plots told in one call: asked about in one call
            packet = replace(packet, prescription_text=self._about(ev["event_id"]).get("text") or packet.prescription_text)
        if packet.advisory_kind == "custom":
            knows = self.send_follow_up or not getattr(self.dialler, "live", False)
            packet = replace(packet, follow_up=packet.follow_up and knows)
        if call_type == PRESCRIPTION:
            packet = replace(packet, ask_when=self.send_follow_up)
        return with_event(packet, ev.get("agronomist") or "")

    def _about(self, event_id: str) -> dict:
        """What a follow-up call is about: {of: the advisory's event, round, due, text, with: [other plots' events]}."""
        with self.lock:
            r = self.db.execute("SELECT about FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        try:
            return json.loads(r[0]) if r and r[0] else {}
        except ValueError:
            return {}

    def _recent_calls(self, farmer_id: str, exclude_event: str, name: str = "") -> tuple:
        """The farmer's last RECENT_CALLS finished calls of any kind (weather, visit, advisory), newest first. Calls made to
        somebody else who had this id before (a removed test farmer) are left out (field test, 18 Dec 2026)."""
        found = []
        mine = " ".join(str(name or "").lower().split())
        with self.lock:
            try:
                for etype, when, outcome, status, who in self.db.execute(
                        "SELECT event_type, updated_at, outcome, status, farmer_name FROM visit_calls WHERE farmer_id=? AND event_id<>? "
                        "AND status NOT IN ('received','calling','waiting','retrying') AND COALESCE(simulated, 0)=?",
                        (farmer_id, exclude_event, self._sim())).fetchall():
                    if mine and who and " ".join(who.lower().split()) != mine:
                        continue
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
        """Earlier answered calls of any kind: the one count the weather calls use too (DashboardService)."""
        return self._service.confirmed_calls(farmer_id, exclude_event)

    def _why_not(self, ev: dict, packet: CallPacket | None) -> str:
        if packet is not None and EVENT_CALLS.get(ev["event_type"]) == PRESCRIPTION and blanks(packet.prescription_text):
            return f"The advisory is not filled in: {', '.join(blanks(packet.prescription_text)[:3])}"
        return check_packet(packet, event_farmer_id=ev["farmer_id"], event_cycle_id=ev["cycle_id"], event_ref=ev["visit_id"],
                            call_type=EVENT_CALLS.get(ev["event_type"], CALL_TYPE), today=self._now().date(),
                            max_age_days=self.max_visit_age,
                            # a simulated call rings nobody, so it needs no number (20 Dec 2026: 4 of 7 stayed in the queue)
                            test_phone=self.test_phone or ("simulated" if self._sim() else ""), clean_phone=self._clean_phone)

    # -- Gate 0 calling hours and retries, the same rules as the weather call (ACK-79) ----------------------------------
    def _in_hours(self, at: datetime) -> bool:
        """Calling hours are off until production (user, 6 Dec 2026): GATE0_VISIT_CALL_HOURS=on turns them on."""
        clock = at.timetz().replace(tzinfo=None)              # a time a person allowed in Settings is allowed here too
        return not self.call_hours or CALL_FROM <= clock <= CALL_TO or self._open_at(clock)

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
        return self._next_open(received + self.call_delay)

    def _cancel_pending_visits_for_advisory(self, ev: dict) -> bool:
        """Cancel any waiting visit acknowledgement call for the same farmer/cycle when advisory arrives before its delay."""
        with self.lock:
            r = self.db.execute("SELECT received_at FROM visit_calls WHERE event_id=?", (ev["event_id"],)).fetchone()
            cutoff = r[0] if r and r[0] else self._now().isoformat(timespec="seconds")
            pending = [
                row[0]
                for row in self.db.execute(
                    "SELECT event_id FROM visit_calls WHERE farmer_id=? AND cycle_id=? "
                    "AND event_type='visit_completed' AND status=? AND received_at<=? AND event_id<>? AND COALESCE(simulated, 0)=?",
                    (ev["farmer_id"], ev["cycle_id"], WAITING, cutoff, ev["event_id"], self._sim()),
                ).fetchall()
            ]
            for vid in pending:
                self.db.execute("UPDATE visit_retries SET status='done' WHERE event_id=? AND status='pending'", (vid,))
            if pending:
                self.db.commit()
        for vid in pending:
            self._safe_state(vid, CallState.CLOSED, "precheck_skipped: advisory ready")
            self._update(vid, status="skipped", outcome=UNRESOLVED, next_try_at="", next_action=ADVISORY_FIRST)
        return bool(pending)

    def _advisory_since(self, ev: dict) -> bool:
        """An advisory (prescription) call for the same farmer and crop cycle came in after this visit."""
        with self.lock:
            r = self.db.execute("SELECT received_at FROM visit_calls WHERE event_id=?", (ev["event_id"],)).fetchone()
            return bool(r and self.db.execute(
                "SELECT 1 FROM visit_calls WHERE farmer_id=? AND cycle_id=? AND event_type='prescription_approved' "
                "AND received_at>=? AND event_id<>? AND COALESCE(simulated, 0)=?",
                (ev["farmer_id"], ev["cycle_id"], r[0], ev["event_id"], self._sim())).fetchone())

    # -- ACK-118: the FPO, and the procurement check -------------------------------------------------------------------
    def _waited_how(self, event_id: str) -> str:
        with self.lock:
            r = self.db.execute("SELECT waited FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        return str(r[0] or "") if r else ""

    def _script_variables(self, event_id: str, packet: CallPacket) -> dict:
        """What the agent reads out on an observation call: the agronomist's notes as a script of points. Written once per
        call and kept, so a retry says the same. Without a usable script both are empty and the agent sums the notes up, as
        before: a farmer's call never waits for the script or fails because of it."""
        said = {"call_script": "", "call_goodbye": ""}
        lang, key = packet.language.value, hashlib.sha256(packet.observations.encode()).hexdigest()[:16]
        try:
            with self.lock:
                r = self.db.execute("SELECT script FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
            kept = json.loads(r[0]) if r and r[0] else {}
            if kept.get("key") == key and kept.get("language") == lang and kept.get("points"):
                script = Script(lang, tuple(kept["points"]), tuple(kept["points_en"]), kept.get("model") or "")
            else:
                script = self.write_script(packet.observations, language=lang, crop=packet.crop)
            try:
                day = date.fromisoformat(packet.visit_date[:10])
            except ValueError:
                day = self._now().date()
            facts = dict(agronomist=packet.agronomist_spoken, crop=packet.crop, visit_day=day)
            text = script.text(**facts)
            self._update(event_id, script=json.dumps({
                "key": key, "language": lang, "points": script.points, "points_en": script.points_en, "model": script.model,
                "text": text, "text_en": script.text(english=True, **facts)}, ensure_ascii=False))
            said = {"call_script": text, "call_goodbye": goodbye(lang, self._now().hour)}
        except Exception as exc:                            # the reason is kept, never the notes
            why = str(exc) if isinstance(exc, ScriptError) else type(exc).__name__
            self._update(event_id, script=json.dumps({"error": why[:200]}))
        return said

    def _evening_time(self, now: datetime) -> datetime:
        """Today at the set time, or tomorrow when it has passed."""
        at = datetime.combine(now.date(), self.evening_at, tzinfo=now.tzinfo)
        return at if now < at else at + timedelta(days=1)

    def _evening_packet(self, event_id: str, packet: CallPacket) -> CallPacket:
        """The lead call's packet with what every plot in its group says: the observations, then the advice, each named by
        its survey/hissa when the farmer has more than one. An advisory is read out in this call (as a custom one: no
        products check), so the farmer hears everything in one call (CEO, 17 Dec 2026). Product advice is read whether or
        not the farmer has the products, and ends with where to buy them: the FPO (user, 18 Dec 2026), unless the FPO's
        bill already came that day."""
        group = [(event_id, packet)] + [x for x in self._group_of(event_id) if x[0] != event_id]
        plots: dict[str, dict] = {}
        for _, p in group:
            cur = plots.setdefault(p.farmer_id, {"plot": p.plot or p.village, "obs": "", "rx": "", "bill": ""})
            if p.observations:
                cur["obs"] = p.observations.strip()
            if (p.call_type in (PRESCRIPTION, FPO_READY) and p.prescription_status == "approved"
                    and p.prescription_text.strip()):
                cur["rx"], cur["custom"] = p.prescription_text.strip(), p.advisory_kind == "custom"
                cur["script"] = p.product_script if p.recommends else ""
                cur["by"] = f"These products are recommended and approved by {p.agronomist_spoken}. " if p.recommends else ""
                if p.advisory_kind != "custom":       # the advice is read anyway; the products can be bought (user, 18 Dec)
                    cur["buy"] = BUY_AT_FPO
            if p.call_type == FPO_READY and str(p.bill_amount or "").strip():     # the FPO's bill came in the day
                where = " ".join(str(p.fulfilment_text or "").split()).rstrip(".")
                cur["bill"] = f"The products are ready at the FPO, bill Rs {p.bill_amount}" + (f": {where}." if where else ".")
        follow = any(p.follow_up for _, p in group if p.call_type in (PRESCRIPTION, FPO_READY) and p.prescription_status == "approved")
        many = len(plots) > 1
        items = tuple(i for _, p in group for i in p.advisory_items)
        only = next(iter(plots.values()))
        if not many and only.get("custom") and not only["obs"] and not only["bill"]:
            return next(p for _, p in group if p.prescription_text.strip() == only["rx"])     # nothing to join: the approved words as they are
        tag = lambda x: (f"Plot {x['plot']}: " if many and x["plot"] else "")
        obs = " ".join(f"{tag(x)}{x['obs'].rstrip('.')}." for x in plots.values() if x["obs"])
        today = self._now().date()
        # the approved script is for the voice; the written message is made from the table (written=True)
        do = lambda x, written=False: (x["rx"].removeprefix("Advice: ") if x.get("custom") else x["by"] + (
            ow.script_for_the_voice(x["script"]) if x.get("script") and not written else _spoken_advice(for_call(x["rx"], today, tank=False)))) + (f" {x['bill']}" if x["bill"] else f" {x['buy']}" if x.get("buy") else "")
        rx = " ".join(f"{tag(x)}{do(x, written=True)}" for x in plots.values() if x["rx"])
        same = many and not obs and len({do(x) for x in plots.values() if x["rx"]}) == 1 and all(x["rx"] and x["plot"] for x in plots.values())
        if same:                                             # the same products for every plot: said once (Call all, 23 Dec 2026)
            all_plots = f"For plots {' and '.join(x['plot'] for x in plots.values())}: "
            rx = all_plots + do(only, written=True)
            return replace(packet, advisory_items=items, call_type=PRESCRIPTION, advisory_kind="custom", prescription_text=f"Advice: {all_plots}{do(only)}"[:6000],
                           follow_up=follow, ask_when=self.send_follow_up, advice_only=rx, prescription_status="approved")
        if rx:
            # One plain 'Advice:' text, plot by plot: what was seen, then what to do. The agent reads an 'Advice:' text
            # out whole; given numbered product steps and a second plot's advice it read only the advice line, and
            # never what was seen (field test, 18 Dec 2026).
            spoken = "Advice: " + " ".join(
                f"{tag(x)}" + (f"What was seen: {x['obs'].rstrip('.')}. " if x["obs"] else "")
                + (f"What to do: {do(x)}" if x["rx"] else "The advice for this plot is being prepared.")
                for x in plots.values() if x["obs"] or x["rx"])
            return replace(packet, advisory_items=items, call_type=PRESCRIPTION, advisory_kind="custom", observations=obs or packet.observations,
                           follow_up=follow, ask_when=self.send_follow_up,
                           prescription_text=spoken[:6000], advice_only=rx, prescription_status="approved")
        return replace(packet, observations=obs or packet.observations)

    def _waited(self, event_id: str) -> bool:
        with self.lock:
            r = self.db.execute("SELECT waited FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        return bool(r and r[0])

    def fpo_window(self, received: datetime) -> tuple[datetime, datetime] | None:
        """(the FPO's bill deadline, when the farmer is called if no bill came) for an advisory approved at `received`.
        T+1 rule by default: 21:00 on T+1, then 08:00 on T+2. A delay in minutes from Settings (Testing mode: 3) is used
        as it is: the deadline that many minutes after the approval and the call then. None: no wait for the FPO."""
        if self.fpo_delay is not None and self.fpo_delay >= timedelta(0):
            if self.fpo_delay == timedelta(0):
                return None
            deadline = received + self.fpo_delay
            return deadline, self._window_fit(deadline)
        if (self.fpo_delay is not None and self.fpo_delay < timedelta(0)) or self.fpo_wait in ("t+1", "t1"):
            t = received.date() if received.timetz().replace(tzinfo=None) < T_DAY_ENDS else received.date() + timedelta(days=1)
            deadline = datetime.combine(t + timedelta(days=1), FPO_BILL_BY, tzinfo=received.tzinfo)
            check = datetime.combine(t + timedelta(days=2), T2_CHECK_AT, tzinfo=received.tzinfo)
            return deadline, self._window_fit(check)
        check = self._fpo_deadline_legacy(received)
        return (check, check) if check else None

    def _fpo_deadline(self, received: datetime) -> datetime | None:
        """When the waiting advisory call goes, if the FPO uploads no bill first (see fpo_window)."""
        w = self.fpo_window(received)
        return w[1] if w else None

    def _fpo_deadline_legacy(self, received: datetime) -> datetime | None:
        """GATE0_ADVISORY_FPO_WAIT as hours or "morning" (before the T+1 rule)."""
        if self.fpo_wait in ("0", "off", "no", ""):
            return None
        if self.fpo_wait == "morning":
            return self._morning(received.date() + timedelta(days=1), received.tzinfo)
        try:
            return self._window_fit(received + timedelta(hours=float(self.fpo_wait)))
        except ValueError:
            return self._morning(received.date() + timedelta(days=1), received.tzinfo)

    def _in_plan_window(self, at: datetime) -> bool:
        if getattr(self, "bypass_window", False):
            return True
        return self._open_at(at.timetz().replace(tzinfo=None))

    def _open_at(self, clock: dtime) -> bool:
        """Inside the call window, which may run over midnight (20:00 to 02:00; user, 26 Dec 2026)."""
        if self.plan_from <= self.plan_to:
            return self.plan_from <= clock <= self.plan_to
        return clock >= self.plan_from or clock <= self.plan_to

    def _next_open(self, at: datetime) -> datetime:
        clock = at.timetz().replace(tzinfo=None)
        if self._open_at(clock):
            return at
        return datetime.combine(at.date() + timedelta(days=0 if clock < self.plan_from else 1), self.plan_from, tzinfo=at.tzinfo)

    def _morning(self, day: date, tz) -> datetime:
        """"The morning of that day" for a call nobody gave a time for: the start of the call window, but 08:00 when the
        window is open at night. Setting night hours must not turn every "next morning" into midnight (26 Dec 2026)."""
        start = self.plan_from if self.plan_from >= DAY_STARTS else NEXT_MORNING
        return self._next_open(datetime.combine(day, start, tzinfo=tz))

    def _window_fit(self, at: datetime) -> datetime:
        """The same time if inside the call window; else its next start."""
        return at if getattr(self, "bypass_window", False) else self._next_open(at)

    def _when_farmer_said(self, text: str) -> datetime:
        """The time the farmer gave ('2026-12-04', '2026-12-04 10:30', '16:30'), inside the calling window. Nothing
        usable or already past: the next morning."""
        now = self._now()
        text = (text or "").strip()
        at = None
        rel = _IN_TIME.search(text)                  # "in 10 minutes", "after 2 hours"
        if rel and not re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}", text):
            n = int(rel.group(1))
            at = now + (timedelta(hours=n) if rel.group(2).lower().startswith(("h",)) else timedelta(minutes=n))
            return self._window_fit(at)
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d", "%H:%M"):
            try:
                d = datetime.strptime(text[:16], fmt)
            except ValueError:
                continue
            if fmt == "%H:%M":
                d = datetime.combine(now.date(), d.time())
            elif fmt == "%Y-%m-%d":
                d = self._morning(d.date(), None)
            at = d.replace(tzinfo=now.tzinfo)
            break
        if at is not None and at <= now and at.date() == now.date() and at.hour < 12 and at + timedelta(hours=12) > now:
            at += timedelta(hours=12)                # "8:12" said in the evening is 20:12, not this morning (13 Dec 2026)
        if at is None or at <= now:                  # the next morning: never midnight, also when calls run all day
            at = datetime.combine(now.date() + timedelta(days=1), max(self.plan_from, NEXT_MORNING), tzinfo=now.tzinfo)
        return self._window_fit(at)

    def _move_advisory(self, ev: dict, said: str) -> datetime | None:
        """After the products-ready call: the farmer's collection time moves the waiting advisory call to then. No time
        given: the next morning, as the agent tells him, never straight after the products-ready call."""
        with self.lock:
            r = self.db.execute("SELECT c.event_id FROM visit_calls c JOIN visit_retries r ON r.event_id=c.event_id "
                                "WHERE c.farmer_id=? AND c.cycle_id=? AND c.visit_id=? AND c.event_type='prescription_approved' "
                                "AND r.status='pending' AND r.error=? AND COALESCE(c.simulated, 0)=? ORDER BY c.received_at DESC LIMIT 1",
                                (ev["farmer_id"], ev["cycle_id"], ev["visit_id"], WAIT_FPO, self._sim())).fetchone()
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
        issue = scrub(str(out.get("farmer_issue") or "").strip())[:500]
        self._update(event_id, call_id=res.provider_call_id or "", duration_s=int(res.duration_s or 0), procure_checks=checks,
                     acknowledged=str(out.get("acknowledged") or ""), summary=scrub(str(out.get("call_summary") or ""))[:1000],
                     transcript=json.dumps(transcript, ensure_ascii=False) if transcript else "",
                     **({"farmer_issue": issue} if issue else {}))
        if issue:          # something the farmer said for the team: they are told, and the call back still goes
            try:
                self._service._alert("visit_farmer_issue", ev["farmer_id"], f"Advisory call: {issue}")
            except Exception:
                pass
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
        due = self._when_farmer_said(_farmer_time(out))
        self._queue(event_id, 1, due, PROCURE_CHECK)
        self._safe_state(event_id, CallState.CLARIFICATION_REQUIRED, "products_not_procured")
        self._safe_state(event_id, CallState.RETRY_SCHEDULED, f"procurement_follow_up: {due:%d %b %H:%M}",
                         pending_retry_at=due.isoformat(timespec="seconds"))
        self._update(event_id, status=WAITING, outcome=FOLLOW_UP, next_try_at=due.isoformat(timespec="seconds"),
                     next_action=f"Farmer has not got the products yet (check {checks} of {self.procure_max}): calling "
                                 f"again at {due:%d %b %H:%M} to read the advisory")
        return WAITING

    def _todays_weather(self, packet: CallPacket) -> tuple:
        """(place, today's weather there or None). Never raises: a call is never held up or lost because of the weather."""
        place = packet.place or packet.village or packet.district
        try:
            lat, lon = self._service._locate(packet.village, packet.district, "")
            if getattr(self._service, "real_weather", False) and not (lat or lon):
                return place, None                          # the village could not be found on the map
            # fetched today already (by a weather call too): reused; otherwise fetched now
            return place, StoredWeather(self._service._weather, self._service.db_path, retry_minutes=(), sleep=lambda s: None,
                                        today=lambda: self._now().date()).get_weather(place, lat, lon, self._now().date())
        except Exception:
            return place, None

    def _weather_variables(self, packet: CallPacket) -> dict:
        """Today's weather as the agent's variables; {} when there is none, and then the agent never guesses a figure."""
        place, w = self._todays_weather(packet)
        if w is None:
            return {}
        return {"place_name": place, "temp_min_c": str(w.temp_min_c), "temp_max_c": str(w.temp_max_c), "wind_kmh": str(w.wind_kmh),
                "rain_chance_pct": str(w.rain_chance_pct), "humidity_pct": "" if w.humidity_pct is None else str(w.humidity_pct)}

    def weather_for_call(self, call_ref: str, token: str) -> tuple[int, dict]:
        """Today's weather for the farmer of a visit or advisory call, for the agent while it is on the call (user, 10 Dec
        2026). (HTTP code, answer). Only the place and the five weather figures: never a name, phone or farmer id."""
        if not self.tool_token:
            return 503, {"error": "the weather tool is not set up"}
        if not token or not hmac.compare_digest(token.strip().encode(), self.tool_token.encode()):
            return 401, {"error": "unauthorized"}
        ev = self._row(str(call_ref or "").strip()[:40])
        if not ev:
            return 404, {"error": "call not found"}
        unavailable = {"available": False, "message": "Today's weather is not available right now."}
        try:
            packet = self._packet(ev)
        except Exception:
            return 200, unavailable
        if packet is None:
            return 200, unavailable
        place, w = self._todays_weather(packet)
        if w is None:
            return 200, unavailable
        return 200, {"available": True, "place": place, "date": self._now().date().isoformat(),
                     "temp_min_c": w.temp_min_c, "temp_max_c": w.temp_max_c, "wind_kmh": w.wind_kmh,
                     "rain_chance_pct": w.rain_chance_pct, "humidity_pct": w.humidity_pct}

    def _spray_record(self, ev: dict, call_type: str, out: dict) -> None:
        """ACK-89: what the farmer said about spraying, kept with the call for traceability (the planned time on the
        advisory call; the actual time, any deviation and the barrier on the check call). A deviation goes to the
        agronomist; a person is told only when the farmer did not understand the procedure (user, 10 Dec 2026)."""
        rec = {k: scrub(str(out.get(k) or "").strip())[:200] for k in ("deviation", "spray_notes")}
        for k in ("planned_spray_at", "spray_time"):    # a day and time only (scrub would take dates for numbers)
            t = str(out.get(k) or "").strip()[:25]
            rec[k] = t if re.fullmatch(r"[0-9A-Za-z :/.,-]+", t) and not re.search(r"\d{10}", t) else ""
        rec["barrier"] = barrier_of(out)
        if call_type == SPRAY_CHECK and str(out.get("sprayed") or "").strip().lower() in SPRAYED:
            rec["done"] = str(out["sprayed"]).strip().lower()
        rec = {k: v for k, v in rec.items() if v}
        if rec:
            self._update(ev["event_id"], spray=json.dumps(rec, ensure_ascii=False))
        name = CALL_NAMES.get(ev["event_type"], "Advisory call")
        try:
            if call_type == SPRAY_CHECK and str(out.get("sprayed") or "").strip().lower() == "yes" and rec.get("deviation"):
                self._service._alert("spray_deviation", ev["farmer_id"],
                                     f"{name}: sprayed differently from the advisory: {rec['deviation']}")
            not_understood = (call_type == PRESCRIPTION and str(out.get("understood") or "").strip().lower() == "no") or \
                             (call_type == SPRAY_CHECK and rec.get("barrier") == "did_not_understand")
            if not_understood:
                self._service._alert("advisory_not_understood", ev["farmer_id"],
                                     f"{name}: the farmer did not understand the advisory steps: please explain them")
        except Exception:
            pass

    @staticmethod
    def _advice_heard(packet: CallPacket, out: dict, told: bool) -> bool:
        """A product advisory: he understood. Plain advice (custom, or several plots in one call): understood or confirmed,
        or, one-way, played to the end."""
        understood = str(out.get("understood") or "").strip().lower()
        if packet.advisory_kind != "custom":
            return understood in ("yes", "after_repeat")
        return told or understood in ("yes", "after_repeat") or (
            not understood and str(out.get("acknowledged") or "").strip().lower() == "yes")

    def _plan_spray_check(self, ev: dict, out: dict | None = None, packet: CallPacket | None = None) -> datetime | None:
        """The "did you do it?" call of this advisory (when: _check_due). Planned once per
        advisory (its id is SC-<advisory event>); None when it was already planned. A farmer who has no products yet (out)
        and names no day is asked the morning after he will have them; not even that day said: not planned."""
        out, now = out or {}, self._now()
        day, at = _said_day(out.get("planned_spray_at"), now.date()), _said_at(out.get("planned_spray_at"), now.date())
        if day is None and str(out.get("procured") or "").strip().lower() == "no" and (packet is None or packet.advisory_kind != "custom"):
            if not _farmer_time(out):
                return None
            day = max(now, self._when_farmer_said(_farmer_time(out))).date()
        others = [(eid, p) for eid, p in self._group_of(ev["event_id"]) if eid != ev["event_id"]
                  and p.call_type in (PRESCRIPTION, FPO_READY) and p.follow_up]
        about = {"of": ev["event_id"], "round": 1}
        if others and packet is not None:                   # one call told several plots: one call asks about them
            about.update({"with": [eid for eid, _ in others], "text": f"Advice: {packet.advice_only or packet.prescription_text.removeprefix('Advice: ')}"[:6000]})
        return self._queue_check("SC-" + ev["event_id"], ev, day, at, about, [p.farmer_id for _, p in others])

    def _plan_again(self, ev: dict, out: dict) -> datetime | None:
        """Not done yet, and he said when he will: asked once more after that, FOLLOW_ROUNDS times in all. No
        new day said: a person decides, he is not rung every morning."""
        about = self._about(ev["event_id"])
        first = about.get("of") or ev["event_id"].removeprefix("SC-")
        n, day = int(about.get("round") or 1) + 1, _said_day(out.get("planned_spray_at"), self._now().date())
        if n > FOLLOW_ROUNDS or day is None:
            return None
        return self._queue_check(f"SC-{first}-{n}", ev, day, _said_at(out.get("planned_spray_at"), self._now().date()), {**about, "of": first, "round": n})

    def _advisory_running(self, farmer_id: str) -> bool:
        """An advisory call to this farmer is on the phone, or over with its result still to come (a check call about the older
        advisory rang 16 seconds after the newer one ended, 24 Dec 2026)."""
        types = [k for k, v in EVENT_CALLS.items() if v in (PRESCRIPTION, FPO_READY)]
        with self.lock:
            return self.db.execute("SELECT 1 FROM visit_calls WHERE farmer_id=? AND status='calling' AND COALESCE(simulated, 0)=? "
                                   f"AND event_type IN ({','.join('?' * len(types))}) LIMIT 1", (farmer_id, self._sim(), *types)).fetchone() is not None

    def _check_due(self, asked: datetime, day: date | None, at: dtime | None) -> datetime:
        """When to ask "did you do it?" (user, 23 Dec 2026). He gave a day and a time: spray_delay after it. Only a day: the
        morning after, because he may do it in the evening. Nothing: spray_delay after the call in which he was asked. With
        the setting on "next morning": the morning after his day, or after that call. Always inside the calling hours. The time he
        says counts with every wait, also a short one (user, 24 Dec 2026: he said 19:30 and was asked before it). A wait under
        an hour is for trying it out: without a clock time it counts from the advisory call, as in Testing mode."""
        if self.spray_delay and at is not None:
            return self._window_fit(max(asked, datetime.combine(day, at, tzinfo=asked.tzinfo)) + self.spray_delay)
        if self.spray_delay and (self.check_from_call or day is None or self.spray_delay < SHORT_CHECK):
            return self._window_fit(asked + self.spray_delay)
        return self._morning(max(day or asked.date(), asked.date()) + timedelta(days=1), asked.tzinfo)

    def _queue_check(self, sc_id: str, ev: dict, day: date | None, at: dtime | None, about: dict, others: list | None = None) -> datetime | None:
        now = self._now()
        due = self._check_due(now, day, at)
        stamp = now.isoformat(timespec="seconds")
        about = {**about, "day": day.isoformat() if day else "", "at": f"{at:%H:%M}" if at else ""}
        with self.lock:
            new = self.db.execute(
                "INSERT OR IGNORE INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, agronomist, "
                "status, call_state, updated_at, source, note, simulated, about) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (sc_id, stamp, "spray_check", ev["farmer_id"], ev["cycle_id"], ev["visit_id"], ev.get("agronomist") or "",
                 WAITING, CallState.SCHEDULED.value, stamp, "agrythm_connect", f"after the advisory call {about['of']}",
                 self._sim(), json.dumps(about, ensure_ascii=False))).rowcount
            who = [ev["farmer_id"], *(others or [])]        # an older advisory of the same plot is not asked about any more
            old = [r[0] for r in self.db.execute(
                "SELECT c.event_id FROM visit_calls c JOIN visit_retries r ON r.event_id=c.event_id WHERE r.status='pending' "
                f"AND c.event_type='spray_check' AND c.event_id<>? AND COALESCE(c.simulated, 0)=? AND c.farmer_id IN ({','.join('?' * len(who))})",
                (sc_id, self._sim(), *who)).fetchall()] if new == 1 else []
            for eid in old:
                self.db.execute("UPDATE visit_retries SET status='cancelled', note='a newer advisory' WHERE event_id=? AND status='pending'", (eid,))
            self.db.commit()
        if new != 1:
            return None
        for eid in old:
            self._safe_state(eid, CallState.CLOSED, "precheck_skipped: newer advisory")
            self._update(eid, status="cancelled", next_try_at="", next_action="Not called: the farmer heard a newer advisory")
        self.state_store.ensure_case(sc_id, source_table="visit_calls", farmer_id=ev["farmer_id"], call_date=stamp[:10],
                                     record_kind="spray_check", initial_state=CallState.SCHEDULED,
                                     reason="spray_check_planned", actor_id="system", actor_role="scheduler")
        self._queue(sc_id, 1, due, SPRAY_WAIT)
        self._update(sc_id, outcome=UNRESOLVED, next_try_at=due.isoformat(timespec="seconds"),
                     next_action=f"Follow-up: calling at {due:%d %b %H:%M} to ask whether it was done and how the crop looks")
        return due

    def push_sheet(self, now: datetime | None = None) -> int:
        """The answers still to be written in the agronomist's Google Sheet."""
        from .follow_sheet import push
        return push(self)

    def _sheet_due(self, event_id: str, call_type: str, packet: CallPacket) -> None:
        """This advisory's line in the agronomist's sheet has news. Real farmers and real calls only."""
        if call_type not in (PRESCRIPTION, SPRAY_CHECK) or packet.is_demo or not packet.follow_up or self._was_simulated(event_id):
            return
        about = self._about(event_id) if call_type == SPRAY_CHECK else {}
        ids = [about.get("of") or event_id, *(about.get("with") or [])]
        if call_type == PRESCRIPTION:
            ids += [eid for eid, p in self._group_of(event_id) if p.call_type in (PRESCRIPTION, FPO_READY)]
        for eid in dict.fromkeys(ids):
            self._update(eid, sheet="due", **({"about": json.dumps({"lead": event_id})} if call_type == PRESCRIPTION and eid != event_id else {}))

    # -- ACK-114: the incoming line ------------------------------------------------------------------------------------
    def _advisory_rows(self, farmer_id: str) -> list[str]:
        """The farmer's advisory calls of the last INBOUND_DAYS days that were placed at least once, newest first."""
        since = (self._now() - timedelta(days=INBOUND_DAYS)).isoformat(timespec="seconds")
        types = [k for k, v in EVENT_CALLS.items() if v == PRESCRIPTION]
        with self.lock:
            rows = self.db.execute(
                f"SELECT event_id FROM visit_calls WHERE farmer_id=? AND event_type IN ({','.join('?' * len(types))}) "
                "AND COALESCE(attempts, 0) > 0 AND received_at >= ? AND COALESCE(simulated, 0)=0 ORDER BY received_at DESC, rowid DESC",
                (farmer_id, *types, since)).fetchall()
        return [r[0] for r in rows]

    def advisory_for(self, farmer_id: str) -> str:
        """The advisory call the incoming line offers this farmer ('' when none): his newest recent one."""
        rows = self._advisory_rows(farmer_id)
        return rows[0] if rows else ""

    def blank_entry(self) -> dict:
        """The incoming line's columns for a caller with no advisory to hear (weather only, or an unknown number)."""
        return {**{k: "" for k in LINE_VARS}, "call_type": INBOUND, "identity_check": "yes",
                "now_text": format_now(self._now())}

    def inbound_entry(self, farmer_id: str) -> tuple[dict, str]:
        """(the advisory agent's variables for this caller, the advisory event offered or ''). The prescription is read
        again from the source, so a replaced advisory is never read out: only the newest approved text (ACK-114)."""
        base = self.blank_entry()
        rx = self.advisory_for(farmer_id)
        if not rx:
            return base, ""
        try:
            packet = self._packet(self._row(rx))
        except Exception:
            packet = None
        if packet is None or not packet.prescription_text.strip() or not (packet.consent and packet.active):
            return base, ""
        v = packet.variables(base["now_text"], self.send_observations, True)
        v.update(call_type=INBOUND, identity_check="yes", call_ref=rx if self.send_call_ref else "")
        return {**base, **{k: v.get(k, "") for k in (*LINE_VARS, "call_type", "identity_check", "now_text")}}, rx

    def on_inbound(self, farmer_id: str, context: str, res, out: dict, ended: datetime | None = None) -> str:
        """After a farmer rang the line: an incoming call about the advisory, or with something outside our limits, is
        listed as Incoming (IN-...) linked to the advisory, with one of the four outcomes. When he heard the advisory, the
        calls still waiting to read it are cancelled and the after-spray check is planned as after an advisory call.
        Returns the incoming row's id, or '' (a weather-only call). Never raises."""
        try:
            rx = context.split("|rx:", 1)[1] if "|rx:" in (context or "") else self.advisory_for(farmer_id)
            adv = self._row(rx) if rx else {}
            issue = scrub(str(out.get("farmer_issue") or "").strip())[:500]
            understood = str(out.get("understood") or "").strip().lower()
            procured = str(out.get("procured") or "").strip().lower()
            heard = bool(adv) and (understood in UNDERSTOOD or procured in ("yes", "no"))
            if not heard and not issue:
                return ""
            call_id = res.provider_call_id or ""
            in_id = "IN-" + hashlib.sha256(call_id.encode()).hexdigest()[:12]
            stamp = (ended or self._now()).astimezone(self._now().tzinfo).isoformat(timespec="seconds")   # Sarvam: UTC
            with self.lock:
                new = self.db.execute(
                    "INSERT OR IGNORE INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, "
                    "agronomist, farmer_name, status, updated_at, source, details, attempts) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (in_id, stamp, INBOUND_EVENT, farmer_id, adv.get("cycle_id") or "", adv.get("visit_id") or "",
                     adv.get("agronomist") or "", adv.get("farmer_name") or "", "calling", stamp, "incoming",
                     json.dumps({"advisory_event": rx} if adv else {}), 1)).rowcount
                self.db.commit()
            if new != 1:
                return in_id                                # already brought in
            self.state_store.ensure_case(in_id, source_table="visit_calls", farmer_id=farmer_id, call_date=stamp[:10],
                                         record_kind=INBOUND_EVENT, initial_state=CallState.CONNECTED,
                                         reason="inbound_call_connected", actor_id="system", actor_role="telephony")
            ev = self._row(in_id)
            outcome, next_action = classify(AttemptStatus.ANSWERED, out, INBOUND)
            transcript = out.get("transcript") or []
            self._update(in_id, call_id=call_id, duration_s=int(res.duration_s or 0),
                         understood=understood if understood in UNDERSTOOD else "", farmer_issue=issue,
                         callback_time=str(out.get("callback_time") or "")[:20],
                         summary=scrub(str(out.get("call_summary") or ""))[:1000],
                         transcript=json.dumps(transcript, ensure_ascii=False) if transcript else "")
            if heard:
                self._spray_record(ev, PRESCRIPTION, out)   # the planned spray time; a person told if not understood
            if outcome == ESCALATION:                       # outside our limits: a person solves it (user, 10 Dec 2026)
                self._safe_state(in_id, CallState.HUMAN_ESCALATION, "farmer_issue_reported")
                try:
                    self.state_store.route_to_awaiting_human(in_id, escalation_kind="agronomy",
                                                             agronomist_hint=adv.get("agronomist") or "", reason=issue[:300])
                    self._service._alert("incoming_escalation", farmer_id, f"Incoming call: {issue}")
                except Exception:
                    pass
            elif understood == "no" or (procured == "no" and understood not in HEARD):
                self._safe_state(in_id, CallState.CLARIFICATION_REQUIRED, "advisory_not_understood"
                                 if understood == "no" else "products_not_procured")
            else:
                self._safe_state(in_id, CallState.COMPLETED, "inbound_call_completed")
            if heard:
                next_action = self._advisory_heard(adv, farmer_id, res, out, understood, procured, outcome, next_action)
            self._finish(ev, "completed", outcome, next_action, write_back=False)
            return in_id
        except Exception:
            return ""

    def _advisory_heard(self, adv: dict, farmer_id: str, res, out: dict, understood: str, procured: str,
                        outcome: str, next_action: str) -> str:
        """The farmer heard his advisory on the incoming line: what was still waiting to read it is cancelled, and the
        advisory call itself takes the result (Trust AI is told), as if the advisory call had reached him."""
        rows = self._advisory_rows(farmer_id)
        if rows:
            with self.lock:
                n = self.db.execute(
                    f"UPDATE visit_retries SET status='cancelled', note='farmer rang back and heard the advisory' "
                    f"WHERE status IN ('pending','paused') AND COALESCE(error,'') <> ? AND event_id IN ({','.join('?' * len(rows))})",
                    (SPRAY_WAIT, *rows)).rowcount
                self.db.commit()
            if n:
                next_action = f"{next_action}; waiting advisory calls cancelled (farmer rang back)"
        if procured == "no" and understood not in HEARD:
            self._not_procured(adv, res, out)               # the products check as on the advisory call (GR-09, GR-10)
            return next_action
        if understood in UNDERSTOOD and (adv.get("status") != "completed" or adv.get("understood") not in ("yes", "after_repeat")):
            self._update(adv["event_id"], understood=understood, next_try_at="")
            self._safe_state(adv["event_id"], CallState.COMPLETED if understood != "no" else CallState.CLARIFICATION_REQUIRED,
                             "advisory_heard_on_incoming_call")
            self._finish(adv, "completed", outcome, f"{UNDERSTOOD[understood][1]} (heard on an incoming call)")
        if understood in ("yes", "after_repeat"):
            check_at = self._plan_spray_check(adv, out)
            if check_at:
                next_action = f"{next_action}; after-spray check call at {check_at:%d %b %H:%M}"
        return next_action

    def _callbacks(self, event_id: str) -> int:
        with self.lock:
            r = self.db.execute("SELECT callbacks FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
        return int((r[0] if r else 0) or 0)

    def _call_back(self, ev: dict, res, out: dict) -> str:
        """The farmer asked to be called back: the same call goes again at the time he gave, inside the call window
        (nothing usable: the next morning). Up to CALLBACK_MAX times per event (user, 9 Dec 2026)."""
        event_id = ev["event_id"]
        said = str(out.get("callback_time") or "").strip()
        transcript = out.get("transcript") or []
        self._update(event_id, call_id=res.provider_call_id or "", duration_s=int(res.duration_s or 0),
                     callbacks=self._callbacks(event_id) + 1,
                     acknowledged=str(out.get("acknowledged") or ""), callback_time=said[:20],
                     summary=scrub(str(out.get("call_summary") or ""))[:1000],
                     transcript=json.dumps(transcript, ensure_ascii=False) if transcript else "")
        due = self._when_farmer_said(said)
        self._queue(event_id, 1, due, FARMER_CALLBACK)
        self._safe_state(event_id, CallState.CLARIFICATION_REQUIRED, "farmer_asked_callback")
        self._safe_state(event_id, CallState.RETRY_SCHEDULED, f"farmer_asked_callback: {due:%d %b %H:%M}",
                         pending_retry_at=due.isoformat(timespec="seconds"))
        self._update(event_id, status=WAITING, outcome=FOLLOW_UP, next_try_at=due.isoformat(timespec="seconds"),
                     next_action=f"Farmer asked to be called back: calling again at {due:%d %b %H:%M}")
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
            self._service._alert("visit_data_missing", ev["farmer_id"], f"{CALL_NAMES.get(ev['event_type'], 'Observation call')}: {text}")
        except Exception:
            pass
        return self._finish(ev, "failed", ESCALATION, text, write_back=write_back)

    def _plan_retry(self, ev: dict, attempt_no: int, status: AttemptStatus, out: dict, error: str = "") -> datetime | None:
        """The time of the next attempt, or None when none is due. Gate 0 rules (service._plan_retry): not picked up,
        busy, or heard but not confirmed -> 30 min, then 1 hour (3 attempts); a provider failure -> once after 30 min;
        a network drop -> 5 min without counting, twice. A retry that would fall outside the call window (08:00 to 20:00)
        moves to the window's next start, the next morning (user, 9 Dec 2026); a "Did you spray?" call then stops. No retry once the farmer
        confirmed, reported a problem or asked for a time."""
        if str(out.get("farmer_issue") or "").strip() or str(out.get("callback_time") or "").strip():
            return None
        heard = str(out.get("acknowledged") or "").strip().lower() == "yes"
        if status is AttemptStatus.ANSWERED and heard:
            return None
        if status is AttemptStatus.ANSWERED and str(out.get("understood") or "").strip().lower() in UNDERSTOOD:
            return None
        if status is AttemptStatus.ANSWERED and str(out.get("sprayed") or "").strip().lower() in SPRAYED:
            return None        # ACK-83: the advisory was given and the farmer answered; not understood goes to a person
        with self.lock:
            earlier = [r[0] for r in self.db.execute("SELECT error FROM visit_retries WHERE event_id=?",
                                                     (ev["event_id"],)).fetchall()]
        drops = sum(1 for e in earlier if e == NETWORK_DROP) + (1 if error == NETWORK_DROP else 0)
        counted = attempt_no - min(drops, MAX_FREE_RETRIES)
        if error == NETWORK_DROP and drops <= MAX_FREE_RETRIES:
            minutes = NETWORK_RETRY_MIN                     # cut off: ring again soon, the attempt does not count
        else:
            if error == NETWORK_DROP or status in (AttemptStatus.NO_ANSWER, AttemptStatus.BUSY, AttemptStatus.ANSWERED):
                gaps = self.retry_gaps
            elif status is AttemptStatus.FAILED:
                gaps = getattr(self, "failure_retry_gaps", FAILURE_RETRY_GAPS_MIN)
            else:
                return None
            if counted >= self.max_attempts or counted > len(gaps):
                return None
            minutes = gaps[counted - 1]
        at = self._now() + timedelta(minutes=minutes)
        due = self._window_fit(at)                          # outside the window: its next start (user, 9 Dec)
        if ev["event_type"] == "spray_check" and due > at:  # not carried into the next morning: it rang together with
            return None                                     # that day's calls and was taken for one of them (user, 26 Dec 2026)
        self._queue(ev["event_id"], attempt_no + 1, due, error)
        return due

    def _retry_later(self, ev: dict, attempt_no: int, due: datetime, outcome: str, error: str = "", why: str = "") -> str:
        """This attempt is saved; the next one waits in visit_retries. Trust AI hears the result after the last one.
        The dashboard says why it was not reached (no answer, line busy...), as the provider reported it."""
        reason = why or "not reached"
        self._update(ev["event_id"], status=RETRYING, outcome=validate_outcome(outcome) or UNRESOLVED,
                     next_try_at=due.isoformat(timespec="seconds"),
                     next_action=f"{'Not finished' if reason == HUNG_UP else 'Not reached'} ({reason}): trying again at {due:%d %b %H:%M} (attempt {attempt_no} done)",
                     note=(f"{reason}" + (f": {error}" if error and error not in reason else ""))[:120])
        self._safe_state(ev["event_id"], CallState.RETRY_SCHEDULED, f"visit_retry_scheduled: due {due:%H:%M}",
                         pending_retry_at=due.isoformat(timespec="seconds"))
        self._tell_line(ev)
        return RETRYING

    # -- paused on the Settings page: no automatic call of that kind goes out; calls placed by hand still do ---------------
    @staticmethod
    def _kind(ev: dict) -> str:
        return "visits" if EVENT_CALLS.get(ev["event_type"], CALL_TYPE) == CALL_TYPE else "advisory"

    def _is_paused(self, ev: dict) -> bool:
        """Calls and messages of this kind both off: the call waits, so nothing is lost."""
        return self._kind(ev) in self.calls_off and self._kind(ev) in self.messages_off

    def _message_instead(self, ev: dict, packet: CallPacket, call_type: str, demo: bool) -> str:
        """Calls of this kind are off, messages on: the message goes now, at the time of the call, and no call follows."""
        if call_type == SPRAY_CHECK:
            what = "the after-spray check has no message"
        elif demo:
            what = "no message for a demo farmer"
        else:
            what = "message " + self._whatsapp_after(ev, packet, call_type, no_call=True)
        self._safe_state(ev["event_id"], CallState.CLOSED, "precheck_skipped: calls off in Settings")
        self._update(ev["event_id"], next_try_at="")
        return self._finish(ev, "skipped", UNRESOLVED, f"No call: calls are off in Settings ({what})")

    def _wait_paused(self, ev: dict, attempt_no: int, kind: str) -> str:
        """Kept as 'paused', which is not 'pending': it is not due, and does not keep the server awake."""
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO visit_retries VALUES(?,?,?,?,?,?)",
                            (ev["event_id"], attempt_no, self._now().isoformat(timespec="seconds"), "paused", "", kind or ""))
            self.db.commit()
        self._update(ev["event_id"], status=WAITING, outcome=UNRESOLVED, next_try_at="",
                     next_action="Paused in Settings: this call goes out when calls are resumed")
        return WAITING

    def resume_paused(self) -> int:
        """The calls of the kinds no longer paused go out now, or when the call window next opens."""
        due = self._window_fit(self._now())
        with self.lock:
            rows = self.db.execute("SELECT event_id, attempt_no FROM visit_retries WHERE status='paused'").fetchall()
        n = 0
        for event_id, attempt_no in rows:
            ev = self._row(event_id)
            if ev and not self._is_paused(ev):
                self._set_due(event_id, attempt_no, due, "Calls resumed")
                n += 1
        return n

    def fit_waiting(self) -> int:
        """The call window was changed: calls already planned outside the new one move into it."""
        with self.lock:
            rows = self.db.execute("SELECT event_id, attempt_no, due_at FROM visit_retries WHERE status='pending'").fetchall()
        n = 0
        for event_id, attempt_no, due_at in rows:
            try:
                at = datetime.fromisoformat(due_at)
            except (TypeError, ValueError):
                continue
            fit = self._window_fit(at)
            if fit != at:
                self._set_due(event_id, attempt_no, fit, "Call hours changed")
                n += 1
        return n

    def reschedule_delays(self) -> int:
        """Apply updated visit/advisory/spray delay settings to calls currently waiting on their initial delay."""
        with self.lock:
            rows = self.db.execute(
                "SELECT r.event_id, r.attempt_no, r.error, c.received_at FROM visit_retries r "
                "JOIN visit_calls c ON c.event_id=r.event_id "
                "WHERE r.status='pending' AND r.attempt_no=1 AND r.error IN (?,?,?)",
                (VISIT_DELAY, WAIT_FPO, SPRAY_WAIT),
            ).fetchall()
        n, now = 0, self._now()
        for event_id, attempt_no, kind, rec_at in rows:
            try:
                received = datetime.fromisoformat(rec_at) if rec_at else now
            except (TypeError, ValueError):
                received = now
            if kind == VISIT_DELAY:
                due = self._planned_time(received) if self.call_delay else self._window_fit(now)
            elif kind == SPRAY_WAIT:
                a = self._about(event_id)                  # the farmer's own day and time stay
                due = max(self._window_fit(now), self._check_due(
                    received, date.fromisoformat(a["day"]) if a.get("day") else None, dtime.fromisoformat(a["at"]) if a.get("at") else None))
            else:
                due = self._fpo_deadline(received) or self._window_fit(now)
            self._set_due(event_id, attempt_no, due, "Call delay changed")
            n += 1
        return n

    def _set_due(self, event_id: str, attempt_no: int, due: datetime, why: str) -> None:
        at = due.isoformat(timespec="seconds")
        with self.lock:
            self.db.execute("UPDATE visit_retries SET status='pending', due_at=? WHERE event_id=? AND attempt_no=?",
                            (at, event_id, attempt_no))
            self.db.commit()
        self._update(event_id, next_try_at=at, next_action=f"{why}: calling at {due:%d %b %H:%M}")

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
            n = self.db.execute("UPDATE visit_retries SET status='cancelled', note=? WHERE event_id=? AND status IN ('pending','paused')",
                                (note[:200], event_id)).rowcount
            self.db.commit()
        if not n:
            raise ValueError("this call is not waiting in the queue")
        self._safe_state(event_id, CallState.NO_ANSWER, f"cancelled: {note}"[:200], pending_retry_at="")
        self._update(event_id, next_try_at="")
        done = self._finish(ev, "cancelled", UNRESOLVED, note)
        self._settle_merged(event_id)                    # the other plots of that call are cancelled with it
        return done

    def cancel_for_farmer(self, farmer_id: str, by: str = "", reason: str = "") -> int:
        """Every waiting call of this one record is cancelled (the farmer was deleted in Trust AI). The farmer's other plots
        are other records: their calls still go, so a retry that also covers another plot is left alone."""
        with self.lock:
            ids = [r[0] for r in self.db.execute(
                "SELECT DISTINCT r.event_id FROM visit_retries r JOIN visit_calls c ON c.event_id=r.event_id "
                "WHERE c.farmer_id=? AND r.status IN ('pending','paused')", (farmer_id,))]
        done = 0
        for eid in ids:
            if any(other != eid and self._row(other).get("farmer_id") != farmer_id for other, _ in self._group_of(eid)):
                continue
            try:
                self.cancel(eid, by, reason)
                done += 1
            except (KeyError, ValueError):
                pass
        return done

    def cancel_all(self, by: str = "", reason: str = "") -> int:
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT DISTINCT event_id FROM visit_retries WHERE status IN ('pending','paused')")]
        count = 0
        for eid in ids:
            try:
                self.cancel(eid, by, reason)
                count += 1
            except (KeyError, ValueError):
                pass
        return count

    # -- T+1: reminder emails to the FPO while the bill is missing (MoM 13 Dec 2026) -------------------------------------
    def run_fpo_reminders(self, now: datetime | None = None) -> int:
        """Every 3 hours in working hours (06:00-21:00), an email to the FPO of each approved advisory still waiting for its
        bill, until the bill comes in or the deadline (21:00 on T+1) passes. Testing mode (a short wait in Settings): every
        minute, at any hour. Never the farmer's phone. Returns how many were sent."""
        now = now or self._now()
        testing = self.fpo_delay is not None and timedelta(0) < self.fpo_delay <= timedelta(minutes=30)
        gap = timedelta(minutes=1) if testing else FPO_REMIND_EVERY
        if not testing and not FPO_REMIND_HOURS[0] <= now.timetz().replace(tzinfo=None) <= FPO_REMIND_HOURS[1]:
            return 0
        with self.lock:
            rows = self.db.execute(
                "SELECT event_id, farmer_id, cycle_id, received_at, fpo_deadline, fpo_reminders, fpo_reminded_at "
                "FROM visit_calls WHERE event_type='prescription_approved' AND waited='fpo' AND status=? "
                "AND fpo_deadline IS NOT NULL AND fpo_deadline<>'' AND fpo_deadline>? AND COALESCE(simulated, 0)=?",
                (WAITING, now.isoformat(timespec="seconds"), self._sim())).fetchall()
        sent = 0
        for event_id, fid, cycle_id, received, deadline, count, last in rows:
            last_at = datetime.fromisoformat(last or received)
            if now - last_at < gap:
                continue
            with self.lock:                          # the bill came in: no more reminders
                billed = self.db.execute("SELECT 1 FROM visit_calls WHERE farmer_id=? AND cycle_id=? AND event_type='bill_ready' "
                                         "AND received_at>=? AND COALESCE(simulated, 0)=?", (fid, cycle_id, received, self._sim())).fetchone()
            if billed:
                continue
            note = self._remind_fpo(fid, datetime.fromisoformat(deadline))
            with self.lock:
                self.db.execute("UPDATE visit_calls SET fpo_reminders=?, fpo_reminded_at=? WHERE event_id=?",
                                ((count or 0) + (1 if note == "sent" else 0), now.isoformat(timespec="seconds"), event_id))
                self.db.commit()
            sent += note == "sent"
        return sent

    def _remind_fpo(self, fid: str, deadline: datetime) -> str:
        """One reminder email to the farmer's FPO (or the test address). Returns sent, or why not."""
        from .adapters.mailer import MailNotConfigured
        if self.trust_ai is None:
            return "no Trust AI"
        try:
            ctx = self.trust_ai.context(fid) or {}
        except Exception:
            return "Trust AI not reachable"
        to = getattr(self._service, "mail_test_to", "") or str(ctx.get("fpo_email") or "").strip()
        if not to:
            return "no FPO email"
        fpo, name, crop = ctx.get("fpo_operator") or "FPO", ctx.get("name") or fid, ctx.get("crop") or "crop"
        when = f"{deadline:%I:%M %p on %d %b %Y}".lstrip("0")
        subject = f"Reminder: upload the bill for {name} ({crop}) by {when}"
        body = (f"Dear {fpo},\n\nThe approved advisory for {name}'s {crop} is waiting for its products. Please upload the bill "
                f"or a photo of the products in the FPO Panel by {when}. This deadline cannot be extended.\n\nTeam Agrythm")
        import html as _html
        html = "<p>" + _html.escape(body).replace("\n\n", "</p><p>") + "</p>"
        try:
            self._service.mailer.send(to, subject, body, html)
        except MailNotConfigured:
            return "email not set up"
        except Exception as exc:
            return f"failed ({type(exc).__name__})"
        return "sent"

    def recover_interrupted(self, now: datetime | None = None) -> int:
        """A visit or advisory call still 'calling' after INTERRUPTED minutes, that this process is not placing, was on the
        phone when the server restarted (20 Dec 2026: a deploy in the middle of a farmer's call; it stayed 'calling' and
        blocked his next one). Sarvam is asked what happened: found, the call is finished from its record like any other. Not
        found, it is closed as failed, so a person can call again; nobody is dialled twice on a guess."""
        now = now or self._now()
        with self.lock:
            rows = self.db.execute("SELECT event_id, updated_at, attempts FROM visit_calls WHERE status='calling' AND event_type<>? "
                                   "AND COALESCE(simulated, 0)=0", (INBOUND_EVENT,)).fetchall()
        done = 0
        for event_id, at, attempts in rows:
            since = datetime.fromisoformat(at) if at else now
            if event_id in self._on_phone or now - since < INTERRUPTED:
                continue
            with self.lock:                                 # a retry that was ringing: it is over, whatever it gave
                self.db.execute("UPDATE visit_retries SET status='done', note='server restarted during the call' "
                                "WHERE event_id=? AND status='calling'", (event_id,))
                self.db.commit()
            find = getattr(self.dialler, "find_placed", None)
            try:
                res = find(event_id, since) if find is not None else None
            except Exception:
                continue                                    # Sarvam cannot be asked now: looked at again on the next tick
            if res is None and now - since < 2 * INTERRUPTED:
                continue
            if res is None:
                ev = self._row(event_id)
                self._safe_state(event_id, CallState.PROCESSING_FAILED, "interrupted: no call found at the provider")
                self._finish(ev, "failed", UNRESOLVED, "The server restarted during this call and no record of it was found: call the farmer again")
                continue
            self._found[event_id] = res
            self.process(event_id, int(attempts or 1))
            self._settle_merged(event_id)
            done += 1
        return done

    def run_due_retries(self, now: datetime | None = None) -> int:
        """Places the visit and advisory attempts whose time has come (retries, and first calls held until 05:00). Like
        Gate 0: one missed by more than 30 minutes is dropped, not placed late; the farmer is read and checked again
        first. Runs on every tick of the dashboard service. Returns how many calls were placed."""
        now = now or self._now()
        try:
            self.recover_interrupted(now)
        except Exception:
            pass
        with self.lock:
            # only the calls of the mode the switch is on: a real call waits while calls are simulated, and rings after
            due = self.db.execute("SELECT r.event_id, r.attempt_no, r.due_at, r.error FROM visit_retries r LEFT JOIN visit_calls c "
                                  "ON c.event_id=r.event_id WHERE r.status='pending' AND r.due_at<=? AND COALESCE(c.simulated, 0)=? "
                                  "ORDER BY r.due_at", (now.isoformat(timespec="seconds"), self._sim())).fetchall()
        placed = 0
        evening = [d for d in due if d[3] == EVENING]
        if evening:
            placed += self._run_evening(evening)
            due = [d for d in due if d[3] != EVENING]
        checks = [d for d in due if d[3] == SPRAY_WAIT]
        if len(checks) > 1:                                 # everyone called together is due the same morning (23 Dec 2026)
            placed += self._run_checks(checks)
            due = [d for d in due if d[3] != SPRAY_WAIT]
        for event_id, attempt_no, due_at, kind in due:
            with self.lock:                         # still waiting? one call rings for minutes: it may be cancelled meanwhile
                r = self.db.execute("SELECT status FROM visit_retries WHERE event_id=? AND attempt_no=?",
                                    (event_id, attempt_no)).fetchone()
            if not r or r[0] != "pending":
                continue
            ev = self._row(event_id)
            if not ev:
                self._retry_set(event_id, attempt_no, "dropped", "call record not found")
                continue
            if self._is_paused(ev):
                self._wait_paused(ev, attempt_no, kind)
                continue
            if kind in (DATA_WAIT, VISIT_DELAY, WAIT_FPO, PROCURE_CHECK, IN_WINDOW, FARMER_CALLBACK, SPRAY_WAIT):   # a re-check for missing data, or the planned call: run the call again
                self._retry_set(event_id, attempt_no, "done", "data checked again")
                if self.process(event_id, attempt_no) not in (WAITING, "skipped", "failed"):
                    placed += 1
                self._settle_merged(event_id)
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
            self._settle_merged(event_id)
            placed += 1
        return placed

    def _run_checks(self, rows: list) -> int:
        """The follow-up calls of one morning, call_lines at a time; two for one phone go one after the other."""
        from concurrent.futures import ThreadPoolExecutor
        by_phone: dict[str, list] = {}
        for event_id, attempt_no, _, kind in rows:
            ev = self._row(event_id)
            try:
                packet = self._packet(ev) if ev else None
            except Exception:
                packet = None
            by_phone.setdefault(re.sub(r"\D", "", (packet.phone if packet else "") or "")[-10:] or event_id, []).append((event_id, attempt_no, kind))

        def ring(calls) -> int:
            n = 0
            for event_id, attempt_no, kind in calls:
                with self.lock:                             # cancelled while the others were ringing?
                    r = self.db.execute("SELECT status FROM visit_retries WHERE event_id=? AND attempt_no=?", (event_id, attempt_no)).fetchone()
                ev = self._row(event_id)
                if not r or r[0] != "pending" or not ev:
                    continue
                if self._is_paused(ev):
                    self._wait_paused(ev, attempt_no, kind)
                    continue
                self._retry_set(event_id, attempt_no, "done", "follow-up call")
                n += int(self.process(event_id, attempt_no) not in (WAITING, "skipped", "failed"))
            return n

        with ThreadPoolExecutor(max_workers=min(self.call_lines, len(by_phone))) as pool:
            return sum(pool.map(ring, by_phone.values()))

    # -- the one call at the set time (CEO, 17 Dec 2026) ----------------------------------------------------------------
    def _run_evening(self, rows: list) -> int:
        """The calls held for the set time: grouped by the farmer's phone (all their plots, visit and advisory), one call
        per group, every group rung at the same time. The call is led by an advisory when there is one. An advisory to be
        played one-way is said exactly as written, so it is never joined: it is its own call, after the farmer's other one."""
        from concurrent.futures import ThreadPoolExecutor
        groups: dict[str, list] = {}
        for event_id, attempt_no, _, _ in rows:
            with self.lock:
                r = self.db.execute("SELECT status FROM visit_retries WHERE event_id=? AND attempt_no=?",
                                    (event_id, attempt_no)).fetchone()
            if not r or r[0] != "pending":
                continue
            ev = self._row(event_id)
            if not ev:
                self._retry_set(event_id, attempt_no, "dropped", "call record not found")
                continue
            self._retry_set(event_id, attempt_no, "done", "evening call")
            try:
                packet = self._packet(ev)
            except Exception:
                packet = None
            key = re.sub(r"\D", "", (packet.phone if packet else "") or "")[-10:] or ev["farmer_id"]
            groups.setdefault(key, []).append((event_id, attempt_no, ev, packet))

        def lead_of(items):
            rank = lambda it: (it[3] is not None and it[3].call_type in (PRESCRIPTION, FPO_READY)
                               and it[3].prescription_status == "approved",
                               it[2].get("occurred_at") or "")
            return max(items, key=rank)

        jobs = []
        for items in groups.values():
            alone = [it for it in items if it[3] is not None and self.one_way_ready and ow.message(it[3])]
            told = {(it[2]["farmer_id"], it[2]["cycle_id"]) for it in alone}
            rest = []
            for it in items:
                if it in alone:
                    continue
                if EVENT_CALLS.get(it[2]["event_type"]) == CALL_TYPE and (it[2]["farmer_id"], it[2]["cycle_id"]) in told:
                    self._safe_state(it[0], CallState.CLOSED, "precheck_skipped: advisory ready")      # as for every advisory
                    self._update(it[0], status="skipped", outcome=UNRESOLVED, next_try_at="", next_action=ADVISORY_FIRST)
                    continue
                rest.append(it)
            if not rest:
                jobs.append(alone)
                continue
            items, lead = rest, lead_of(rest)
            self._merged[lead[0]] = [(it[0], it[3]) for it in items if it[3] is not None]
            for it in items:
                if len(items) > 1 and self._waited_how(it[0]) == BATCH:
                    self._update(it[0], waited="evening")       # several plots: read out in one call. One alone: the usual product call
                if it[0] != lead[0]:
                    self._update(it[0], status=WAITING, next_action=f"In the evening call with the farmer's other plots ({lead[0]})")
            jobs.append([lead] + alone)                     # one after the other: it is one phone

        def ring(lead) -> int:
            try:
                status = self.process(lead[0], lead[1])
            except Exception:
                status = "failed"
            self._settle_merged(lead[0])
            return int(status not in (WAITING, "skipped", "failed"))

        if not jobs:
            return 0
        with ThreadPoolExecutor(max_workers=min(self.call_lines, len(jobs))) as pool:
            return sum(pool.map(lambda calls: sum(ring(c) for c in calls), jobs))

    def _group_of(self, lead_id: str) -> list:
        """The plots told in this lead call: kept in memory, and found again from the records after a restart, so a
        retry still carries every plot and settles them all (field test, 18 Dec 2026)."""
        if lead_id in self._merged:
            return self._merged[lead_id]
        with self.lock:
            rows = self.db.execute("SELECT event_id FROM visit_calls WHERE status=? AND next_action LIKE ?",
                                   (WAITING, f"In the evening call with the farmer's other plots ({lead_id})%")).fetchall()
        group = []
        for (eid,) in rows:
            ev = self._row(eid)
            try:
                pk = self._packet(ev) if ev else None
            except Exception:
                pk = None
            if pk is not None:
                group.append((eid, pk))
        if group:
            self._merged[lead_id] = group
        return group

    def _settle_merged(self, lead_id: str) -> None:
        """Once the lead call has its result, the other plots' records get the same one (they were in that call)."""
        group = self._group_of(lead_id)
        if not group:
            return
        cols = ("status", "outcome", "call_id", "acknowledged", "understood", "summary", "farmer_issue", "duration_s",
                "transcript", "spray")
        with self.lock:
            r = self.db.execute(f"SELECT {', '.join(cols)} FROM visit_calls WHERE event_id=?", (lead_id,)).fetchone()
        lead = dict(zip(cols, r)) if r else {}
        if not lead or lead.get("status") in (WAITING, RETRYING, "calling"):
            return                                          # still trying: settle when it ends
        self._merged.pop(lead_id, None)
        for eid, _ in group:
            if eid == lead_id:
                continue
            ev = self._row(eid)
            if not ev:
                continue
            self._update(eid, call_id=lead.get("call_id") or "", acknowledged=lead.get("acknowledged") or "",
                         understood=lead.get("understood") or "", summary=lead.get("summary") or "",
                         farmer_issue=lead.get("farmer_issue") or "", duration_s=lead.get("duration_s") or 0,
                         spray=lead.get("spray") or "",
                         transcript=lead.get("transcript") or "", next_try_at="")   # the same call: its words too
            self._safe_state(eid, CallState.CLOSED, f"told_in_evening_call: {lead_id}")
            self._finish(ev, lead.get("status") or "completed", lead.get("outcome") or UNRESOLVED,
                         f"Told in the evening call with the farmer's other plots ({lead_id})")

    def _finish(self, ev: dict, status: str, outcome: str, next_action: str, error: str = "", write_back: bool = True) -> str:
        note = (error or "")[:120]
        checked_outcome = validate_outcome(outcome) or UNRESOLVED
        self._update(ev["event_id"], status=status, outcome=checked_outcome, next_action=next_action[:300],
                     **({"note": note} if note else {}))
        if write_back and self.trust_ai is not None:
            self._write_back(ev["event_id"])
        self._tell_line(ev)
        return status

    def _tell_line(self, ev: dict) -> None:
        """ACK-114: after an observation or advisory call (answered, missed or retrying) the farmer may ring back: the
        incoming line learns who he is and what to offer."""
        if self.inbound_line and EVENT_CALLS.get(ev.get("event_type")) in (PRESCRIPTION, CALL_TYPE):
            try:
                self._service._refresh_inbound_later([ev["farmer_id"]])
            except Exception:
                pass

    def _write_back(self, event_id: str) -> None:
        if event_id.startswith(("SC-", "IN-")):
            return                                          # Agrythm Connect's own check or incoming call: nothing for Trust AI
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

    def _escalation_row(self, r) -> dict:
        cols = (
            "escalation_id", "case_id", "event_id", "decision_id", "idempotency_key",
            "guardrail_decision", "rule_ids", "reason", "farmer_question", "call_id",
            "transcript_ref", "farmer_id", "field_id", "farm_context",
            "assigned_owner", "assigned_role", "alert_sent", "email_status",
            "post_call_audit", "created_at",
        )
        d = dict(zip(cols, r))
        d["alert_sent"] = bool(d["alert_sent"])
        d["post_call_audit"] = bool(d["post_call_audit"])
        for k, default in (("rule_ids", "[]"), ("farm_context", "{}")):
            try:
                d[k] = json.loads(d[k] or default)
            except (ValueError, TypeError):
                d[k] = [] if default == "[]" else {}
        return d

    def _route_escalation_case(
        self,
        *,
        event_id: str,
        turn_no: int,
        farmer_id: str,
        agronomist_hint: str,
        reason: str,
        idempotency_key: str,
        now: str,
    ) -> tuple[str, str, str]:
        """Ensure an ACK-91 case enters S11 -> S12 Awaiting Human cleanly without duplicating or breaking outcomes."""
        parent = self.state_store.get_case(event_id)
        parent_state = parent["call_state"] if parent else ""
        if parent and parent_state in (
            CallState.SCHEDULED.value,
            CallState.CALLING.value,
            CallState.CONNECTED.value,
            CallState.CLARIFICATION_REQUIRED.value,
            CallState.HUMAN_ESCALATION.value,
            CallState.AWAITING_HUMAN.value,
        ):
            case_id = event_id
        else:
            esc_cid = f"ESC-{event_id}"
            existing_esc = self.state_store.get_case(esc_cid)
            if existing_esc and existing_esc["call_state"] in (CallState.RESOLVED.value, CallState.CLOSED.value):
                esc_cid = f"ESC-{event_id}-T{turn_no}"
            self.state_store.ensure_case(
                esc_cid,
                source_table="advisory_escalations",
                farmer_id=farmer_id,
                call_date=now[:10],
                parent_case_id=event_id,
                record_kind="advisory_escalation",
                initial_state=CallState.CONNECTED,
                reason=reason[:200] or "advisory_guardrail_escalated",
                actor_id="system",
                actor_role="agent",
                event_source="advisory_guardrail",
                correlation_id=event_id,
            )
            case_id = esc_cid

        cur = self.state_store.get_case(case_id)
        cur_state = cur["call_state"] if cur else ""
        prov_id = f"ack91:{event_id}:{idempotency_key}"[:120]
        if cur_state == CallState.SCHEDULED.value:
            self.state_store.transition(
                case_id, CallState.CONNECTED, reason="inbound_matched",
                actor_id="system", actor_role="system", event_source="advisory_guardrail",
            )
            cur_state = CallState.CONNECTED.value
        elif cur_state == CallState.CALLING.value:
            self.state_store.transition(
                case_id, CallState.CONNECTED, reason="farmer_answered",
                actor_id="system", actor_role="telephony", event_source="advisory_guardrail",
            )
            cur_state = CallState.CONNECTED.value
        if cur_state in (CallState.CONNECTED.value, CallState.CLARIFICATION_REQUIRED.value):
            self.state_store.transition(
                case_id,
                CallState.HUMAN_ESCALATION,
                reason=reason[:200] or "safety_gate_escalated",
                actor_id="system",
                actor_role="agent",
                event_source="advisory_guardrail",
                provider_event_id=f"{prov_id}:s11"[:120],
            )
            cur_state = CallState.HUMAN_ESCALATION.value
        if cur_state == CallState.HUMAN_ESCALATION.value:
            self.state_store.route_to_awaiting_human(
                case_id,
                escalation_kind="agronomy",
                agronomist_hint=agronomist_hint,
                reason=reason[:300] or "Advisory guardrail escalation",
                actor_id="system",
                actor_role="agent",
                event_source="advisory_guardrail",
                provider_event_id=f"{prov_id}:s12"[:120],
            )
        final_case = self.state_store.get_case(case_id) or {}
        return case_id, final_case.get("assigned_owner", ""), final_case.get("assigned_role", "")

    def _record_ack91_escalation(
        self,
        *,
        event_id: str,
        case_id: str | None = None,
        decision_id: int | None,
        idempotency_key: str,
        guardrail_decision: str,
        rule_ids: list[str],
        reason: str,
        farmer_question: str,
        call_id: str,
        transcript: list | str,
        farmer_id: str,
        field_id: str,
        farm_context: dict,
        agronomist_hint: str,
        farmer_name: str = "",
        turn_no: int = 1,
        post_call_audit: bool = False,
    ) -> dict:
        """Persist ACK-91 escalation idempotently, route owner, and dispatch configured alerts once."""
        idem = str(idempotency_key or "").strip()[:120] or f"esc-{turn_no}"
        esc_cols = (
            "escalation_id, case_id, event_id, decision_id, idempotency_key, "
            "guardrail_decision, rule_ids, reason, farmer_question, call_id, "
            "transcript_ref, farmer_id, field_id, farm_context, "
            "assigned_owner, assigned_role, alert_sent, email_status, post_call_audit, created_at"
        )
        with self.lock:
            existing = self.db.execute(
                f"SELECT {esc_cols} FROM advisory_escalations WHERE event_id=? AND idempotency_key=?",
                (event_id, idem),
            ).fetchone()
        if existing:
            return {**self._escalation_row(existing), "duplicate": True}

        now = self._now().isoformat(timespec="seconds")
        target_case = case_id
        if target_case:
            assigned_case = self.state_store.get_case(target_case) or {}
            owner = assigned_case.get("assigned_owner", "")
            role = assigned_case.get("assigned_role", "")
        else:
            target_case, owner, role = self._route_escalation_case(
                event_id=event_id,
                turn_no=turn_no,
                farmer_id=farmer_id,
                agronomist_hint=agronomist_hint,
                reason=reason,
                idempotency_key=idem,
                now=now,
            )

        transcript_ref = f"/api/calls/{call_id}" if call_id else f"/api/visit-calls/{event_id}"
        if isinstance(transcript, list) and transcript:
            transcript_ref += f"#turns={len(transcript)}"
        elif isinstance(transcript, str) and transcript.strip():
            transcript_ref += f"#turn={turn_no}"

        alert_sent = 0
        email_status = "skipped: mail_test_to not set"
        who = farmer_name or farmer_id
        owner_tag = owner or "Unassigned Ops"
        alert_text = f"Advisory escalation ({target_case}) for {who} [{field_id or 'plot'} -> {owner_tag}]: {reason[:160]}"
        if hasattr(self._service, "_alert"):
            self._service._alert("advisory_escalation", farmer_id, alert_text)
            alert_sent = 1
        recipient = getattr(self._service, "mail_test_to", "")
        mailer = getattr(self._service, "mailer", None)
        if recipient and mailer is not None:
            subj = f"[Agrythm Escalation {target_case}] {who} -> {owner_tag}"
            body = (
                f"Case ID: {target_case}\n"
                f"Assigned Owner: {owner_tag} ({role or 'owner'})\n"
                f"Farmer: {who} ({farmer_id})\n"
                f"Field/Plot: {field_id or 'unspecified'}\n"
                f"Call Ref: {call_id or event_id}\n"
                f"Transcript Ref: {transcript_ref}\n"
                f"Guardrail Rules: {', '.join(rule_ids) if rule_ids else guardrail_decision}\n"
                f"Farmer Question: {farmer_question}\n"
                f"Reason: {reason}\n"
            )
            html = f"<pre>{body}</pre>"
            try:
                mailer.send(recipient, subj, body, html)
                email_status = "sent"
            except Exception as exc:
                email_status = f"failed: {getattr(exc, 'safe_text', type(exc).__name__)}"[:80]

        with self.lock:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO advisory_escalations("
                "case_id, event_id, decision_id, idempotency_key, guardrail_decision, rule_ids, "
                "reason, farmer_question, call_id, transcript_ref, farmer_id, field_id, farm_context, "
                "assigned_owner, assigned_role, alert_sent, email_status, post_call_audit, created_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    target_case,
                    event_id,
                    decision_id,
                    idem,
                    guardrail_decision,
                    json.dumps(rule_ids, ensure_ascii=False),
                    reason[:1000],
                    farmer_question[:1000],
                    call_id[:120],
                    transcript_ref[:300],
                    farmer_id[:80],
                    field_id[:80],
                    json.dumps(farm_context, ensure_ascii=False),
                    owner[:120],
                    role[:60],
                    alert_sent,
                    email_status[:120],
                    1 if post_call_audit else 0,
                    now,
                ),
            )
            inserted = cur.rowcount == 1
            self.db.commit()
            stored = self.db.execute(
                f"SELECT {esc_cols} FROM advisory_escalations WHERE event_id=? AND idempotency_key=?",
                (event_id, idem),
            ).fetchone()
        return {**self._escalation_row(stored), "duplicate": not inserted}

    def _audit_ctx(self, ev: dict, packet: CallPacket) -> dict:
        """Build full advisory context (including structured prescription items) for post-call guardrail audit."""
        base = {
            "farmer_id": packet.farmer_id,
            "name": packet.name,
            "crop": packet.crop,
            "village": packet.village,
            "district": packet.district,
            "agronomist": packet.agronomist,
            "prescription_id": packet.prescription_id,
            "prescription_status": packet.prescription_status,
            "prescription_text": packet.prescription_text,
        }
        if self.trust_ai is not None:
            try:
                raw = self.trust_ai.context(ev["farmer_id"]) or {}
                return {**base, **raw}
            except Exception:
                return base
        if self.farmers is not None:
            try:
                prof = self.farmers.get_profile(ev["farmer_id"])
                rx = prof.advisory if prof else None
                if prof and rx:
                    return {
                        **base,
                        "field_id": getattr(prof.farm, "plot_id", "") if prof.farm else "",
                        "prescription_id": rx.advisory_id or packet.prescription_id,
                        "prescription_status": rx.status or packet.prescription_status,
                        "prescription_approved_by": rx.approved_by or prof.agronomist or packet.agronomist,
                        "prescription_notes": rx.notes or "",
                        "prescription_items": [dict(it) for it in (rx.items or ()) if isinstance(it, dict)],
                    }
            except Exception:
                pass
        return base

    def _audit_completed_transcript(self, event_id: str, ev: dict, ctx: dict, call_id: str, transcript: list) -> None:
        """Post-call audit fallback when telephony (Sarvam) spoke autonomously without pre-speech hooks."""
        if ctx.get("plain_advice"):                      # a custom advisory, or the one evening call: no product steps to
            wrong = _amount_not_approved(transcript, ctx["plain_advice"])       # check against, only the amounts said
            if not wrong:
                return
        rx = {
            "prescription_id": ctx.get("prescription_id") or "",
            "status": ctx.get("prescription_status") or "",
            "farmer_id": ctx.get("farmer_id") or ev["farmer_id"],
            "field_id": ctx.get("field_id") or "",
            "approved_by": ctx.get("prescription_approved_by") or ev["agronomist"] or ctx.get("agronomist") or "",
            "notes": ctx.get("prescription_notes") or "",
            "harvest_waiting_period": ctx.get("prescription_harvest_waiting_period") or "",
            "items": ctx.get("prescription_items") or [],
        }
        last_farmer = ""
        for idx, turn in enumerate(transcript, start=1):
            if not isinstance(turn, dict):
                continue
            speaker = str(turn.get("speaker") or "").strip().lower()
            text = str(turn.get("text") or "").strip()
            if not text:
                continue
            if speaker in ("farmer", "user", "caller"):
                last_farmer = text
                continue
            if speaker in ("agent", "bot", "assistant", "sarvam"):
                if ctx.get("plain_advice"):
                    if wrong not in text:
                        continue
                    res = SimpleNamespace(decision="Escalate", rule_ids=["GR-02"],
                                          reason=f"The agent said '{wrong}', which is not in the approved advice.")
                else:
                    res = evaluate_advisory_reply(
                        text,
                        rx,
                        farmer_utterance=last_farmer,
                        expected_farmer_id=ev["farmer_id"],
                        expected_field_id=str(rx.get("field_id") or ""),
                        agronomist_name=ev["agronomist"] or ctx.get("agronomist") or "",
                    )
                if res.decision == "Escalate":
                    self._record_ack91_escalation(
                        event_id=event_id,
                        decision_id=None,
                        idempotency_key=f"postcall-audit-{event_id}-t{idx}",
                        guardrail_decision=res.decision,
                        rule_ids=res.rule_ids,
                        reason=f"Post-call transcript audit: {res.reason}",
                        farmer_question=last_farmer or text,
                        call_id=call_id,
                        transcript=transcript,
                        farmer_id=ev["farmer_id"],
                        field_id=str(rx.get("field_id") or ""),
                        farm_context={
                            "cycle_id": ev.get("cycle_id") or "",
                            "visit_id": ev.get("visit_id") or "",
                            "field_id": rx.get("field_id") or "",
                            "crop": ctx.get("crop") or "",
                            "village": ctx.get("village") or ctx.get("district") or "",
                            "prescription_id": rx.get("prescription_id") or "",
                        },
                        agronomist_hint=ev.get("agronomist") or ctx.get("agronomist") or "",
                        farmer_name=ctx.get("name") or "",
                        turn_no=idx,
                        post_call_audit=True,
                    )
                    break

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
        language: str = "",
        registered_caller: bool = True,
        alternate_phone_verified: bool | None = None,
        third_party_caller: bool = False,
        farmer_absent_at_visit: bool = False,
        procurement_confirmed: bool | None = None,
        procurement_attempts: int = 0,
        procurement_gate_required: bool = False,
        callback_window: str = "",
        owner_name: str = "",
    ) -> dict:
        """Validate one proposed agent reply pre-speech and record Approved / Clarify / Escalate idempotently.

        When the decision is Escalate, routes ACK-91 human escalation (S11 -> S12 Awaiting Human),
        assigns an owner via existing routing, persists question/transcript/plot context idempotently,
        and dispatches configured alerts.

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
                "SELECT event_id, farmer_id, cycle_id, visit_id, agronomist, event_type, call_id, farmer_name, transcript "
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
                row_d = self._decision_row(existing)
                esc_existing = self.db.execute(
                    "SELECT escalation_id, case_id, event_id, decision_id, idempotency_key, "
                    "guardrail_decision, rule_ids, reason, farmer_question, call_id, "
                    "transcript_ref, farmer_id, field_id, farm_context, "
                    "assigned_owner, assigned_role, alert_sent, email_status, post_call_audit, created_at "
                    "FROM advisory_escalations WHERE event_id=? AND (idempotency_key=? OR decision_id=?)",
                    (event_id, row_d["idempotency_key"], row_d["decision_id"]),
                ).fetchone()
                out = {**row_d, "duplicate": True}
                if esc_existing:
                    out["escalation"] = {**self._escalation_row(esc_existing), "duplicate": True}
                return out

        ev = dict(zip(
            ("event_id", "farmer_id", "cycle_id", "visit_id", "agronomist", "event_type", "call_id", "farmer_name", "transcript"),
            ev_row,
        ))
        ctx: dict = {}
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
        agro_hint = ev["agronomist"] or str(rx.get("approved_by") or "") or str(ctx.get("agronomist") or "")
        result = evaluate_advisory_reply(
            proposed_reply,
            rx,
            farmer_utterance=farmer_utterance,
            expected_farmer_id=ev["farmer_id"],
            expected_field_id=field_id or str(rx.get("field_id") or ""),
            agronomist_name=agro_hint,
            owner_name=owner_name,
            callback_window=callback_window,
            language=language or str(ctx.get("language") or "en"),
            registered_caller=registered_caller,
            alternate_phone_verified=alternate_phone_verified,
            third_party_caller=third_party_caller,
            farmer_absent_at_visit=farmer_absent_at_visit,
            procurement_confirmed=procurement_confirmed,
            procurement_attempts=procurement_attempts,
            procurement_gate_required=procurement_gate_required,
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
        row_out = self._decision_row(stored)
        row_out["rule_ids"] = list(result.rule_ids)
        row_out["duplicate"] = not inserted

        if result.decision == "Escalate":
            resolved_field = field_id or str(rx.get("field_id") or "")
            farm_ctx = {
                "cycle_id": ev.get("cycle_id") or "",
                "visit_id": ev.get("visit_id") or "",
                "field_id": resolved_field,
                "crop": ctx.get("crop") or "",
                "village": ctx.get("village") or ctx.get("district") or "",
                "prescription_id": rx.get("prescription_id") or "",
            }
            esc = self._record_ack91_escalation(
                event_id=event_id,
                decision_id=row_out["decision_id"],
                idempotency_key=row_out["idempotency_key"],
                guardrail_decision=result.decision,
                rule_ids=result.rule_ids,
                reason=result.reason,
                farmer_question=str(farmer_utterance or proposed_reply or "")[:1000],
                call_id=cid,
                transcript=ev.get("transcript") or "",
                farmer_id=ev["farmer_id"],
                field_id=resolved_field,
                farm_context=farm_ctx,
                agronomist_hint=owner_name or agro_hint,
                farmer_name=ev.get("farmer_name") or ctx.get("name") or "",
                turn_no=row_out["turn_no"],
                post_call_audit=False,
            )
            row_out["escalation"] = esc
        return row_out

    # -- what the dashboard reads -------------------------------------------------------------------------------------
    def calls(self, limit: int = 100) -> list[dict]:
        cols = ("event_id", "received_at", "event_type", "farmer_id", "farmer_name", "cycle_id", "visit_id", "agronomist", "status", "outcome",
                "call_state", "acknowledged", "farmer_issue", "callback_time", "summary", "next_action", "call_id", "duration_s", "note",
                "written_back", "updated_at", "source", "packet", "attempts", "next_try_at", "transcript", "understood", "spray", "waited",
                "weather", "script", "one_way")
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
            try:                                         # the script read out on an observation call, with the packet
                script = json.loads(item.pop("script") or "{}")
            except ValueError:
                script = {}
            if item["packet"]:
                item["packet"]["one_way"] = bool(item["one_way"])
            if item["packet"] and (script.get("text") or script.get("error")):
                item["packet"]["script"] = {k: script[k] for k in ("text", "text_en", "error") if script.get(k)}
            try:                                         # ACK-89: planned and actual spray time, deviation, barrier
                item["spray"] = json.loads(item["spray"]) if item.get("spray") else {}
            except ValueError:
                item["spray"] = {}
            try:                                         # the weather told on this call, {} when none was
                item["weather"] = json.loads(item["weather"]) if item.get("weather") else {}
            except ValueError:
                item["weather"] = {}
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
