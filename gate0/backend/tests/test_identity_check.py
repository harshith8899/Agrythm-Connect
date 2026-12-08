"""'Am I speaking with ...' only on a farmer's first calls (user, 8 Dec 2026): asking every time frustrates the farmer.
After GATE0_IDENTITY_CHECK_CALLS (3) answered calls of any kind, the call opens with 'Namaste, we are calling from
Agrythm. Do you have a few minutes to talk about ...?' instead, so the farmer is engaged before the message starts."""
from test_visit_calls import Dial, FakeTrustAI, context, make
from weathercall.adapters.dialers import simulated_transcript
from weathercall.call_packet import call_topic

BASE = {"farmer_name": "Ravi", "agronomist_name": "Chetan Dabke", "crop_name": "Ginger", "call_type": "visit_acknowledgement"}


def said(turns, who="Agent"):
    return " ".join(t["text"] for t in turns if t["speaker"] == who)


def test_the_topic_names_what_the_call_is_about():
    assert call_topic("visit_acknowledgement", "Ginger") == "the visit to your ginger field"
    assert call_topic("prescription", "Ginger") == "the advisory for your ginger crop"
    assert call_topic("fpo_ready", "Ginger") == "the products for your ginger crop"


def seed(v, n, acknowledged="yes", status="completed"):
    """n earlier calls to the farmer, already finished."""
    for i in range(n):
        v.db.execute("INSERT INTO visit_calls(event_id, received_at, event_type, farmer_id, status, outcome, acknowledged) "
                     "VALUES(?,?,?,?,?,?,?)", (f"OLD-{i}", "2026-12-01T10:00:00+05:30", "visit_completed", "TA-F001", status,
                                               "Completed" if status == "completed" else "Unresolved", acknowledged))
    v.db.commit()


def next_call(tmp_path, earlier, env=None, **kw):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context()), env={"SARVAM_VISIT_IDENTITY": "on", **(env or {})})
    seed(v, earlier, **kw)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    return dial.placed[0][2]


def test_the_first_three_calls_ask_who_it_is_and_later_ones_do_not(tmp_path):
    for earlier, expected in ((0, "yes"), (2, "yes"), (3, "no"), (7, "no")):
        (tmp_path / str(earlier)).mkdir()
        sent = next_call(tmp_path / str(earlier), earlier)
        assert sent["identity_check"] == expected, earlier
        assert sent["call_topic"] == "the visit to your ginger field"


def test_the_number_of_checked_calls_is_a_setting(tmp_path):
    assert next_call(tmp_path, 1, env={"GATE0_IDENTITY_CHECK_CALLS": "1"})["identity_check"] == "no"


def test_a_live_agent_gets_the_new_details_only_once_it_declares_them(tmp_path):
    class Live(Dial):
        live = True
    dial = Live()
    v = make(tmp_path, dial, FakeTrustAI(context()))
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert "identity_check" not in dial.placed[0][2] and "call_topic" not in dial.placed[0][2]


def test_unanswered_or_unconfirmed_calls_do_not_count(tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    assert next_call(tmp_path / "a", 5, status="no_answer", acknowledged="")["identity_check"] == "yes"
    assert next_call(tmp_path / "b", 5, acknowledged="no_response", status="failed")["identity_check"] == "yes"


# ---- the simulated conversation -----------------------------------------------------------------------------------------
def test_a_first_call_asks_once_who_it_is_then_asks_for_a_few_minutes():
    t = simulated_transcript({**BASE, "identity_check": "yes", "call_topic": "the visit to your ginger field"})
    agent = said(t)
    assert t[0]["speaker"] == "Agent" and "calling from Agrythm" in t[0]["text"] and "Am I speaking with Ravi ji?" in t[0]["text"]
    assert agent.count("Am I speaking with") == 1
    assert "Do you have a few minutes to talk about the visit to your ginger field?" in agent
    assert t[1]["speaker"] == "Farmer"


def test_a_later_call_never_asks_who_it_is_and_waits_for_the_farmer_first():
    t = simulated_transcript({**BASE, "identity_check": "no", "call_topic": "the visit to your ginger field"})
    assert "Am I speaking with" not in said(t)
    assert "Do you have a few minutes to talk about the visit to your ginger field?" in t[0]["text"]
    assert t[1]["speaker"] == "Farmer"                         # nothing more is said until the farmer answers
    assert "visited your ginger field" in said(t)
