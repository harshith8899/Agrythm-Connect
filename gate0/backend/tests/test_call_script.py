"""The observation call as a point-by-point script (user and agronomist, 20 Dec 2026). Gemini is never asked here."""
import io
import json
import urllib.error
from datetime import date

import pytest
from test_visit_calls import Dial, FakeTrustAI, context, make
from weathercall.adapters.dialers import simulated_transcript
from weathercall.call_script import Script, ScriptError, goodbye, problem, write_script

NOTES = "leaf spots, too much water poured, no damage by ants, apply 19:19:19 as per schedule"
EN = ["There is no damage from ants, so there is no need to worry.", "There are spots on the leaves. Send a photo if they spread."]
KN = ["ಇರುವೆಗಳಿಂದ ಹಾನಿ ಇಲ್ಲ, ಆತಂಕ ಬೇಡ.", "ಎಲೆಗಳ ಮೇಲೆ ಕಲೆಗಳು ಕಾಣಿಸಿವೆ. ಹೆಚ್ಚಾದರೆ ಫೋಟೋ ಕಳುಹಿಸಿ."]
KEY = {"GEMINI_API_KEY": "test"}


def gemini(*answers):
    """Each request gets the next answer; an exception is raised. Keeps what was asked."""
    asked, left = [], list(answers)

    def opener(req, timeout=0):
        asked.append(json.loads(req.data)["contents"][0]["parts"][0]["text"])
        a = left.pop(0)
        if isinstance(a, Exception):
            raise a
        return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(a)}]}}]}).encode())
    opener.asked = asked
    return opener


def test_points_become_the_script_with_count_order_and_contact():
    s = write_script(NOTES, language="kn", crop="Watermelon", env=KEY, opener=(g := gemini({"points_en": ["A draft."], "points": ["A draft."]}, {"points_en": EN, "points": KN})))
    assert "<draft>" not in g.asked[0] and "A draft." in g.asked[1]      # written, then read against the notes once more
    facts = dict(agronomist="Chetan Dabke", crop="Watermelon", visit_day=date(2026, 12, 19))
    en, kn = s.text(english=True, **facts), s.text(**facts)
    assert en.startswith("I have two quick points from Chetan Dabke's December 19 visit to your watermelon field.")
    assert "\n\nFirst, there is no damage" in en and "\n\nSecond, there are spots" in en
    assert en.endswith("reach out to Chetan Dabke.")
    assert "ಎರಡು ವಿಷಯಗಳನ್ನು" in kn and "ಮೊದಲನೆಯದು, " + KN[0] in kn and "ಕಲ್ಲಂಗಡಿ" in kn
    for text in (en, kn):                                   # the earlier decisions: no "AI", no title after a name
        assert "AI" not in text and " sir" not in text and "ಸರ್" not in text and "ಅವರೇ" not in text


def test_the_goodbye_follows_the_hour():
    assert goodbye("en", 10).endswith("good day.") and goodbye("en", 20).endswith("good night.")
    assert goodbye("Telugu", 21) == "ధన్యవాదాలు. శుభరాత్రి."


@pytest.mark.parametrize("points_en, why", [
    (["Apply 25 kg of fertilizer."], "number"),                                  # not in the notes
    (["Spray 19 ml per litre."], "amount"),                                      # in the notes as a number, but an amount
    (["Spray mancozeb on the leaves."], "pesticide"),                            # he never named it
])
def test_what_is_never_read_to_a_farmer(points_en, why):
    assert why in problem(points_en, points_en, NOTES, "", "en")


def test_mixed_scripts_and_the_wrong_language_are_refused():
    assert "letters" in problem(["నీటిని తగ్గಿಸಿ ఇవ్వండి."], ["Give less water."], NOTES, "", "te")
    assert "language" in problem(["Give less water."], ["Give less water."], NOTES, "", "te")
    assert problem(["19:19:19 ಕೊಡಿ."], ["Give 19:19:19."], NOTES, "", "kn") == ""          # a grade, not an amount


def test_a_bad_script_is_asked_for_again_then_given_up():
    bad, good = {"points_en": ["Use 99 bags."], "points": ["Use 99 bags."]}, {"points_en": EN, "points": EN}
    g = gemini(urllib.error.HTTPError("u", 503, "busy", {}, None), good, bad, good)
    assert write_script(NOTES, language="en", env=KEY, opener=g).points == tuple(EN)
    with pytest.raises(ScriptError):
        write_script(NOTES, language="en", env=KEY, opener=gemini(*[bad] * 6))
    with pytest.raises(ScriptError):
        write_script(NOTES, language="en", env={}, opener=gemini())


def call(tmp_path, writer, env=None):
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(context()), env={"SARVAM_CALL_SCRIPT": "on", **(env or {})})
    v.write_script = writer
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    return v, dial.placed[0][2]


def test_the_call_carries_the_script_and_the_dashboard_shows_it(tmp_path):
    v, sent = call(tmp_path, lambda notes, **kw: Script("en", tuple(EN), tuple(EN), "m"))
    assert "First, there is no damage from ants" in sent["call_script"] and sent["call_goodbye"]
    assert v.calls()[0]["packet"]["script"]["text"] == sent["call_script"] and "script" not in v.calls()[0]
    said = " ".join(t["text"] for t in simulated_transcript(sent))
    assert sent["call_script"] in said and said.endswith(sent["call_goodbye"])


def test_a_script_that_fails_never_stops_the_call(tmp_path):
    def boom(notes, **kw):
        raise ScriptError("Gemini answered with an error (503)")
    v, sent = call(tmp_path, boom)
    assert sent["call_script"] == "" and sent["observations_text" if "observations_text" in sent else "call_goodbye"] is not None
    assert "503" in v.calls()[0]["packet"]["script"]["error"]


def test_off_by_default(tmp_path):
    _, sent = call(tmp_path, None, env={"SARVAM_CALL_SCRIPT": ""})
    assert "call_script" not in sent                        # an agent that does not know it would refuse the call


@pytest.mark.parametrize("advice, pointed", [("Namaste. Water less for now. Follow the schedule.", True),
                                              ("Spray 2 ml per litre today.", False)])          # an amount: exactly as approved
def test_a_custom_advisory_is_told_in_points_in_his_language(tmp_path, advice, pointed):
    ctx = {**context(), "prescription_id": "RX-1", "prescription_status": "approved", "advisory_kind": "custom",
           "prescription_text": "Advice: " + advice}
    dial, asked = Dial(), []
    v = make(tmp_path, dial, FakeTrustAI(ctx), env={"SARVAM_CALL_SCRIPT": "on"})
    v.write_script = lambda notes, **kw: asked.append(kw["advice"]) or Script("kn", tuple(KN), tuple(EN), "m")
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    sent = dial.placed[0][2]["prescription_text"]
    if pointed:
        assert asked == [advice] and sent.startswith("Advice: ಮೊದಲನೆಯದು, ") and KN[1] in sent
        assert v.calls()[0]["packet"]["script"]["text_en"].startswith("First, there is no damage")
    else:
        assert asked == [] and sent == "Advice: " + advice
