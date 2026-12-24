"""The spoken script of a product advisory (user, 24 Dec 2026). Made-up products."""
import io
import json
from datetime import date

import pytest

from test_fpo_calls import FPO, RX, ev
from test_visit_calls import T0, Clock, Dial, FakeTrustAI, context, make
from weathercall import product_script as ps
from weathercall.adapters.trust_ai_http import prescription_text
from weathercall.call_script import ScriptError

A = {"technical": "Zinc EDTA 12% + Boron", "product": "Barrow", "dose": "1 g per litre", "dose_tank": "15 g", "method": "Foliar spray"}
B = {"technical": "Bacillus", "product": "Barrow", "dose": "0.25 ml per litre", "method": "Foliar spray", "same_tank": True}
NA, NB = "Zinc EDTA 12 percent and Boron of Barrow", "Bacillus of Barrow"
EN = (f"First, {NA}. Mix 1 gram in 1 litre of water. For a 200 litre barrel, 200 grams.\n"
      f"Second, {NB}. Mix 0.25 millilitres in 1 litre of water. For a 200 litre barrel, 50 millilitres.\n"
      f"Spray both on the leaves.\nIn the same tank, first put {NA}, then {NB}.")
KN = (f"ಮೊದಲನೆಯದು, {NA}. 1 ಲೀಟರ್ ನೀರಿಗೆ 1 ಗ್ರಾಂ ಹಾಕಿ. 200 ಲೀಟರ್ ಡ್ರಮ್‌ಗೆ 200 ಗ್ರಾಂ.\n"
      f"ಎರಡನೆಯದು, {NB}. 1 ಲೀಟರ್ ನೀರಿಗೆ 0.25 ಮಿಲಿಲೀಟರ್ ಹಾಕಿ. 200 ಲೀಟರ್ ಡ್ರಮ್‌ಗೆ 50 ಮಿಲಿಲೀಟರ್.\n"
      f"ಎರಡನ್ನೂ ಎಲೆಗಳ ಮೇಲೆ ಸಿಂಪಡಿಸಿ.\nಒಂದೇ ಟ್ಯಾಂಕ್‌ನಲ್ಲಿ ಮೊದಲು {NA} ಹಾಕಿ, ನಂತರ {NB}.")


def test_the_name_is_said_without_signs():
    assert ps.say_name(A) == NA and ps.say_name({"product": "NPK 19:19:19"}) == "NPK 19:19:19"


@pytest.mark.parametrize("lang,text", [("en", EN), ("kn", KN)])
def test_a_right_script_is_accepted(lang, text):
    assert ps.problem([A, B], "", text, lang) == ""


def test_the_other_languages_are_checked_too():
    one = [{"product": "Neem", "dose": "5 ml per litre"}]
    assert ps.problem(one, "", "Neem. 1 लीटर पानी में 5 मिलीलीटर मिलाइए। 200 लीटर के ड्रम में 1 लीटर।", "hi") == ""
    assert ps.problem(one, "", "Neem. 1 లీటరు నీటికి 5 మిల్లీలీటర్లు కలపండి. 200 లీటర్ల డ్రమ్ముకు 1 లీటరు.", "te") == ""
    assert "1000" not in ps.problem(one, "", "Neem. 1 లీటరు నీటికి 5 మిల్లీలీటర్లు కలపండి.", "te")
    assert "1 లీటరు is missing" in ps.problem([{"product": "Neem", "dose": "10 ml per 2 litre"}], "", "Neem. 2 లీటర్ల నీటికి 10 మిల్లీలీటర్లు కలపండి.", "te")


@pytest.mark.parametrize("old,new,why", [
    ("0.25 ಮಿಲಿಲೀಟರ್", "25 ಮಿಲಿಲೀಟರ್", "0.25"),                        # another number
    ("0.25 ಮಿಲಿಲೀಟರ್", "0.25 ಗ್ರಾಂ", "0.25"),                            # another unit
    (" 200 ಲೀಟರ್ ಡ್ರಮ್‌ಗೆ 50 ಮಿಲಿಲೀಟರ್.", "", "50"),                     # no barrel dose
    ("1 ಗ್ರಾಂ ಹಾಕಿ", "1 g ಹಾಕಿ", "missing"),                              # a short unit
    ("ಎಲೆಗಳ ಮೇಲೆ", "ಎಲೆಗಳ ಮೇಲೆ 3 ಸಲ", "number 3"),                       # a number nobody wrote
    ("ಎಲೆಗಳ ಮೇಲೆ", "leaves ಮೇಲೆ", "English word"),
    (f"ಎರಡನೆಯದು, {NB}", "ಎರಡನೆಯದು, Basil of Barrow", "name"),             # another product
    (f"ಮೊದಲು {NA} ಹಾಕಿ, ನಂತರ {NB}", f"ಮೊದಲು {NB} ಹಾಕಿ, ನಂತರ {NA}", "mixing order"),
    ("ಎಲೆಗಳ ಮೇಲೆ", "ಒೇ ಎಲೆಗಳ ಮೇಲೆ", "broken"),
])
def test_a_changed_script_is_refused(old, new, why):
    assert old in KN and why in ps.problem([A, B], "", KN.replace(old, new), "kn")


def test_two_doses_that_changed_places_are_refused():
    swapped = EN.replace("1 gram ", "0.25 grams ").replace("0.25 millilitres", "1 millilitre")
    assert "is missing" in ps.problem([A, B], "", swapped, "en")


def test_the_note_and_the_days_must_be_in_it():
    item = [{"product": "Neem", "dose": "2 g per litre", "timing": "on 28 December 2026"}]
    text = "Neem. Mix 2 grams in 1 litre of water. For a 200 litre barrel, 400 grams."
    assert "28" in ps.problem(item, "", text, "en", date(2026, 12, 24))
    assert ps.problem(item, "", text, "en", date(2026, 12, 28)) == ""              # that day has come: it helps nobody any more
    assert ps.problem(item, "", text + " Use it on 28 December.", "en", date(2026, 12, 24)) == ""
    assert "note" in ps.problem([A], "Not at noon", EN.splitlines()[0], "en")


def test_a_step_without_a_dose_and_words_as_a_dose():
    assert ps.problem([{"product": "Remove the weak plants", "dose": "-"}], "", "Remove the weak plants.", "en") == ""
    assert ps.problem([{"product": "Neem", "dose": "1-2 ml per litre"}], "", "Neem. Mix 1 to 2 millilitres in 1 litre of water.", "en") == ""


def gemini(*answers):
    asked = []

    def opener(req, timeout=0):
        asked.append(json.loads(req.data)["contents"][0]["parts"][0]["text"])
        text = json.dumps(answers[min(len(asked), len(answers)) - 1], ensure_ascii=False)
        return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode())
    return opener, asked


def answer(text):
    lines = text.splitlines()
    return {"products": [x.split(", ", 1)[1] for x in lines[:2]], "for_all": lines[2]}


def test_gemini_is_asked_again_with_the_reason_until_it_is_right():
    opener, asked = gemini(answer(KN.replace("0.25", "2.5")), answer(KN))
    assert ps.write([A, B], language="kn", env={"GEMINI_API_KEY": "k"}, opener=opener) == KN
    assert len(asked) == 2 and "0.25" in asked[1].split("refused:")[1] and "0.25 ಮಿಲಿಲೀಟರ್" in asked[0]


def test_what_gemini_adds_by_itself_is_not_used_and_products_are_not_mixed_without_the_table():
    apart = [A, {**B, "same_tank": False, "method": "Drip"}]
    got = {**answer(KN), "note": "ಎಚ್ಚರಿಕೆಯಿಂದ ಬಳಸಿ.", "mixing": "x"}         # "use with care": nobody wrote that
    opener, _ = gemini(got)
    text = ps.write(apart, language="kn", env={"GEMINI_API_KEY": "k"}, opener=opener)
    assert len(text.splitlines()) == 2
    assert "same tank" in ps.problem(apart, "", KN, "kn")


def test_a_script_that_stays_wrong_is_given_up():
    opener, _ = gemini(answer(KN.replace("0.25", "2.5")))
    with pytest.raises(ScriptError, match="0.25"):
        ps.write([A, B], language="kn", env={"GEMINI_API_KEY": "k"}, opener=opener)


@pytest.mark.parametrize("lang,sent", [("kn", True), ("te", False)])
def test_the_call_gets_the_approved_script(tmp_path, lang, sent):
    from weathercall.adapters.trust_ai_http import to_context
    raw = {"farmer": {"farmer_id": "X", "language": lang}, "prescription": {"items": [A, B], "kind": "product", "recommendation": True, "spoken": KN, "status": "approved"}}
    script = to_context(raw)["product_script"]
    assert bool(script) is sent                              # a farmer whose language was changed after the approval
    dial = Dial()
    ctx = context(**{**RX, "language": lang, "prescription_text": prescription_text([A, B]), "recommendation": True, "product_script": script})
    make(tmp_path, dial, FakeTrustAI(ctx), now=Clock(T0), env={**FPO, "GATE0_ADVISORY_FPO_WAIT": "0"}).handle_event(*ev())
    text = dial.placed[0][2]["prescription_text"]
    assert text.startswith("Recommended products: Script: ") is sent
    if sent:
        said = text.removeprefix("Recommended products: Script: ").split(" Only when he asks")[0]
        assert said.replace("।", ".") == " ".join(KN.split()) and said.count("।") == len(KN.split("\n"))
    assert "15 g per 15 litre tank" in text.split("Only when he asks")[1]


def test_the_voice_gets_each_product_as_a_piece_of_its_own():
    """5 products in one piece of about 1000 letters came out as wrong words on the phone, though the text was right (24 Dec 2026)."""
    from weathercall.one_way import LONGEST_PIECE, script_for_the_voice
    said = script_for_the_voice("\n".join([KN.split("\n")[0]] * 8))
    pieces = said.split("। ")
    assert len(said) > 2 * LONGEST_PIECE / 1.5 and len(pieces) == 8 and max(map(len, pieces)) < LONGEST_PIECE
    corrected = " ".join([KN.split("\n")[0]] * 12)                   # all on one line, after a correction by hand
    assert max(map(len, script_for_the_voice(corrected).split("। "))) < LONGEST_PIECE
    assert script_for_the_voice(corrected).replace("।", ".") == corrected
    assert script_for_the_voice(EN) == " ".join(EN.split())           # English is left as it is
