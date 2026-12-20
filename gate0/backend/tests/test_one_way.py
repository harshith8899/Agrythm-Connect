"""One-way calls (user, 20 Dec 2026): a custom advisory that is only played, exactly as written. Made-up names only."""
import pytest
from test_evening_call import MORNING, SEVEN, send
from test_visit_calls import Clock, Dial, FakeTrustAI, context, make
from weathercall.adapters.dialers import SarvamVisitDialler, simulated_transcript
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.one_way import MAX_PARTS, heard_to_the_end, parts

KN_ADVICE = "ನಮಸ್ಕಾರ ರವಿ.\n1. ಯಾವುದೇ ಹಾನಿ ಇಲ್ಲ.\n3. ವೇಳಾಪಟ್ಟಿ ಪಾಲಿಸಿ.\nಶುಭ ದಿನ."


class Phone(Dial):
    live, one_way_version, secs = True, 42, 90

    def place(self, phone, language_name, variables):
        self.placed.append((phone, language_name, dict(variables)))
        return ProviderCallResult(self.status, provider_call_id=f"ATT-{len(self.placed)}", duration_s=self.secs)


def call(tmp_path, dial=None, out=None, **over):
    d = dial or Phone()
    d.out = out if out is not None else {"call_summary": "Played.", "acknowledged": "yes", "understood": "yes"}
    ctx = {**context(), "language": "kn", "prescription_id": "RX-1", "prescription_status": "approved",
           "advisory_kind": "custom", "one_way": True, "prescription_text": "Advice: " + KN_ADVICE, **over}
    v = make(tmp_path, d, FakeTrustAI(ctx), env={"SARVAM_CALL_SCRIPT": "on", "SARVAM_VISIT_IDENTITY": "on"})
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    return next(c for c in v.calls() if c["event_id"].startswith("AC-")), d.placed[0][2], v


def test_one_way_plays_the_text_and_nothing_else(tmp_path):
    row, sent, v = call(tmp_path)
    assert sent["_opening"] == KN_ADVICE and sent["_one_way"] is True            # no greeting, name or goodbye of ours
    assert row["packet"]["one_way"] is True and row["packet"]["script"]["text"] == KN_ADVICE
    assert row["outcome"] == "Completed" and "not known" in row["next_action"]
    assert row["acknowledged"] == "" and row["understood"] == ""                 # never claimed: he was not asked
    assert v._service.confirmed_calls("TA-F001") == 0                             # nobody was asked who picked up


def test_two_way_is_the_default(tmp_path):
    row, sent, v = call(tmp_path, one_way=False)
    assert "_one_way" not in sent and sent["_opening"].endswith("?") and row["packet"]["one_way"] is False
    assert "conversation" not in v._service.app_settings.values()                 # no switch for every call any more


@pytest.mark.parametrize("over", [
    {"prescription_text": "Advice: ನೀರಿಗೆ 2 ml per litre ಸಿಂಪಡಿಸಿ."},                                  # an amount of a product
    {"advisory_kind": "product", "prescription_text": "1. Neem oil; 2 ml per litre; spray."}])
def test_what_is_never_played_one_way(tmp_path, over):
    row, sent, _ = call(tmp_path, **over)
    assert "_one_way" not in sent and row["packet"]["one_way"] is False


def test_it_is_played_in_the_language_it_was_written_in(tmp_path):
    _, sent, v = call(tmp_path, prescription_text="Advice: Hello. Water less for now.")
    assert sent["_opening"] == "Hello. Water less for now." and v.dialler.placed[0][1] == "English"      # the farmer speaks Kannada


def test_without_the_agent_version_it_goes_two_way(tmp_path):
    d = Phone()
    d.one_way_version = 0
    assert "_one_way" not in call(tmp_path, d)[1]


def test_hanging_up_early_is_called_again(tmp_path):
    d = Phone()
    d.secs = 1
    row, _, _ = call(tmp_path, d)
    assert row["status"] == "retrying" and row["next_try_at"]


def test_a_problem_the_farmer_still_tells_reaches_a_person(tmp_path):
    row, _, _ = call(tmp_path, out={"call_summary": "s", "acknowledged": "yes", "farmer_issue": "Worms in the fruit"})
    assert row["outcome"] == "Human Escalation"


class TwoPlots:
    """Two plots of one farmer (same phone): one advisory one-way, the other as usual."""
    def __init__(self, second_one_way=False):
        rx = {"language": "kn", "prescription_id": "RX-1", "prescription_status": "approved", "advisory_kind": "custom"}
        self.ctx = {"TA-F010": context(farmer_id="TA-F010", cycle_id="C10", plot="190/8", observations="Leaf spots", one_way=True,
                                       prescription_text="Advice: " + KN_ADVICE, **rx),
                    "TA-F011": context(farmer_id="TA-F011", cycle_id="C11", plot="190/7", observations="", one_way=second_one_way,
                                       prescription_text="Advice: ನೀರು ಕಡಿಮೆ ಕೊಡಿ.", **rx)}

    def context(self, farmer_id):
        return self.ctx[farmer_id]

    def post_outcome(self, outcome):
        pass


def at_the_set_time(tmp_path, trust, *events):
    d, clock = Phone(), Clock(MORNING)
    v = make(tmp_path, d, trust, now=clock, env={"GATE0_EVENING_CALL_AT": "19:00"})
    for n, (kind, fid) in enumerate(events):
        send(v, f"EV-{n}", kind, fid, "C" + fid[-2:])
    clock.at = SEVEN
    v.run_due_retries()
    return v, [p[2] for p in d.placed]


def test_at_the_set_time_it_is_exact_too_and_covers_the_visit(tmp_path):
    v, sent = at_the_set_time(tmp_path, TwoPlots(), ("visit_completed", "TA-F010"), ("prescription_approved", "TA-F010"))
    assert [s["_opening"] for s in sent] == [KN_ADVICE]                          # what was seen is not joined to it
    rows = {c["event_id"]: c for c in v.calls()}
    assert rows["EV-0"]["status"] == "skipped" and rows["EV-1"]["status"] == "completed"


def test_another_plot_gets_its_own_call_one_after_the_other(tmp_path):
    v, sent = at_the_set_time(tmp_path, TwoPlots(), ("prescription_approved", "TA-F010"), ("prescription_approved", "TA-F011"))
    assert len(sent) == 2 and "_one_way" not in sent[0] and sent[1]["_opening"] == KN_ADVICE
    assert {c["status"] for c in v.calls()} == {"completed"}


def test_two_one_way_plots_are_two_calls(tmp_path):
    _, sent = at_the_set_time(tmp_path, TwoPlots(True), ("prescription_approved", "TA-F010"), ("prescription_approved", "TA-F011"))
    assert sorted(s["_opening"] for s in sent) == sorted([KN_ADVICE, "ನೀರು ಕಡಿಮೆ ಕೊಡಿ."])


def test_sarvam_gets_the_one_way_version_and_only_then_call_style():
    d = SarvamVisitDialler.__new__(SarvamVisitDialler)
    sent = []
    d.org = d.ws = d.app = d.connection_id = d.agent_phone = "x"
    d.app_version, d.one_way_version = 39, 41
    d._now = lambda: None
    d._request = lambda url, body=None: sent.append(body["app_config"]) or {"attempt_id": "A"}
    d._wait_for_outcome = lambda a, s: None
    d.place("9876543210", "Kannada", {"_opening": "Hello", "_one_way": True, "call_type": "visit_acknowledgement"})
    d.place("9876543210", "Kannada", {"_opening": "Hello"})
    assert [s["app_version"] for s in sent] == [41, 39]
    assert sent[0]["agent_variables"]["call_style"] == "one_way" and "call_style" not in sent[1]["agent_variables"]
    assert "_one_way" not in sent[0]["agent_variables"] and sent[0]["app_overrides"]["initial_bot_message"] == "Hello"


def test_how_much_was_heard_and_the_simulated_call():
    text = "x" * 1400                                        # about 100 seconds
    assert heard_to_the_end(text, 80) and not heard_to_the_end(text, 40)
    turns = simulated_transcript({"_one_way": True, "_opening": "The message."})
    assert len(turns) == 1 and turns[0]["text"].endswith("The message.")


def looked_up(turns, **said):
    """outputs() of a finished call, and how many times Sarvam was asked."""
    import datetime
    d, looks = SarvamVisitDialler.__new__(SarvamVisitDialler), []
    d.org = d.ws = d.app = d.inbound_app = "x"
    d._now = lambda: datetime.datetime(2026, 12, 20, 15, 12)
    d._sleep, d.poll_every = (lambda s: None), (lambda s: 0)
    d._request = lambda url, body=None: looks.append(1) or {"items": [
        {"attempt_id": "A1", "interaction_id": "20261220/x", "agent_variables": {"call_summary": "", **said}}]}
    d._transcript = lambda iid, app="": turns
    return d.outputs("A1"), len(looks)


def test_an_ended_one_way_call_is_read_at_once():
    """It has no summary, and waiting a minute for one kept the call 'In Call' on the dashboard (20 Dec 2026)."""
    agent, farmer = {"speaker": "Agent", "text": "The message."}, {"speaker": "Farmer", "text": "There are worms"}
    out, looks = looked_up([agent], call_style="one_way")
    assert looks == 1 and out["transcript"] == [agent]
    out, looks = looked_up([agent, farmer], call_style="one_way", farmer_issue="Worms")      # a note may still come: a short wait
    assert looks == 5 and out["farmer_issue"] == "Worms" and out["transcript"][1] == farmer
    assert looked_up([agent])[1] == 20                                                         # two-way: as before


def test_the_log_says_the_call_ended_while_the_notes_are_read(tmp_path):
    from weathercall.server import visit_call_rows
    seen = []

    class Reading(Phone):
        def place(self, *a):
            seen.append(shown())
            return super().place(*a)

        def outputs(self, attempt_id):
            seen.append(shown())
            return super().outputs(attempt_id)
    v = make(tmp_path, Reading(), FakeTrustAI())
    shown = lambda: next(r["disposition"] for r in visit_call_rows(v.calls(), []) if r["status"] == "In Call")
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert "ended" not in seen[0] and seen[1].startswith("Call ended")


@pytest.mark.parametrize("text", [
    "Hello.", KN_ADVICE, "No full stop at all " * 40,
    "\n".join(f"{n}. ಹೊಲದಲ್ಲಿ ಬಲೆಗಳನ್ನು ಅಳವಡಿಸಿ. ವೇಳಾಪಟ್ಟಿ 19.19.19 ಪಾಲಿಸಿ, 2.5 ದಿನ ಕಾಯಿರಿ!" for n in range(1, 25))])
def test_the_parts_are_the_text_and_nothing_else(text):
    got = parts(text)
    assert 1 <= len(got) <= MAX_PARTS and "".join("".join(got).split()) == "".join(text.split())
    assert not any(p.rstrip(".").isdigit() or p.split()[-1].rstrip(".").isdigit() for p in got)      # "3." stays with its point


def test_a_usual_script_is_cut_into_short_parts():
    got = parts("\n".join(["ನಮಸ್ಕಾರ ರವಿ ಅವರೇ. ನಿಮ್ಮ ಬೆಳೆ ಬಗ್ಗೆ ಕರೆ ಮಾಡಿದ್ದೇನೆ."] + [f"{n}. " + "ಬಲೆಗಳನ್ನು ಅಳವಡಿಸಿ ಮತ್ತು " * 5 + "ನೋಡಿ." for n in (1, 2, 3, 4)]))
    assert len(got) > 1 and all(len(p) <= 220 for p in got)
