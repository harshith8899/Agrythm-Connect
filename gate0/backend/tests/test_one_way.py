"""One-way calls (CEO and user, 20 Dec 2026): the message only, chosen on the Settings page. Made-up names only."""
import pytest
from test_visit_calls import Dial, FakeTrustAI, context, make
from weathercall.adapters.dialers import SarvamVisitDialler, simulated_transcript
from weathercall.call_script import Script
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.one_way import heard_to_the_end

EN = ("The vines are growing well.", "The soil is wet, so give less water for now.")
KN = ("ಬಳ್ಳಿಗಳು ಚೆನ್ನಾಗಿ ಬೆಳೆಯುತ್ತಿವೆ.", "ಮಣ್ಣು ತೇವವಾಗಿದೆ, ಸದ್ಯಕ್ಕೆ ನೀರು ಕಡಿಮೆ ಕೊಡಿ.")

KN_ADVICE = "ಮೂರು ವಿಷಯಗಳಿವೆ.\n1. ಯಾವುದೇ ಹಾನಿ ಇಲ್ಲ.\n3. ವೇಳಾಪಟ್ಟಿ ಪಾಲಿಸಿ.\n4. ಸಲಹೆ ಸಿದ್ಧವಾಗ್ತಿದೆ."


class Phone(Dial):
    live, one_way_version, secs = True, 42, 90

    def place(self, phone, language_name, variables):
        self.placed.append((phone, language_name, dict(variables)))
        return ProviderCallResult(self.status, provider_call_id=f"ATT-{len(self.placed)}", duration_s=self.secs)


def ready(tmp_path, dial=None, one_way=True, out=None, **ctx):
    dial = dial or Phone()
    dial.out = out if out is not None else {"call_summary": "Played.", "acknowledged": "yes", "understood": "yes"}
    v = make(tmp_path, dial, FakeTrustAI({**context(), **ctx}), env={"SARVAM_CALL_SCRIPT": "on", "SARVAM_VISIT_IDENTITY": "on"})
    v.write_script = lambda notes, **kw: Script("kn" if kw["language"] == "kn" else "en", KN if kw["language"] == "kn" else EN, EN, "m")
    if one_way:
        v._service.app_settings.save({"conversation": "one_way"}, by="tester")
    return v, dial


def visit(v):
    return v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")


def advisory(**over):
    return {"prescription_id": "RX-1", "prescription_status": "approved", "advisory_kind": "custom",
            "prescription_text": "Advice: " + KN_ADVICE, **over}


def test_two_way_is_the_default_and_nothing_changes(tmp_path):
    v, d = ready(tmp_path, one_way=False)
    visit(v)
    assert v._service.app_settings.values()["conversation"] == "two_way"
    assert "_one_way" not in d.placed[0][2] and d.placed[0][2]["_opening"].endswith("?")


def test_an_observation_call_one_way_is_one_whole_message_without_a_question(tmp_path):
    v, d = ready(tmp_path)
    visit(v)
    sent = d.placed[0][2]
    said = sent["_opening"]
    assert sent["_one_way"] is True and "?" not in said and "call_script" not in sent
    for part in KN if d.placed[0][1] == "Kannada" else [EN[0][1:], EN[1][1:]]:
        assert part in said
    row = v.calls()[0]
    assert row["outcome"] == "Completed" and "not known" in row["next_action"]
    assert row["acknowledged"] == "" and row["understood"] == ""                 # never claimed: he was not asked
    assert row["packet"]["one_way"] is True
    assert v._service.confirmed_calls("TA-F001") == 0                             # nobody was asked who picked up


def test_hanging_up_early_is_called_again(tmp_path):
    d = Phone()
    d.secs = 4
    v, _ = ready(tmp_path, d)
    visit(v)
    row = v.calls()[0]
    assert row["status"] == "retrying" and row["next_try_at"]


def test_a_problem_the_farmer_still_tells_reaches_a_person(tmp_path):
    v, _ = ready(tmp_path, out={"call_summary": "s", "acknowledged": "yes", "farmer_issue": "Worms in the fruit"})
    visit(v)
    assert v.calls()[0]["outcome"] == "Human Escalation"


@pytest.mark.parametrize("ctx, goes_one_way", [
    (advisory(), True),
    (advisory(prescription_text="Advice: Spray 2 ml per litre today."), False),                     # a dose in plain words
    (advisory(advisory_kind="product", prescription_text="1. Neem oil; 2 ml per litre; spray."), False)])
def test_an_advisory_with_a_dose_stays_two_way(tmp_path, ctx, goes_one_way):
    v, d = ready(tmp_path, **ctx)
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    assert bool(d.placed[0][2].get("_one_way")) is goes_one_way
    row = next(c for c in v.calls() if c["event_id"].startswith("AC-"))         # not the after-spray check planned with it
    assert row["packet"]["one_way"] is goes_one_way


def test_without_a_script_the_farmer_is_called_two_way(tmp_path):
    v, d = ready(tmp_path)

    def boom(notes, **kw):
        raise RuntimeError("x")
    v.write_script = boom
    visit(v)
    assert "_one_way" not in d.placed[0][2] and v.calls()[0]["packet"]["one_way"] is False


def test_it_cannot_be_chosen_before_the_agent_version_is_set(tmp_path):
    d = Phone()
    d.one_way_version = 0
    v, _ = ready(tmp_path, d, one_way=False)
    cfg = v._service.app_settings
    assert cfg.page(True)["one_way_ready"] is False
    with pytest.raises(ValueError, match="not set up"):
        cfg.save({"conversation": "one_way"})
    with pytest.raises(ValueError):
        cfg.save({"conversation": "three_way"})


def test_the_history_names_the_change(tmp_path):
    v, _ = ready(tmp_path)
    h = v._service.app_settings.history()[0]
    assert (h["what"], h["old"], h["new"]) == ("Conversation on calls", "Two-way", "One-way")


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


def rx_call(tmp_path, **ctx):
    v, d = ready(tmp_path, language="kn", **advisory(**ctx))
    v.write_script = lambda *a, **kw: pytest.fail("approved advice is never rewritten")
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    return v, d.placed[0][2]


def test_a_plain_advisory_is_said_exactly_with_our_greeting_around_it(tmp_path):
    v, sent = rx_call(tmp_path)
    assert sent["_opening"].split("\n\n")[1] == KN_ADVICE                      # its own numbering, 1, 3, 4, too
    assert v.calls()[0]["packet"]["script"]["text"] == KN_ADVICE                # what the dashboard shows


def test_a_complete_call_script_gets_no_second_greeting(tmp_path):
    _, sent = rx_call(tmp_path, full_script=True)
    assert sent["_opening"] == KN_ADVICE


def test_advice_in_another_language_without_a_translation_is_not_played_one_way(tmp_path):
    _, sent = rx_call(tmp_path, prescription_text="Advice: Water less for now.")
    assert "_one_way" not in sent
