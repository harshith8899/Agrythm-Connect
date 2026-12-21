"""The inbound line: only registered farmers are known to it, each with what happened today, a farmer's call to us is
brought in as a result, and nobody is rung again right after calling us."""
import io
import json
from datetime import date, datetime, timedelta, timezone

from weathercall.adapters.dialers import SarvamDialler
from weathercall.adapters.mailer import RecordingMailer
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.service import DashboardService, IST

A = AttemptStatus
CSV = ("Farmer ID,Farmer Name,Mobile Number,Village,District,State,Preferred Calling Language,Call Consent,Active,Email\n"
       "F1,Ramesh,9876543210,Mandya,Mandya,Karnataka,Hindi,Yes,Yes,\n"
       "F2,Lakshmi,9876543211,Mysuru,Mysuru,Karnataka,English,Yes,Yes,\n"
       "F3,Gopal,9876543212,Hassan,Hassan,Karnataka,Hindi,No,Yes,\n")
D = date(2026, 11, 15)
T0 = datetime(2026, 11, 15, 9, 0, tzinfo=IST)


class Dial:
    """A dialler with an inbound line. place() answers as configured; find_inbound_calls() returns what farmers rang."""
    mode, live = "t", False

    def __init__(self, status=A.NO_ANSWER, understood="", callback="", ready=True, fail_push=False):
        self.status, self.understood, self.callback = status, understood, callback
        self.inbound_ready, self.fail_push = ready, fail_push
        self.pushes, self.placed, self.calls_in, self.seen_known = [], 0, [], []
        self.inbound_out = {"understood_weather": "yes", "stop_calls_requested": "no", "call_summary": "s", "callback_time": ""}

    def place(self, phone, language_name, variables):
        self.placed += 1
        return ProviderCallResult(self.status, provider_call_id=f"OUT{self.placed}", duration_s=30 if self.status is A.ANSWERED else 0)

    def outputs(self, attempt_id):
        if attempt_id.startswith("IN"):
            return dict(self.inbound_out)
        return {"understood_weather": self.understood, "stop_calls_requested": "no", "call_summary": "s", "callback_time": self.callback}

    def push_inbound_many(self, entries, cohort_name):
        if self.fail_push:
            raise RuntimeError("HTTP 500 +919876543210")
        self.pushes.append((list(entries), cohort_name))
        return ["c1"]

    def find_inbound_calls(self, start, end, known_ids):
        self.seen_known.append(set(known_ids))
        return [c for c in self.calls_in if c[1].provider_call_id not in known_ids]

    def pushed(self, fid):
        """The latest entry pushed for a farmer."""
        return next((e for batch, _ in reversed(self.pushes) for e in batch if e["fid"] == fid), None)


def make(tmp_path, dial, now=T0, import_csv=True):
    mail = RecordingMailer()
    s = DashboardService(str(tmp_path / "c.db"), dialler=dial, env={"GATE0_WEATHER": "mock", "GATE0_MAIL_TEST_TO": "t@x.org"},
                         now=lambda: now, mailer=mail)
    s.async_inbound = False
    if import_csv:
        s.import_csv(CSV)
    s.ports = s._make_ports()
    return s, mail


def rings(dial, last4="3210", minutes=10, duration=60, attempt_id="IN1"):
    dial.calls_in.append((last4, ProviderCallResult(A.ANSWERED, provider_call_id=attempt_id, duration_s=duration),
                          T0 + timedelta(minutes=minutes)))


# ---- who may ring, and what the line says to each -------------------------------------------------------------------
def test_every_registered_farmer_is_told_to_the_line_and_a_farmer_without_consent_is_an_unknown_number(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)                                # the import already told the line
    f1, f2, f3 = d.pushed("F1"), d.pushed("F2"), d.pushed("F3")
    assert (f1["state"], f1["phone"], f1["language_name"]) == ("not_called", "9876543210", "Hindi")
    v = f1["variables"]
    assert v["farmer_name"] == "Ramesh" and v["place_name"] == "Mandya" and v["temp_max_c"] and "not called" not in v
    assert "have not called this farmer yet today" in v["callback_context"] and "now_text" not in v
    assert f2["variables"]["farmer_name"] == "Lakshmi"
    assert f3["state"] == "unregistered" and f3["variables"]["farmer_name"] == "" and f3["variables"]["callback_context"] == ""
    assert f3["variables"]["temp_max_c"] == ""              # nothing is given away about a number that may not ring


def test_only_a_changed_state_is_sent_again_and_force_sends_everyone(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    n = len(d.pushes)
    assert s._refresh_inbound() == 0 and len(d.pushes) == n                  # nothing changed
    assert s._refresh_inbound(force=True) == 3 and len(d.pushes) == n + 1


def test_the_state_follows_what_happens_to_the_farmer_today(tmp_path):
    d = Dial(A.NO_ANSWER, "")
    s, _ = make(tmp_path, d)
    s.fire_one("F1", D)
    assert d.pushed("F1")["state"] == "missed" and "could not reach them" in d.pushed("F1")["variables"]["callback_context"]
    d.status, d.understood = A.ANSWERED, "yes"
    s.fire_one("F2", D)
    assert d.pushed("F2")["state"] == "completed" and "they said they understood it" in d.pushed("F2")["variables"]["callback_context"]


def test_a_requested_callback_and_a_missed_one_each_have_their_own_state(tmp_path):
    d = Dial(A.ANSWERED, "no_response", callback="14:15")
    s, _ = make(tmp_path, d)
    s.fire_one("F1", D)
    e = d.pushed("F1")
    assert e["state"] == "callback 14:15" and "call back at 14:15" in e["variables"]["callback_context"]
    d.status, d.callback = A.NO_ANSWER, ""
    s.run_due_callbacks(datetime(2026, 11, 15, 14, 16, tzinfo=IST))
    e = d.pushed("F1")
    assert e["state"] == "callback_missed 14:15" and "we will not call again today" in e["variables"]["callback_context"]


def test_declined_and_stopped_farmers_have_their_own_state(tmp_path):
    d = Dial(A.ANSWERED, "declined")
    s, _ = make(tmp_path, d)
    s.fire_one("F1", D)
    assert d.pushed("F1")["state"] == "declined"
    s._note_stop("F2", D - timedelta(days=1))
    s._note_stop("F2", D)
    s._refresh_inbound(["F2"])
    assert d.pushed("F2")["state"] == "stopped" and d.pushed("F2")["variables"]["temp_max_c"] == ""


def test_a_farmer_who_loses_consent_or_is_made_inactive_becomes_an_unknown_number(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    s.update_farmer("F1", {"call_consent": "No"})
    assert d.pushed("F1")["state"] == "unregistered" and d.pushed("F1")["variables"]["farmer_name"] == ""
    s.update_farmer("F2", {"active": "No"})
    assert d.pushed("F2")["state"] == "unregistered"
    s.update_farmer("F2", {"active": "Yes"})                                 # registered again: known again
    assert d.pushed("F2")["state"] == "not_called" and d.pushed("F2")["variables"]["farmer_name"] == "Lakshmi"


def test_a_farmer_added_by_hand_is_known_to_the_line(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    new = s.add_farmer({"farmer_name": "Anil", "phone_number": "9876500000", "village": "Mandya", "preferred_language": "Hindi",
                        "call_consent": "Yes"})
    assert d.pushed(new["farmer_id"])["variables"]["farmer_name"] == "Anil"


def test_the_full_list_is_sent_once_a_day(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    n = len(d.pushes)
    s._daily_inbound_roster()
    s._daily_inbound_roster()
    assert len(d.pushes) == n + 1


def test_nothing_happens_without_an_inbound_line(tmp_path):
    d = Dial(ready=False)
    s, _ = make(tmp_path, d)
    assert d.pushes == [] and s.sync_inbound(T0) == 0 and d.seen_known == []


def test_a_failed_push_is_recorded_by_type_retried_and_never_stops_the_call_result(tmp_path):
    d = Dial(fail_push=True)
    s, _ = make(tmp_path, d)
    assert {r["status"] for r in s.inbound()} == {"failed"} and all(r["note"] == "RuntimeError" for r in s.inbound())
    assert "9876" not in str(s.alerts()) and any(a["kind"] == "inbound_push_failed" for a in s.alerts())
    d.fail_push = False
    assert s._refresh_inbound() == 3                                         # a failed row is tried again
    assert {r["status"] for r in s.inbound()} == {"waiting"}


# ---- bringing the call in -----------------------------------------------------------------------------------------
def test_a_farmer_who_calls_back_and_understands_is_completed_and_not_rung_again(tmp_path):
    d = Dial()
    s, mail = make(tmp_path, d)
    s.fire_one("F1", D)                                     # not picked up: a retry is waiting for 09:30
    s._live_clear("F1")
    assert s.sync_inbound(T0 + timedelta(minutes=5)) == 0
    rings(d)
    assert s.sync_inbound(T0 + timedelta(minutes=15)) == 1
    assert "OUT1" in d.seen_known[-1]
    assert s.calls()[0]["status"] == "Completed" and d.pushed("F1")["state"] == "completed"
    assert s.run_due_retries(T0 + timedelta(minutes=40)) == 0 and d.placed == 1            # the waiting retry was dropped
    assert any("Weather update for Mandya" in m[1] for m in mail.sent)
    assert s.sync_inbound(T0 + timedelta(minutes=45)) == 0                                  # counted once


def test_calls_from_an_unknown_or_shared_number_are_ignored(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    rings(d, last4="9999", attempt_id="IN9")                # nobody has this number
    s.update_farmer("F2", {"phone_number": "9000003210"})   # now two farmers end in 3210
    rings(d, last4="3210", attempt_id="IN8")
    assert s.sync_inbound(T0 + timedelta(minutes=15)) == 0 and d.placed == 0


def test_a_farmer_who_rings_again_after_completing_keeps_their_result(tmp_path):
    d = Dial(A.ANSWERED, "yes")
    s, _ = make(tmp_path, d)
    s.fire_one("F1", D)
    s._live_clear("F1")
    d.inbound_out = {"understood_weather": "no", "stop_calls_requested": "no", "call_summary": "s", "callback_time": ""}
    rings(d, attempt_id="IN2")
    assert s.sync_inbound(T0 + timedelta(minutes=15)) == 1
    assert next(c for c in s.calls() if c["call_id"].startswith("F1-"))["status"] == "Completed" and d.pushed("F1")["state"] == "completed"
    assert any(c["call_id"] == "IN-IN2" and c["direction"] == "incoming" for c in s.calls())      # and the call itself is listed


def test_a_farmer_who_rings_before_the_daily_call_is_served_and_not_called_again_today(tmp_path):
    d = Dial(A.ANSWERED, "yes")
    s, _ = make(tmp_path, d)
    rings(d)
    assert s.sync_inbound(T0 + timedelta(minutes=5)) == 1
    assert s.calls()[0]["status"] == "Completed"
    s.fire_one("F1", D)
    assert d.placed == 0                                    # one call per farmer per day: already served


def test_a_pending_callback_is_dropped_when_the_farmer_calls_first_and_understands(tmp_path):
    d = Dial(A.ANSWERED, "no_response", callback="14:15")
    s, _ = make(tmp_path, d)
    s.fire_one("F1", D)
    s._live_clear("F1")
    rings(d, minutes=120)
    assert s.sync_inbound(T0 + timedelta(minutes=130)) == 1
    assert s.run_due_callbacks(datetime(2026, 11, 15, 14, 16, tzinfo=IST)) == 0
    assert s.callbacks()[0]["status"] == "skipped"


def test_a_farmer_who_calls_and_asks_for_another_time_gets_that_callback(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    s.fire_one("F1", D)
    s._live_clear("F1")
    rings(d)
    d.inbound_out = {"understood_weather": "no_response", "stop_calls_requested": "no", "call_summary": "s", "callback_time": "16:30"}
    assert s.sync_inbound(T0 + timedelta(minutes=15)) == 1
    assert [c["status"] for c in s.callbacks()] == ["pending"] and s.callbacks()[0]["asked"] == "16:30"
    assert s.run_due_retries(T0 + timedelta(minutes=40)) == 0
    assert d.pushed("F1")["state"] == "callback 16:30"


def test_a_call_that_does_not_settle_things_keeps_the_retries(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    s.fire_one("F1", D)
    s._live_clear("F1")
    rings(d)
    d.inbound_out = {"understood_weather": "no_response", "stop_calls_requested": "no", "call_summary": "s", "callback_time": ""}
    assert s.sync_inbound(T0 + timedelta(minutes=15)) == 1
    assert s.run_due_retries(T0 + timedelta(minutes=40)) == 1


def test_waiting_rows_from_an_earlier_day_expire(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    assert s.sync_inbound(T0 + timedelta(days=1)) == 0
    assert {r["status"] for r in s.inbound()} == {"expired"}


# ---- the Sarvam calls ---------------------------------------------------------------------------------------------
ENV = {"SARVAM_ORG_ID": "o", "SARVAM_WORKSPACE_ID": "w", "SARVAM_APP_ID": "a", "SARVAM_CONNECTION_ID": "c",
       "SARVAM_AGENT_PHONE": "+910000000000", "SARVAM_AGENT_API_KEY": "k", "SARVAM_INBOUND_DEPLOYMENT_ID": "dep-1"}


class Opener:
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def __call__(self, req, timeout=0):
        self.requests.append((req.full_url, req.get_method(), json.loads(req.data) if req.data else None))
        return io.BytesIO(json.dumps(self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]).encode())


class UploadOpener:
    """Records the multipart request of a cohort upload and answers like Sarvam."""
    def __init__(self):
        self.requests = []

    def __call__(self, req, timeout=0):
        self.requests.append((req.full_url, req.get_method(), dict(req.header_items()), req.data))
        return io.BytesIO(json.dumps({"cohort_id": "coh-1", "status": "processing"}).encode())


def parts_of(op):
    """The form parts of the one recorded multipart request: {name: bytes}."""
    import re
    url, method, headers, data = op.requests[0]
    boundary = re.search(r"boundary=(\S+)", headers["Content-type"]).group(1).encode()
    out = {}
    for chunk in data.split(b"--" + boundary):
        m = re.search(rb'name="([^"]+)"', chunk)
        if m:
            out[m.group(1).decode()] = chunk.split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0]
    return url, method, headers, out


def test_push_inbound_many_uploads_one_csv_cohort_to_the_inbound_deployment():
    op = UploadOpener()
    d = SarvamDialler(env=ENV, opener=op)
    entries = [{"fid": f"F{i}", "phone": f"98765{i:05d}", "language_name": "Hindi", "variables": {"farmer_name": f"n{i}"}} for i in range(1001)]
    assert d.inbound_ready and d.push_inbound_many(entries, "roster-x") == ["coh-1"]
    assert len(op.requests) == 1                                                  # one upload, however many farmers
    url, method, headers, parts = parts_of(op)
    assert url.endswith("/scheduling/v1/orgs/o/workspaces/w/deployments/dep-1/cohorts/upload") and method == "POST"
    assert headers["X-api-key"] == "k" and headers["Content-type"].startswith("multipart/form-data; boundary=")
    assert parts["name"] == b"roster-x"
    lines = parts["cohort_file"].decode().split("\n")
    assert lines[0] == "phone,language,farmer_name" and lines[1] == "+919876500000,Hindi,n0" and len([x for x in lines if x]) == 1002
    t = json.loads(parts["cohort_transformation_file"])
    assert t == {"phone_number": {"column_name": "phone", "country_code": "IN"},
                 "app_variables": {"farmer_name": {"column_name": "farmer_name"}},
                 "app_overrides": {"initial_language_name": {"column_name": "language"}}}
    assert "user_identifier" not in parts["cohort_transformation_file"].decode()  # Sarvam refuses it for deployments


def test_without_a_deployment_id_there_is_no_inbound_line():
    env = {k: v for k, v in ENV.items() if k != "SARVAM_INBOUND_DEPLOYMENT_ID"}
    assert SarvamDialler(env=env, opener=Opener({})).inbound_ready is False


def test_find_inbound_calls_skips_our_own_calls_and_unanswered_ones_and_reads_every_page():
    page1 = {"items": [{"attempt_id": "OUT1", "user_contact_masked": "XXXXXX3210", "connectivity_status": "connected",
                        "duration_in_seconds": 40, "attempted_at": "2026-11-15T03:40:00"},
                       {"attempt_id": "NA", "user_contact_masked": "XXXXXX3211", "connectivity_status": "no_answer",
                        "duration_in_seconds": 0, "attempted_at": "2026-11-15T03:41:00"}], "next_page_uri": "x"}
    page2 = {"items": [{"attempt_id": "IN1", "user_contact_masked": "XXXXXX3210", "connectivity_status": "connected",
                        "duration_in_seconds": 90, "attempted_at": "2026-11-15T03:50:00"}]}
    d = SarvamDialler(env=ENV, opener=Opener(page1, page2))
    found = d.find_inbound_calls(T0, T0 + timedelta(hours=1), {"OUT1"})
    assert len(found) == 1 and found[0][0] == "3210" and found[0][1].provider_call_id == "IN1" and found[0][1].duration_s == 90
    assert found[0][2] == datetime(2026, 11, 15, 3, 51, 30, tzinfo=found[0][2].tzinfo)


def test_the_cohort_push_leaves_out_shared_numbers_and_numbers_that_cannot_be_dialled():
    op = UploadOpener()
    d = SarvamDialler(env=ENV, opener=op)
    entries = [
        {"fid": "F1", "phone": "9876543210", "language_name": "Hindi", "variables": {"farmer_name": "Ramesh", "temp_min_c": ""}},
        {"fid": "F2", "phone": "9876543210", "language_name": "Hindi", "variables": {"farmer_name": "Same number"}},   # shared
        {"fid": "F3", "phone": "FAKE-0003", "language_name": "Hindi", "variables": {"farmer_name": "Bad number"}},      # cannot be dialled
        {"fid": "F4", "phone": "9876543211", "language_name": "English", "variables": {"farmer_name": "", "callback_context": ""}},
    ]
    assert d.push_inbound_many(entries, "roster-x") == ["coh-1"]
    lines = [x for x in parts_of(op)[3]["cohort_file"].decode().split("\n") if x]
    assert lines == ["phone,language,callback_context,farmer_name,temp_min_c",
                     "+919876543210,Hindi,,Ramesh,", "+919876543211,English,,,"]       # one row per dialable number, blanks stay blank


def test_a_failed_push_to_the_line_is_tried_again_in_a_few_minutes_not_tomorrow(tmp_path):
    clock = {"now": T0}
    d = Dial(fail_push=True)
    s = DashboardService(str(tmp_path / "rp.db"), dialler=d, env={"GATE0_WEATHER": "mock"}, now=lambda: clock["now"])
    s.async_inbound = False
    s.import_csv(CSV)
    s._daily_inbound_roster()                                   # refused: nothing landed
    assert d.pushes == [] and any(r["status"] == "failed" for r in s.inbound())
    d.fail_push = False
    clock["now"] = T0 + timedelta(minutes=1)
    s._daily_inbound_roster()                                   # too soon: not tried
    assert d.pushes == []
    clock["now"] = T0 + timedelta(minutes=6)
    s._daily_inbound_roster()                                   # tried again, and it lands
    assert len(d.pushes) == 1 and not any(r["status"] == "failed" for r in s.inbound())
    clock["now"] = T0 + timedelta(minutes=20)
    s._daily_inbound_roster()                                   # done for the day
    assert len(d.pushes) == 1


def test_delete_farmer_removes_everything_about_them_and_tells_the_line(tmp_path):
    d = Dial(status=A.ANSWERED, understood="yes")
    s, _ = make(tmp_path, d)
    s.fire(D)
    assert any(f["farmer_id"] == "F1" for f in s.farmers()) and any(c["farmer_id"] == "F1" for c in s.calls())
    d.pushes.clear()
    assert s.delete_farmer("F1") == {"deleted": "F1"}
    assert not any(f["farmer_id"] == "F1" for f in s.farmers())
    assert not any(c["farmer_id"] == "F1" for c in s.calls())
    for table in ("dash_results", "dash_messages", "dash_inbound", "attempts", "day_results"):
        assert s.db.execute(f"SELECT COUNT(*) FROM {table} WHERE farmer_id='F1'").fetchone()[0] == 0
    assert d.pushes and d.pushes[0][0][0]["variables"]["farmer_name"] == ""        # the line now treats the number as unknown
    assert any(f["farmer_id"] != "F1" for f in s.farmers())                       # the others are untouched


def test_delete_farmer_unknown_or_in_a_call_is_refused(tmp_path):
    import pytest
    s, _ = make(tmp_path, Dial())
    with pytest.raises(KeyError):
        s.delete_farmer("NOPE")
    s._manual.add("F1")
    with pytest.raises(ValueError):
        s.delete_farmer("F1")


def test_the_opening_goes_with_the_roster_as_the_cohorts_initial_bot_message():
    op = UploadOpener()
    d = SarvamDialler(env=ENV, opener=op)
    entries = [{"fid": "F1", "phone": "9876543210", "language_name": "English", "variables": {"farmer_name": "Asha"},
                "opening": "Hello Asha, we have already shared today's weather with you, thank you."}]
    d.push_inbound_many(entries, "roster-x")
    parts = parts_of(op)[3]
    lines = [x for x in parts["cohort_file"].decode().split("\n") if x]
    assert lines[0] == "phone,language,farmer_name,opening" and lines[1].endswith('"Hello Asha, we have already shared today\'s weather with you, thank you."')
    assert json.loads(parts["cohort_transformation_file"])["app_overrides"] == {
        "initial_language_name": {"column_name": "language"}, "initial_bot_message": {"column_name": "opening"}}


def test_a_farmer_whose_weather_was_already_shared_is_not_greeted_as_if_we_had_called_to_give_it(tmp_path):
    from weathercall.inbound_openings import inbound_opening
    d = Dial(status=A.ANSWERED, understood="yes")
    s, _ = make(tmp_path, d)
    s.fire(D)                                                                   # F1 has the weather and understood it
    s._refresh_inbound(force=True)
    done = [e for push in d.pushes for e in push[0] if e["fid"] == "F1"][-1]                  # the latest entry sent for F1
    name, lang = done["variables"]["farmer_name"], done["language_name"]
    assert done["opening"] == inbound_opening("completed", lang, name) != inbound_opening("not_called", lang, name)
    assert name in done["opening"]                                              # spoken to by name
    # a farmer we have not called yet is welcomed and asked who is speaking, not told that we called
    (tmp_path / "n").mkdir()
    s2, _ = make(tmp_path / "n", Dial())
    s2._refresh_inbound(force=True)
    fresh = next(e for push in s2.dialler.pushes for e in push[0] if e["fid"] == "F1")
    assert fresh["opening"] == inbound_opening("not_called", fresh["language_name"], fresh["variables"]["farmer_name"])


def test_a_retry_after_a_farmers_call_is_kept_in_ist_and_not_dialled_at_once(tmp_path):
    """Sarvam says when the call ended in UTC (10 Dec 2026: a 9:11 PM retry showed as 3:41 PM and was dialled at once)."""
    clock = {"now": T0 + timedelta(minutes=12)}
    d = Dial(A.NO_ANSWER)
    s, _ = make(tmp_path, d)
    s._now = lambda: clock["now"]
    d.inbound_out = {"understood_weather": "no_response", "stop_calls_requested": "no", "call_summary": "", "callback_time": ""}
    d.calls_in.append(("3210", ProviderCallResult(A.ANSWERED, provider_call_id="IN1", duration_s=18),
                       (T0 + timedelta(minutes=10)).astimezone(timezone.utc)))
    assert s.sync_inbound(clock["now"]) == 1
    due = s.db.execute("SELECT due_at FROM dash_retries WHERE farmer_id='F1'").fetchone()[0]
    assert due == (T0 + timedelta(minutes=40)).isoformat(timespec="seconds")
    assert next(c for c in s.calls() if c["farmer_id"] == "F1")["next_attempt_at"] == "15 Nov, 09:40 AM"
    assert s.run_due_retries(clock["now"]) == 0 and d.placed == 0


def test_a_console_test_is_never_logged_as_an_incoming_call():
    page = {"items": [{"interaction_id": "20261115/x", "attempt_id": "NO_JOB_ID", "channel_direction": "inbound", "is_debug_call": 1,
                       "user_contact_masked": "con***@gma***.com", "connectivity_status": "connected",
                       "duration_in_seconds": 8, "attempted_at": "2026-11-15T03:40:00"}]}
    assert SarvamDialler(env=ENV, opener=Opener(page)).find_inbound_calls(T0, T0 + timedelta(hours=1), set()) == []


def test_what_an_unknown_caller_asked_reaches_the_team_when_the_advisory_agent_answers(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    heard = []
    s.advisory_line = type("L", (), {"on_inbound": lambda self, fid, *a: heard.append(fid)})()
    d.inbound_out = {"farmer_issue": "Wants to register: Ravi, Dharwad, ginger", "call_summary": "s"}
    rings(d, last4="9999")
    s.sync_inbound(T0 + timedelta(minutes=20))
    row = s.db.execute("SELECT outcome, note FROM dash_incoming").fetchone()
    assert row[0] == "unknown_number" and "Wants to register" in row[1] and heard == []
    assert "Wants to register" in s.db.execute("SELECT text FROM dash_alerts WHERE kind='incoming_unknown'").fetchone()[0]


# ---- one number saved more than once, and Trust AI's farmers (20 Dec 2026) -------------------------------------------
def test_an_active_farmer_wins_over_an_inactive_record_on_the_same_number(tmp_path):
    """The live case: an old inactive record was sent last, so the active farmer was told he is not registered."""
    d = Dial()
    s, _ = make(tmp_path, d, import_csv=False)
    for fid, name, active in (("A1", "Active Farmer", 1), ("Z9", "Old Record", 0)):
        s.db.execute("INSERT INTO dash_farmers(farmer_id,name,phone,language,village,lat,lon,consent,active) VALUES(?,?,?,?,?,?,?,1,?)",
                     (fid, name, "9876543210", "kn", "Testpur", 17.0, 77.0, active))
    s.db.commit()
    s._refresh_inbound(force=True)
    sent = [e["fid"] for batch, _ in d.pushes for e in batch]
    assert sent == ["A1"] and d.pushed("A1")["variables"]["farmer_name"] == "Active Farmer"
    d.pushes.clear()
    s._refresh_inbound(["Z9"], force=True)                  # the old record is edited: the active farmer still has the number
    assert [e["fid"] for batch, _ in d.pushes for e in batch] == ["A1"]


def test_two_plots_of_one_farmer_are_one_caller_and_his_call_is_his(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d, import_csv=False)
    for fid in ("P1", "P2"):
        s.db.execute("INSERT INTO dash_farmers(farmer_id,name,phone,language,village,lat,lon,consent,active) VALUES(?,?,?,?,?,?,?,1,1)",
                     (fid, "Two Plots", "9876543210", "kn", "Testpur", 17.0, 77.0))
    s.db.commit()
    s._refresh_inbound(force=True)
    assert len([e for batch, _ in d.pushes for e in batch]) == 1
    assert s.db.execute("SELECT COUNT(*) FROM dash_inbound").fetchone()[0] == 1      # so his call is matched, not "shared"
