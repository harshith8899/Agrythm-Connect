"""The observation call as a point-by-point script (user and agronomist, 20 Dec 2026). Gemini is never asked here."""
import io
import json
import urllib.error
from datetime import date

import pytest
from test_visit_calls import Dial, FakeTrustAI, context, make
from weathercall.adapters.dialers import simulated_transcript
from weathercall.call_script import Script, ScriptError, day_words, goodbye, problem, translate_advice, translation_problem, write_script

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


# ---- an approved advisory is said exactly as approved (20 Dec 2026, after Dot's patch) --------------------------------
KN_ADVICE = "ಮೂರು ವಿಷಯಗಳಿವೆ.\n1. ಯಾವುದೇ ಹಾನಿ ಇಲ್ಲ.\n3. ವೇಳಾಪಟ್ಟಿ ಪಾಲಿಸಿ.\n4. 5 ದಿನದೊಳಗೆ ಕೊಯ್ಲು ಮಾಡಿ."


@pytest.mark.parametrize("advice", [KN_ADVICE, "Spray 2 ml per litre today.", KN_ADVICE * 30])
def test_two_way_gets_the_approved_advisory_unchanged(tmp_path, advice):
    ctx = {**context(), "prescription_id": "RX-1", "prescription_status": "approved", "advisory_kind": "custom",
           "prescription_text": "Advice: " + advice}
    dial = Dial()
    v = make(tmp_path, dial, FakeTrustAI(ctx), env={"SARVAM_CALL_SCRIPT": "on"})
    v.write_script = lambda *a, **kw: pytest.fail("approved advice is never rewritten")
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    assert dial.placed[0][2]["prescription_text"] == "Advice: " + advice


def test_a_translation_is_checked_line_by_line():
    en = "Three points.\n1. No damage.\n3. Follow the schedule.\n4. Harvest within 5 days."
    assert translation_problem(en, KN_ADVICE, "kn") == ""
    assert "lines" in translation_problem(en, KN_ADVICE.replace("\n3.", " 3."), "kn")
    assert "number" in translation_problem(en, KN_ADVICE.replace("5", "6"), "kn")
    assert "number" in translation_problem("Give 2 kg.\nGive 5 kg.", "5 ಕೆಜಿ ಕೊಡಿ.\n2 ಕೆಜಿ ಕೊಡಿ.", "kn")       # swapped
    assert "language" in translation_problem(en, en, "kn")


def test_a_refused_translation_is_asked_for_again():
    g = gemini({"translation": "8 ದಿನ."}, {"translation": "5 ದಿನ."})
    assert translate_advice("5 days.", language="kn", env=KEY, opener=g) == "5 ದಿನ." and "refused" in g.asked[1]
    with pytest.raises(ScriptError):
        translate_advice("5 days.", language="kn", env=KEY, opener=gemini(*[{"translation": "5 days."}] * 6))


def test_words_that_are_only_true_on_one_day_are_found_in_every_language():
    assert day_words("Three observations done by the agronomist today. The crop is 43 days old.") == ["today", "43 days old"]
    assert day_words("ಇಂದು ಮಾಡಿದ ಮೂರು ವೀಕ್ಷಣೆಗಳು.") == ["ಇಂದು"] and day_words("ఈరోజు చూశారు, రేపు నీరు వద్దు.") == ["ఈరోజు", "రేపు"]
    assert day_words("आज पानी मत दीजिए।") == ["आज"]
    for fine in ("On 19 December the vines were growing well. No water for 2 days.", "ಡಿಸೆಂಬರ್ 19ರಂದು ನೋಡಿದ್ರು. ಹೊಲದಿಂದ ನೀರು ತೆಗೆಯಿರಿ.",
                 "నిన్ను చూశారు. డిసెంబర్ 19న.", "आजकल अच्छी बढ़त है।"):
        assert day_words(fine) == []


@pytest.mark.parametrize("text, found", [
    ("Wetter: [confirmed amount per barrel]", ["[confirmed amount per barrel]"]), ("ವೆಟರ್: [ಪ್ರಮಾಣ]", ["[ಪ್ರಮಾಣ]"]), ("Give ____ ml", ["____"]),
    ("XX ml and ?? g", ["XX", "??"]), ("Hello {{name}}", ["{{name}}"]), ("Dose TBD", ["TBD"]), ("<amount> per litre", ["<amount>"]),
    ("19:19:19, 2.5 ml per litre (75% WP). pH < 7 and > 5? Yes.", []), ("ನೀರು 10 ml. ಏಕೆ?", [])])
def test_what_is_still_to_be_filled_in(text, found):
    from weathercall.call_script import blanks
    assert blanks(text) == found
