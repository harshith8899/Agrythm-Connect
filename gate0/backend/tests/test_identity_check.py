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
def test_a_first_call_asks_who_it_is_in_the_opening_then_goes_straight_to_the_message():
    # like the weather call (user, 9 Dec 2026): one opening says who and why and asks the one question
    t = simulated_transcript({**BASE, "identity_check": "yes", "call_topic": "the visit to your ginger field"})
    agent = said(t)
    assert t[0]["speaker"] == "Agent" and "from Agrythm, calling about the visit to your ginger field" in t[0]["text"]
    assert t[0]["text"].endswith("Am I speaking with Ravi?")
    assert agent.count("Am I speaking with") == 1
    assert "few minutes" not in agent                            # no second 'do you have time' after the name
    assert t[1]["speaker"] == "Farmer" and "visited your ginger field" in t[2]["text"]


def test_a_later_call_never_asks_who_it_is_and_waits_for_the_farmer_first():
    t = simulated_transcript({**BASE, "identity_check": "no", "call_topic": "the visit to your ginger field"})
    assert "Am I speaking with" not in said(t)
    assert t[0]["text"].endswith("calling about the visit to your ginger field. Do you have a few minutes?")
    assert t[1]["speaker"] == "Farmer"                         # nothing more is said until the farmer answers
    assert "visited your ginger field" in said(t)


# ---- the opening sent as the call's greeting ----------------------------------------------------------------------------
def test_the_opening_is_built_per_language_without_honorifics():
    from weathercall.call_openings import call_opening
    for lang in ("English", "Hindi", "Kannada", "Telugu", "Marathi"):
        for ct in ("visit_acknowledgement", "prescription", "fpo_ready"):
            for ask in (True, False):
                text = call_opening(ct, lang, "Ramu", "Chetan Dabke", "Ginger", ask)
                assert "Agrythm" in text and "Chetan Dabke" in text and "ginger" in text
                assert ("Ramu" in text) is ask                      # the name only when asking who it is
                for honorific in (" ji", "जी", "ಅವರೇ", "గారు"):
                    assert honorific not in text


def test_the_sarvam_call_sends_the_opening_as_its_greeting_not_as_a_variable():
    from weathercall.adapters.dialers import SarvamDialler
    d = SarvamDialler.__new__(SarvamDialler)
    d.org, d.ws, d.app, d.app_version, d.connection_id, d.agent_phone = "o", "w", "a", 10, "c", "+911"
    sent = {}
    d._request = lambda url, body=None: sent.update(body or {}) or {"attempt_id": "A1"}
    d._wait_for_outcome = lambda attempt, started: "done"
    d._now = lambda: None
    assert d.place("9999999999", "Kannada", {"farmer_name": "Ramu", "_opening": "Namaste ..."}) == "done"
    cfg = sent["app_config"]
    assert "_opening" not in cfg["agent_variables"] and cfg["agent_variables"]["farmer_name"] == "Ramu"
    # also in the per-language greeting, which Sarvam prefers: else the agent's incoming-line greeting is said (13 Dec 2026)
    assert cfg["app_overrides"] == {"initial_language_name": "Kannada", "initial_bot_message": "Namaste ...",
                                    "multilingual_initial_bot_message": {"language_text_mapping": {"Kannada": "Namaste ..."},
                                                                         "default_language": "Kannada"}}


def test_a_short_call_without_a_summary_still_keeps_its_transcript():
    from weathercall.adapters.dialers import SarvamDialler
    d = SarvamDialler.__new__(SarvamDialler)
    d.org, d.ws, d.app, d.inbound_app = "o", "w", "a", "a"
    d.output_vars = ("call_summary", "acknowledged")
    d._now = lambda: __import__("datetime").datetime(2026, 12, 13, 19, 34)
    d._sleep = lambda s: None
    d.poll_every = lambda s: 0
    d._request = lambda url, body=None: {"items": [{"attempt_id": "A1", "interaction_id": "20261213/x",
                                                    "agent_variables": {"call_summary": "", "acknowledged": "no_response"}}]}
    d._transcript = lambda iid, app="": [{"role": "Agent", "text": "Namaste"}]
    out = d.outputs("A1")
    assert out["transcript"] == [{"role": "Agent", "text": "Namaste"}] and out["acknowledged"] == "no_response"
