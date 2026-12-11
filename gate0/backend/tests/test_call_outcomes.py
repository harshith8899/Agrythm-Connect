"""Tests for Jira ACK-75: 4 standard call outcomes, model/DB constraints, retry ordering, and migration."""
import sqlite3

from weathercall import db
from datetime import date, datetime, timedelta

import pytest

from weathercall.adapters.local import InMemoryFarmerSource, SQLiteLedger
from weathercall.adapters.mock import MockTelephony, MockVoice, MockWeather
from weathercall.config import Settings
from weathercall.contracts import (
    AttemptStatus, CallOutcome, CallRequest, FarmerContext, FarmerDayResult,
    FinalResult, Language, ProviderCallResult, parse_call_outcome,
)
from weathercall.db import classify_call_outcome, migrate_call_outcomes
from weathercall.engine import Ports, process_request
from weathercall.service import DashboardService, IST

D = date(2026, 12, 4)
T0 = datetime(2026, 12, 4, 9, 0, tzinfo=IST)
HEAD = "Farmer ID,Farmer Name,Mobile Number,Village,District,State,Preferred Calling Language,Call Consent,Active\n"
ONE = HEAD + "F1,Ramesh,9876543210,Mandya,Mandya,Karnataka,Kannada,Yes,Yes\n"
A = AttemptStatus


class ScriptedDialler:
    mode, live = "scripted", False

    def __init__(self, statuses, understood="yes", callback="", stop="no"):
        self.statuses = list(statuses)
        self.understood = list(understood) if isinstance(understood, (list, tuple)) else [understood] * 10
        self.callback = callback
        self.stop = stop
        self.calls = []

    def place(self, phone, language_name, variables):
        idx = len(self.calls)
        self.calls.append((phone, language_name, variables))
        st = self.statuses[idx] if idx < len(self.statuses) else self.statuses[-1]
        return ProviderCallResult(st, provider_call_id=f"A{idx + 1}", duration_s=30 if st is A.ANSWERED else 0)

    def outputs(self, attempt_id):
        idx = int(attempt_id[1:]) - 1
        return {
            "call_summary": "Summary",
            "callback_time": self.callback,
            "understood_weather": self.understood[idx] if idx < len(self.understood) else "yes",
            "stop_calls_requested": self.stop,
            "transcript": [{"speaker": "Agent", "text": "Namaskara"}, {"speaker": "Farmer", "text": "Haudu"}],
        }


def make_svc(tmp_path, dialler, now_fn=None, name="ack75.db"):
    svc = DashboardService(str(tmp_path / name), dialler=dialler, env={"GATE0_WEATHER": "mock"}, now=now_fn or (lambda: T0))
    svc.async_inbound = False
    return svc


# ---- Model & SQL constraint tests ------------------------------------------------------------------------------------
def test_call_outcome_enum_and_single_outcome_validation():
    assert [o.value for o in CallOutcome] == [
        "Completed", "Follow-up Required", "Human Escalation", "Unresolved",
    ]
    assert parse_call_outcome("Completed") is CallOutcome.COMPLETED
    for bad in ("", "completed", "Completed, Unresolved", "Answered", "Unknown", None):
        with pytest.raises(ValueError):
            parse_call_outcome(bad)
    with pytest.raises(ValueError):
        FarmerDayResult("F1", D, FinalResult.ANSWERED, 1, outcome="Completed, Follow-up Required")


def test_db_check_constraint_rejects_invalid_or_multiple_outcomes(tmp_path):
    svc = make_svc(tmp_path, ScriptedDialler([A.ANSWERED]))
    with pytest.raises(db.IntegrityError):
        svc.db.execute(
            "INSERT INTO dash_results(farmer_id, call_date, status, outcome, updated_at) "
            "VALUES('F1', '2026-12-04', 'answered', 'Completed, Unresolved', '2026-12-04T09:00:00')"
        )
    ledger = SQLiteLedger(str(tmp_path / "ledger.db"))
    with pytest.raises(db.IntegrityError):
        ledger.db.execute(
            "INSERT INTO day_results(farmer_id, call_date, result, attempts, skip_reason, outcome) "
            "VALUES('F1', '2026-12-04', 'answered', 1, NULL, 'InvalidOutcome')"
        )


# ---- Mapping rules: all 4 outcomes, escalation precedence, answered-only --------------------------------------------
def test_mapping_covers_all_four_outcomes_escalation_precedence_and_answered_only():
    # Completed requires recorded evidence of purpose achieved
    assert classify_call_outcome("answered", understood_weather="yes") is CallOutcome.COMPLETED
    # Old answered-only record without confirmation/follow-up/escalation -> Unresolved
    assert classify_call_outcome("answered", understood_weather="") is CallOutcome.UNRESOLVED
    assert classify_call_outcome("answered", understood_weather="no") is CallOutcome.UNRESOLVED
    assert classify_call_outcome("answered", understood_weather="unclear") is CallOutcome.UNRESOLVED
    assert classify_call_outcome("answered", understood_weather="no_response") is CallOutcome.UNRESOLVED
    assert classify_call_outcome("answered", understood_weather="declined") is CallOutcome.UNRESOLVED
    # Farmer-requested callback or explicit follow-up -> Follow-up Required
    assert classify_call_outcome("answered", callback_time="17:30") is CallOutcome.FOLLOW_UP_REQUIRED
    assert classify_call_outcome("answered", has_callback=True) is CallOutcome.FOLLOW_UP_REQUIRED
    assert classify_call_outcome("answered", follow_up_action="check later") is CallOutcome.FOLLOW_UP_REQUIRED
    # Escalation takes precedence over follow-up and completion
    assert classify_call_outcome(
        "answered", understood_weather="yes", stop_calls_requested="yes", callback_time="17:30", has_callback=True,
    ) is CallOutcome.HUMAN_ESCALATION
    assert classify_call_outcome(
        "answered", callback_time="17:30", escalation_requested=True,
    ) is CallOutcome.HUMAN_ESCALATION
    # Unanswered / failed / skipped -> Unresolved
    for st in ("no_answer", "busy", "failed", "error", "skipped"):
        assert classify_call_outcome(st) is CallOutcome.UNRESOLVED
    # Open conversation (retry pending or live) -> None
    assert classify_call_outcome("no_answer", retry_pending=True) is None
    assert classify_call_outcome("failed", retry_pending=True) is None
    assert classify_call_outcome("answered", understood_weather="yes", live=True) is None


# ---- Service flows: all 4 outcomes, retry vs callback distinction, E2E retry -> Completed ---------------------------
def test_e2e_retry_unanswered_keeps_outcome_empty_then_retry_succeeds_as_completed(tmp_path):
    clock = {"now": T0}
    svc = make_svc(tmp_path, ScriptedDialler([A.NO_ANSWER, A.ANSWERED], understood=["", "yes"]), now_fn=lambda: clock["now"])
    svc.import_csv(ONE)
    svc.fire(D)

    # Attempt 1 unanswered & retry queued: outcome must stay empty (NULL in DB, "" in API)
    c = svc.calls()[0]
    assert c["status"] == "Retrying"
    assert c["outcome"] == ""
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] is None
    assert svc.db.execute("SELECT outcome FROM day_results WHERE farmer_id='F1'").fetchone()[0] is None

    # Attempt 2 (retry) succeeds and farmer confirms understanding -> Completed
    clock["now"] = T0 + timedelta(minutes=30)
    assert svc.run_due_retries() == 1
    c = svc.calls()[0]
    assert c["status"] == "Completed"
    assert c["outcome"] == "Completed"
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] == "Completed"
    assert svc.db.execute("SELECT outcome FROM day_results WHERE farmer_id='F1'").fetchone()[0] == "Completed"


def test_intermediate_provider_failure_with_pending_retry_does_not_leave_stale_unresolved(tmp_path):
    clock = {"now": T0}
    svc = make_svc(tmp_path, ScriptedDialler([A.FAILED, A.ANSWERED], understood=["", "yes"]), now_fn=lambda: clock["now"])
    svc.import_csv(ONE)
    svc.fire(D)

    # _store_outcome saved attempt before _plan_retry; outcome must still be NULL because retry is pending
    assert svc.calls()[0]["status"] == "Retrying"
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] is None
    assert svc.db.execute("SELECT outcome FROM day_results WHERE farmer_id='F1'").fetchone()[0] is None

    clock["now"] = T0 + timedelta(minutes=30)
    assert svc.run_due_retries() == 1
    assert svc.calls()[0]["outcome"] == "Completed"


def test_exhausted_retry_sequence_ends_as_unresolved(tmp_path):
    clock = {"now": T0}
    svc = make_svc(tmp_path, ScriptedDialler([A.NO_ANSWER, A.BUSY, A.NO_ANSWER]), now_fn=lambda: clock["now"])
    svc.import_csv(ONE)
    svc.fire(D)
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] is None

    clock["now"] = T0 + timedelta(minutes=30)
    svc.run_due_retries()
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] is None

    clock["now"] = T0 + timedelta(minutes=90)
    svc.run_due_retries()
    c = svc.calls()[0]
    assert c["status"] == "Unanswered"
    assert c["outcome"] == "Unresolved"
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] == "Unresolved"
    assert svc.db.execute("SELECT outcome FROM day_results WHERE farmer_id='F1'").fetchone()[0] == "Unresolved"


def test_missed_and_dropped_retries_finalize_outcome_as_unresolved(tmp_path):
    clock = {"now": T0}
    svc = make_svc(tmp_path, ScriptedDialler([A.NO_ANSWER]), now_fn=lambda: clock["now"])
    svc.import_csv(ONE)
    svc.fire(D)
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] is None

    # Miss grace window (>30 min past due)
    clock["now"] = T0 + timedelta(minutes=70)
    assert svc.run_due_retries() == 0
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] == "Unresolved"
    assert svc.db.execute("SELECT outcome FROM day_results WHERE farmer_id='F1'").fetchone()[0] == "Unresolved"


def test_farmer_requested_callback_finishes_original_interaction_as_follow_up_required(tmp_path):
    svc = make_svc(tmp_path, ScriptedDialler([A.ANSWERED], understood="no_response", callback="17:30"))
    svc.import_csv(ONE)
    svc.fire(D)

    # Farmer requested a callback: no automatic retry, original conversation finishes as Follow-up Required
    assert svc.db.execute("SELECT COUNT(*) FROM dash_retries").fetchone()[0] == 0
    assert svc.db.execute("SELECT status FROM dash_callbacks WHERE farmer_id='F1'").fetchone()[0] == "pending"
    c = svc.calls()[0]
    assert c["status"] == "Callback Scheduled"
    assert c["outcome"] == "Follow-up Required"
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] == "Follow-up Required"
    assert svc.db.execute("SELECT outcome FROM day_results WHERE farmer_id='F1'").fetchone()[0] == "Follow-up Required"


def test_human_escalation_takes_precedence_over_follow_up_in_service(tmp_path):
    svc = make_svc(tmp_path, ScriptedDialler([A.ANSWERED], understood="yes", callback="17:30", stop="yes"))
    svc.import_csv(ONE)
    svc.fire(D)

    c = svc.calls()[0]
    assert c["outcome"] == "Human Escalation"
    assert svc.db.execute("SELECT outcome FROM dash_results WHERE farmer_id='F1'").fetchone()[0] == "Human Escalation"
    assert svc.db.execute("SELECT outcome FROM day_results WHERE farmer_id='F1'").fetchone()[0] == "Human Escalation"


def test_engine_sets_unresolved_when_no_confirmation_evidence_exists():
    farmers = [
        FarmerContext("F1", "Ramesh", Language.HI, "Mandya", 12.5, 76.9, True, True, "9876543210"),
        FarmerContext("F2", "Savitha", Language.KN, "Mysuru", 12.5, 76.9, False, True, "9876543211"),
    ]
    ports = Ports(
        InMemoryFarmerSource(farmers), SQLiteLedger(), MockWeather(), MockVoice(),
        MockTelephony({"9876543210": [A.ANSWERED]}),
    )
    r1 = process_request(CallRequest("F1", D), ports, Settings())
    r2 = process_request(CallRequest("F2", D), ports, Settings())
    assert r1.outcome is CallOutcome.UNRESOLVED
    assert r2.outcome is CallOutcome.UNRESOLVED


# ---- Pre-change DB migration & verification query --------------------------------------------------------------------
def test_migration_on_pre_change_db_and_idempotent_rerun(tmp_path):
    db_path = tmp_path / "pre_ack75.db"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE dash_results(
          farmer_id TEXT, call_date TEXT, status TEXT, note TEXT, weather TEXT, attempt_id TEXT, mode TEXT,
          language TEXT, duration_s INT, call_summary TEXT, callback_time TEXT, understood_weather TEXT,
          stop_calls_requested TEXT, transcript TEXT, updated_at TEXT, PRIMARY KEY(farmer_id, call_date));
        CREATE TABLE dash_retries(
          farmer_id TEXT, call_date TEXT, attempt_no INT, due_at TEXT, status TEXT, note TEXT,
          PRIMARY KEY(farmer_id, call_date, attempt_no));
        CREATE TABLE dash_callbacks(
          farmer_id TEXT, due_at TEXT, source_date TEXT, status TEXT, note TEXT, attempt_id TEXT,
          call_summary TEXT, understood_weather TEXT, requested_text TEXT, updated_at TEXT, reschedules INT DEFAULT 0,
          PRIMARY KEY(farmer_id, due_at));
        CREATE TABLE dash_stops(farmer_id TEXT, call_date TEXT, PRIMARY KEY(farmer_id, call_date));
        CREATE TABLE dash_live(
          farmer_id TEXT PRIMARY KEY, call_date TEXT, kind TEXT, attempt_no INT, state TEXT, since TEXT);
        CREATE TABLE day_results(
          farmer_id TEXT, call_date TEXT, result TEXT, attempts INT, skip_reason TEXT,
          PRIMARY KEY(farmer_id, call_date));
    """)
    rows = [
        # Finished: confirmed -> Completed
        ("F1", "2026-12-01", "answered", "", "yes", "no"),
        # Finished: callback requested -> Follow-up Required
        ("F2", "2026-12-01", "answered", "17:30", "no_response", "no"),
        # Finished: escalation + callback both present -> Human Escalation takes precedence
        ("F3", "2026-12-01", "answered", "18:00", "yes", "yes"),
        # Finished: old answered-only record (answering is the only evidence) -> Unresolved
        ("F4", "2026-12-01", "answered", "", "", "no"),
        # Finished: exhausted unanswered -> Unresolved
        ("F5", "2026-12-01", "no_answer", "", "", "no"),
        # Open: automatic retry still pending -> NULL
        ("F6", "2026-12-04", "no_answer", "", "", "no"),
        # Open: currently live in call -> NULL
        ("F7", "2026-12-04", "failed", "", "", "no"),
    ]
    for r in rows:
        conn.execute(
            "INSERT INTO dash_results(farmer_id, call_date, status, callback_time, understood_weather, stop_calls_requested) "
            "VALUES(?,?,?,?,?,?)",
            r,
        )
    conn.execute("INSERT INTO dash_callbacks(farmer_id, due_at, source_date, status) VALUES('F2','2026-12-01T17:30:00','2026-12-01','pending')")
    conn.execute("INSERT INTO dash_callbacks(farmer_id, due_at, source_date, status) VALUES('F3','2026-12-01T18:00:00','2026-12-01','pending')")
    conn.execute("INSERT INTO dash_retries VALUES('F6','2026-12-04',2,'2026-12-04T09:30:00','pending','')")
    conn.execute("INSERT INTO dash_live VALUES('F7','2026-12-04','daily',1,'calling','2026-12-04T09:00:00')")
    conn.execute("INSERT INTO day_results VALUES('F1','2026-12-01','answered',1,NULL)")
    conn.execute("INSERT INTO day_results VALUES('F4','2026-12-01','answered',1,NULL)")
    conn.execute("INSERT INTO day_results VALUES('F6','2026-12-04','unanswered',1,NULL)")
    # Standalone old day_results row with no dash_results confirmation evidence -> Unresolved
    conn.execute("INSERT INTO day_results VALUES('F8','2026-11-30','answered',1,NULL)")
    conn.commit()

    first = migrate_call_outcomes(conn)
    assert first == {"dash_results": 5, "day_results": 3, "visit_calls": 0}

    dash = dict(conn.execute("SELECT farmer_id, outcome FROM dash_results").fetchall())
    assert dash == {
        "F1": "Completed",
        "F2": "Follow-up Required",
        "F3": "Human Escalation",
        "F4": "Unresolved",
        "F5": "Unresolved",
        "F6": None,
        "F7": None,
    }
    days = dict(conn.execute("SELECT farmer_id, outcome FROM day_results").fetchall())
    assert days == {
        "F1": "Completed",
        "F4": "Unresolved",
        "F6": None,
        "F8": "Unresolved",
    }

    # Rerun must be a no-op and preserve every outcome
    second = migrate_call_outcomes(conn)
    assert second == {"dash_results": 0, "day_results": 0, "visit_calls": 0}
    assert dict(conn.execute("SELECT farmer_id, outcome FROM dash_results").fetchall()) == dash
    assert dict(conn.execute("SELECT farmer_id, outcome FROM day_results").fetchall()) == days

    # Database verification check: zero finished conversations have missing or invalid outcome
    bad_dash = conn.execute("""
        SELECT COUNT(*) FROM dash_results r
        WHERE NOT EXISTS (
            SELECT 1 FROM dash_retries rt
            WHERE rt.farmer_id = r.farmer_id AND rt.call_date = r.call_date AND rt.status IN ('pending', 'calling')
        )
        AND NOT EXISTS (
            SELECT 1 FROM dash_live lv
            WHERE lv.farmer_id = r.farmer_id AND lv.call_date = r.call_date AND lv.kind <> 'test'
        )
        AND (r.outcome IS NULL OR r.outcome NOT IN ('Completed', 'Follow-up Required', 'Human Escalation', 'Unresolved'))
    """).fetchone()[0]
    bad_day = conn.execute("""
        SELECT COUNT(*) FROM day_results d
        WHERE NOT EXISTS (
            SELECT 1 FROM dash_retries rt
            WHERE rt.farmer_id = d.farmer_id AND rt.call_date = d.call_date AND rt.status IN ('pending', 'calling')
        )
        AND NOT EXISTS (
            SELECT 1 FROM dash_live lv
            WHERE lv.farmer_id = d.farmer_id AND lv.call_date = d.call_date AND lv.kind <> 'test'
        )
        AND (d.outcome IS NULL OR d.outcome NOT IN ('Completed', 'Follow-up Required', 'Human Escalation', 'Unresolved'))
    """).fetchone()[0]
    assert bad_dash == 0 and bad_day == 0
    conn.close()


def test_migration_repairs_historical_visit_calls_and_enforces_check_constraint(tmp_path):
    db_path = tmp_path / "pre_visit.db"
    conn = sqlite3.connect(db_path)
    # Exact pre-cba8896 visit_calls schema (no CHECK constraint) plus an index to verify preservation
    conn.executescript("""
        CREATE TABLE visit_calls(
          event_id TEXT PRIMARY KEY, received_at TEXT, event_type TEXT, farmer_id TEXT, cycle_id TEXT, visit_id TEXT,
          agronomist TEXT, farmer_name TEXT, status TEXT, outcome TEXT, acknowledged TEXT, farmer_issue TEXT,
          callback_time TEXT, summary TEXT, next_action TEXT, call_id TEXT, duration_s INT, transcript TEXT, note TEXT,
          written_back TEXT, updated_at TEXT);
        CREATE INDEX idx_visit_calls_farmer_status ON visit_calls(farmer_id, status);
    """)
    before_cols = [r[1] for r in conn.execute("PRAGMA table_info(visit_calls)").fetchall()]
    rows = [
        ("EV-01", "completed", "Completed", "yes", "", ""),
        ("EV-02", "completed", "Follow-up Required", "", "", "17:30"),
        ("EV-03", "completed", "Human Escalation", "yes", "Yellow leaves", "17:30"),
        ("EV-04", "no_answer", "Unresolved", "", "", ""),
        ("EV-05", "skipped", "Unresolved", "", "", ""),
        ("EV-06", "calling", None, "", "", ""),
        ("EV-07", "received", None, "", "", ""),
        # Four malformed/missing finished rows + escalation precedence case
        ("EV-08", "completed", None, "yes", "", ""),
        ("EV-09", "completed", "", "", "", "18:00"),
        ("EV-10", "failed", "BadOutcome", "", "", ""),
        ("EV-11", "completed", None, "", "", ""),
        ("EV-12", "completed", None, "", "Root rot near bund", "19:00"),
    ]
    for eid, st, oc, ack, issue, cb in rows:
        conn.execute(
            "INSERT INTO visit_calls(event_id, received_at, event_type, farmer_id, cycle_id, visit_id, "
            "agronomist, farmer_name, status, outcome, acknowledged, farmer_issue, callback_time, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (eid, "2026-12-01T10:00:00+05:30", "visit_completed", "TA-F001", "TA-C001", "V-1",
             "Chetan Dabke", "Ravi", st, oc, ack, issue, cb, "2026-12-01T10:05:00+05:30"),
        )
    conn.commit()

    first = migrate_call_outcomes(conn)
    assert first == {"dash_results": 0, "day_results": 0, "visit_calls": 5}

    outcomes = dict(conn.execute("SELECT event_id, outcome FROM visit_calls").fetchall())
    assert outcomes == {
        "EV-01": "Completed",
        "EV-02": "Follow-up Required",
        "EV-03": "Human Escalation",
        "EV-04": "Unresolved",
        "EV-05": "Unresolved",
        "EV-06": None,
        "EV-07": None,
        "EV-08": "Completed",
        "EV-09": "Follow-up Required",
        "EV-10": "Unresolved",
        "EV-11": "Unresolved",
        "EV-12": "Human Escalation",
    }

    # Idempotent second run
    second = migrate_call_outcomes(conn)
    assert second == {"dash_results": 0, "day_results": 0, "visit_calls": 0}
    assert dict(conn.execute("SELECT event_id, outcome FROM visit_calls").fetchall()) == outcomes

    # Columns and indexes preserved
    assert [r[1] for r in conn.execute("PRAGMA table_info(visit_calls)").fetchall()] == before_cols
    indexes = [
        r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='visit_calls' AND sql IS NOT NULL"
        ).fetchall()
    ]
    assert "idx_visit_calls_farmer_status" in indexes

    # Upgraded DB enforces same CHECK constraint as newly created DB while allowing NULL on open rows
    for bad in ("BadOutcome", "Completed, Unresolved", ""):
        with pytest.raises(db.IntegrityError):
            conn.execute(
                "INSERT INTO visit_calls(event_id, status, outcome) VALUES(?, 'completed', ?)",
                (f"EV-BAD-{bad}", bad),
            )
    conn.execute("INSERT INTO visit_calls(event_id, status, outcome) VALUES('EV-OPEN-NEW', 'received', NULL)")
    conn.commit()
    conn.close()
