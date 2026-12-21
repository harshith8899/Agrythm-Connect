"""Cancelling calls that are waiting in the queue (user, 7 Dec 2026): a weather retry, a farmer not yet called in a
running send, and a visit or advisory call that is retrying. A call on the phone is never stopped."""
import json
import threading
import urllib.error
import urllib.request
from datetime import timedelta
from http.server import ThreadingHTTPServer

import pytest

from test_dashboard_service import A, D, ONE, T0, Scripted, timed
from test_visit_calls import Clock, Dial, event, make as make_visits
from weathercall.server import make_handler


def test_a_weather_retry_can_be_cancelled_and_never_runs(tmp_path):
    d = Scripted((A.NO_ANSWER, A.NO_ANSWER, A.NO_ANSWER))
    s, clock = timed(tmp_path, d)
    s.import_csv(ONE)
    s.fire(D)
    assert s.calls()[0]["status"] == "Retrying"
    assert s.cancel_queued("F1", D, "demo", "farmer called us") == ["retry"]
    c = s.calls()[0]
    assert c["status"] != "Retrying" and c["next_attempt_at"] is None
    case = s.state_store.get_case(f"F1-{D.isoformat()}")
    assert case is None or (case["call_state"] != "S06" and case["pending_retry_at"] == "")
    clock["now"] = T0 + timedelta(minutes=30)
    assert s.run_due_retries() == 0 and len(d.calls) == 1


def test_cancelling_when_nothing_waits_says_so(tmp_path):
    s, _ = timed(tmp_path, Scripted((A.ANSWERED,)))
    s.import_csv(ONE)
    s.fire(D)
    with pytest.raises(ValueError, match="nothing"):
        s.cancel_queued("F1", D, "demo")


def test_a_farmer_still_in_a_running_send_is_taken_out_and_never_dialled(tmp_path):
    d = Scripted((A.ANSWERED,))
    s, _ = timed(tmp_path, d)
    s.import_csv(ONE)
    s.running = True                                              # a send is under way and F1 is still In Queue
    s._live_set("F1", D, "daily", 1, "queued")
    assert s.cancel_queued("F1", D, "demo") == ["queued call"]
    s.running = False
    s.fire(D)                                                     # the send reaches F1: skipped, not dialled
    assert d.calls == [] and s.calls()[0]["status"] == "Skipped"


def test_a_retrying_visit_call_can_be_cancelled_and_trust_ai_is_told(tmp_path):
    from test_visit_calls import FakeTrustAI
    clock, dial, trust = Clock(), Dial(status=A.NO_ANSWER), FakeTrustAI()
    v = make_visits(tmp_path, dial, trust, now=clock)
    v.handle_event(*event())
    assert v.calls()[0]["status"] == "retrying"
    assert v.cancel("EV-1", "demo") == "cancelled"
    row = v.calls()[0]
    assert row["status"] == "cancelled" and "Cancelled by demo" in row["next_action"] and row["next_try_at"] == ""
    assert trust.outcomes[-1]["status"] == "cancelled"
    case = v.state_store.get_case("EV-1")
    assert case["call_state"] == "S05" and case["pending_retry_at"] == ""      # no longer shown as Retry Scheduled
    clock.at = clock.at + timedelta(minutes=30)
    assert v.run_due_retries() == 0 and len(dial.placed) == 1
    with pytest.raises(ValueError):
        v.cancel("EV-1", "demo")                                  # nothing waits any more


@pytest.fixture
def api(tmp_path):
    clock, dial = Clock(), Dial(status=A.NO_ANSWER)
    v = make_visits(tmp_path, dial, now=clock)
    s = v._service
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s, {"*"}, token="T", require_auth=True, visits=v))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def post(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body or {}).encode(), method="POST",
                                     headers={"X-API-Token": "T", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield post, v, dial
    srv.shutdown()
    srv.server_close()


def test_the_api_cancels_one_call_or_everything_waiting(api):
    post, v, dial = api
    v.trust_ai.ctx = {**v.trust_ai.ctx, "visit_id": ""}
    v.handle_event(*event())
    v.handle_event(*event(event_id="EV-2", visit_id="V-2", occurred_at="2026-12-01T11:00:00+05:30"))   # another visit
    assert post("/api/calls/EV-1/cancel", {"reason": "test"}) == (200, {"cancelled": ["visit call"], "call_id": "EV-1"})
    assert post("/api/calls/EV-1/cancel")[0] == 400                 # already cancelled
    assert post("/api/queue/cancel-all") == (200, {"cancelled": 1})  # EV-2
    assert {c["status"] for c in v.calls()} == {"cancelled"}
    assert post("/api/calls/NOPE/cancel")[0] == 400
