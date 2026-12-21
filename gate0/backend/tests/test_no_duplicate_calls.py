"""The same visit or advisory sent twice rings the farmer once (user, 19 Dec 2026). Made-up data only."""
import json
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "trust_ai_demo"))
from mock_trust_ai import MockTrustAI  # noqa: E402
from test_fpo_calls import RX, heard  # noqa: E402
from test_visit_calls import Clock, Dial, FakeTrustAI, context, event, make  # noqa: E402
from weathercall.contracts import AttemptStatus  # noqa: E402


def visit(eid, **over):
    return event(**{"event_id": eid, "visit_id": "V-1" if eid in ("A", "E0") else f"V-{eid}", **over})


def advisory(eid, version="1", **over):
    return event(**{"event_id": eid, "type": "prescription_approved", "prescription_id": "RX-1", "visit_id": "", "prescription_version": version, **over})


def test_a_visit_sent_twice_is_one_call(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial)
    assert v.handle_event(*visit("A"))[0] == 202 and len(dial.placed) == 1
    code, out = v.handle_event(*visit("B"))                                  # a second press: new ids, the same day
    assert (code, out["status"], out["duplicate_of"]) == (200, "duplicate", "A")
    assert len(dial.placed) == 1 and len(v.calls()) == 1


def test_a_visit_on_another_day_or_for_another_crop_is_its_own_call(tmp_path):
    v = make(tmp_path, Dial())
    v.handle_event(*visit("A"))
    assert v.handle_event(*visit("B", occurred_at="2026-12-01T11:00:00+05:30"))[0] == 202
    assert v.handle_event(*visit("C", cycle_id="TA-C999"))[0] == 202


def test_a_waiting_visit_call_takes_the_newest_visit_record(tmp_path):
    clock, dial = Clock(), Dial()
    v = make(tmp_path, dial, env={"GATE0_VISIT_CALL_DELAY_HOURS": "4", "GATE0_CALL_WINDOW": "00:00-23:59"}, now=clock)
    v.handle_event(*visit("A"))
    assert not dial.placed and v.handle_event(*visit("B"))[1]["duplicate_of"] == "A"
    assert v._row("A")["visit_id"] == "V-B"
    clock.at += timedelta(hours=5)
    v.run_due_retries()
    assert len(v.calls()) == 1


def test_a_farmer_who_was_not_reached_can_be_called_again(tmp_path):
    dial = Dial(status=AttemptStatus.NO_ANSWER)
    v = make(tmp_path, dial)
    v.handle_event(*visit("A"))
    v._update("A", status="no_answer")                                        # every try used up
    assert v.handle_event(*visit("B"))[0] == 202


@pytest.fixture
def rx(tmp_path):
    dial = Dial(out=heard(procured="yes", understood="yes"))
    return make(tmp_path, dial, FakeTrustAI(context(**RX))), dial


def test_the_same_advisory_twice_is_one_call_and_a_changed_one_is_a_new_call(rx):
    v, dial = rx
    v.handle_event(*advisory("A"))
    n = len(dial.placed)
    assert n == 1 and v.handle_event(*advisory("B"))[1]["duplicate_of"] == "A" and len(dial.placed) == n
    assert v.handle_event(*advisory("C", version="2"))[0] == 202 and len(dial.placed) == n + 1


def test_a_waiting_advisory_is_not_queued_twice_even_when_changed(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context(**RX)), env={"GATE0_ADVISORY_FPO_WAIT": "12"})
    v.handle_event(*advisory("A"))
    assert not dial.placed and v.handle_event(*advisory("B", version="2"))[1]["duplicate_of"] == "A"      # it reads the newest when it rings


def test_two_at_the_same_moment_are_one_call(tmp_path):
    dial = Dial()
    v = make(tmp_path, dial)
    got = []
    ts = [threading.Thread(target=lambda i=i: got.append(v.handle_event(*visit(f"E{i}", visit_id="V-1"))[0])) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got) == [200] * 5 + [202] and len(dial.placed) == 1


def test_visit_done_pressed_twice_keeps_one_visit_with_the_newest_observations(tmp_path):
    v = make(tmp_path, Dial(), env={"GATE0_VISIT_CALL_DELAY_HOURS": "4"})

    class Answer:
        status = 202

        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def send(req, timeout=None):
        _, out = v.handle_event(req.data, req.get_header("X-trustai-signature"))
        return Answer(json.dumps(out).encode())
    a = MockTrustAI(db_target=str(tmp_path / "farm.db"), state_path=tmp_path / "none.json", background=False, opener=send, now=Clock(),
                    env={"CONNECT_EVENTS_URL": "http://connect.test/api/trust-ai/events", "TRUST_AI_WEBHOOK_SECRET": v.secret})
    v.trust_ai.context = lambda fid: {**context(), "visit_id": a._visits(fid)[-1]["visit_id"]}
    first = a.complete_visit("TA-F001", "Asha Rao", "Leaf spots")
    second = a.complete_visit("TA-F001", "Asha Rao", "Leaf spots, and dry soil")
    assert not first["again"] and second["again"] and second["visit"]["visit_id"] == first["visit"]["visit_id"]
    f = a.farmer("TA-F001")
    assert [x["observations"] for x in f["visits"]] == ["Leaf spots, and dry soil"]
    assert [e["event_id"] for e in f["events"]] == [first["event"]["event_id"]] and len(v.calls()) == 1
    a.close()
