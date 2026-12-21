"""Deleting call logs, and a deleted farmer's waiting calls (user, 18 Dec 2026)."""
import json
import threading
import urllib.error
import urllib.request
from datetime import timedelta
from http.server import ThreadingHTTPServer

import pytest

from test_dashboard_service import A, D, ONE, Scripted, timed
from test_evening_call import send, setup as evening_setup
from test_visit_calls import Clock, Dial, event, make as make_visits
from weathercall.call_log_delete import DeletedCalls
from weathercall.server import create_session_token, make_handler


def _spoken(text="I will spray tomorrow"):
    return {"call_summary": "Farmer agreed.", "acknowledged": "yes", "farmer_issue": "", "callback_time": "",
            "transcript": [{"speaker": "Farmer", "text": text}]}


@pytest.fixture
def api(tmp_path):
    clock, dial = Clock(), Dial(out=_spoken())
    v = make_visits(tmp_path, dial, now=clock)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(v._service, {"*"}, token="T", require_auth=True, visits=v))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, body=None, role="ops_manager"):
        head = {"X-API-Token": "T", "Content-Type": "application/json"}
        if role:
            head["Authorization"] = f"Bearer {create_session_token('demo', role=role)}"
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(), headers=head)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield call, v, dial
    srv.shutdown()
    srv.server_close()


def test_a_deleted_log_and_what_was_said_are_gone(api):
    call, v, _ = api
    v.handle_event(*event())
    assert call("/api/calls")[1][0]["transcript"]
    assert call("/api/calls/delete", {"call_ids": ["EV-1"]}) == (200, {"deleted": ["EV-1"], "kept": []})
    assert call("/api/calls")[1] == []
    assert call("/api/calls/EV-1")[0] == 404 and call("/api/calls/EV-1/recording")[0] == 404
    assert "tomorrow" not in json.dumps(v.calls()) and "agreed" not in json.dumps(v.calls())
    assert [c for c in call("/api/cases")[1] if c["case_id"] == "EV-1"] == []
    assert call("/api/calls/deleted")[1] == {"call_ids": ["EV-1"]}


def test_the_cost_page_still_counts_it_without_any_farmer_detail(api):
    call, v, _ = api
    v.handle_event(*event())
    before = call("/api/calls")[1][0]
    call("/api/calls/delete", {"call_ids": ["EV-1"]})
    [gone] = call("/api/calls?with_deleted=1")[1]
    assert gone["deleted"] is True and gone["duration_seconds"] == before["duration_seconds"]
    assert not {"farmer_name", "phone_number", "village", "transcript", "summary", "note"} & set(gone)


def test_the_same_event_sent_again_does_not_ring_the_farmer_twice(api):
    call, v, dial = api
    v.handle_event(*event())
    call("/api/calls/delete", {"call_ids": ["EV-1"]})
    v.handle_event(*event())
    assert len(dial.placed) == 1


def test_only_a_signed_in_administrator_can_delete(api):
    call, v, _ = api
    v.handle_event(*event())
    assert call("/api/calls/delete", {"call_ids": ["EV-1"]}, role=None)[0] == 401
    assert call("/api/calls/delete", {"call_ids": ["EV-1"]}, role="agronomist")[0] == 403
    assert call("/api/calls/delete", {"call_ids": []})[0] == 400
    assert len(call("/api/calls")[1]) == 1


def test_a_waiting_call_is_kept_and_says_why(api):
    call, v, dial = api
    dial.status = A.NO_ANSWER
    v.handle_event(*event())
    code, out = call("/api/calls/delete", {"call_ids": ["EV-1", "NOPE"]})
    assert code == 200 and out["deleted"] == [] and "cancel it first" in out["kept"][0]["why"] and len(out["kept"]) == 2


def test_a_weather_log_can_be_deleted_and_today_is_not_called_again(tmp_path):
    d = Scripted((A.ANSWERED, A.ANSWERED))
    s, _ = timed(tmp_path, d)
    s.import_csv(ONE)
    s.fire(D)
    gone = DeletedCalls(s)
    cid = s.calls()[0]["call_id"]
    assert gone.delete([cid], s.calls())["deleted"] == [cid]
    assert gone.split(s.calls())[0] == [] and s.calls()[0]["summary"] == ""
    s.fire(D)
    assert len(d.calls) == 1


def test_a_call_that_rings_again_is_shown_again(tmp_path):
    s, _ = timed(tmp_path, Scripted((A.ANSWERED,)))
    s.import_csv(ONE)
    s.fire(D)
    gone, rows = DeletedCalls(s), s.calls()
    gone.delete([rows[0]["call_id"]], rows)
    again = [{**rows[0], "attempt_id": "ATT-NEW"}]
    assert gone.split(again) == (again, []) and gone.deleted_ids() == []


def test_a_request_to_stop_calls_is_never_hidden(tmp_path):
    s, _ = timed(tmp_path, Scripted((A.ANSWERED,)))
    s.import_csv(ONE)
    s.fire(D)
    gone, rows = DeletedCalls(s), s.calls()
    cid = rows[0]["call_id"]
    gone.delete([cid], rows)
    cases = [{"case_id": cid, "stop_request": {"status": "pending"}}, {"case_id": "other"}]
    assert gone.cases(cases, s.calls) == cases
    assert gone.cases([{"case_id": cid}], s.calls) == []


def test_a_deleted_farmers_waiting_calls_are_cancelled_and_the_other_plot_still_rings(tmp_path):
    v, dial, clock = evening_setup(tmp_path)
    send(v, "EV-V10", "visit_completed", "TA-F010", "C10")
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    send(v, "EV-V11", "visit_completed", "TA-F011", "C11")
    assert v.cancel_for_farmer("TA-F010", "demo", "deleted") == 2
    clock.at = clock.at + timedelta(hours=9, minutes=1)
    v.run_due_retries()
    assert len(dial.placed) == 1 and "Fruit set" in json.dumps(dial.placed[0][1]) and "Leaf spots" not in json.dumps(dial.placed[0][1])
