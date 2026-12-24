"""The spoken script of a product advisory (user, 24 Dec 2026). Made-up products."""
import io
import json
import re
from datetime import date

import pytest

from test_fpo_calls import FPO, RX, ev
from test_visit_calls import T0, Clock, Dial, FakeTrustAI, context, make
from weathercall import product_script as ps
from weathercall.adapters.trust_ai_http import prescription_text
from weathercall.call_script import ScriptError

A = {"technical": "Zinc EDTA 12% + Boron", "product": "Barrow", "dose": "1 g per litre", "dose_tank": "15 g", "method": "Foliar spray"}
B = {"technical": "Bacillus", "product": "Barrow", "dose": "0.25 ml per litre", "method": "Foliar spray", "same_tank": True}
NA, NB = "Barrow Zinc EDTA 12 percent and Boron", "Barrow Bacillus"
EN = (f"Foliar spray, in one 200 litre barrel, add these in this order. 1. {NA}, 1 gram per litre of water, 200 grams per barrel.\n"
      f"2. {NB}, 0.25 millilitres per litre of water, 50 millilitres per barrel.")
KN = (f"Foliar spray, 200 ಲೀಟರ್‌ನ ಒಂದೇ ಬ್ಯಾರೆಲ್‌ನಲ್ಲಿ ಈ ಕ್ರಮದಲ್ಲಿ ಸೇರಿಸಿ. 1. {NA}, 1 ಲೀಟರ್ ನೀರಿಗೆ 1 ಗ್ರಾಂ, ಬ್ಯಾರೆಲ್‌ಗೆ 200 ಗ್ರಾಂ.\n"
      f"2. {NB}, 1 ಲೀಟರ್ ನೀರಿಗೆ 0.25 ಮಿಲಿಲೀಟರ್, ಬ್ಯಾರೆಲ್‌ಗೆ 50 ಮಿಲಿಲೀಟರ್.")
KEY = {"GEMINI_API_KEY": "k"}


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
    (", ಬ್ಯಾರೆಲ್‌ಗೆ 50 ಮಿಲಿಲೀಟರ್", "", "50"),                              # no barrel dose
    ("ನೀರಿಗೆ 1 ಗ್ರಾಂ", "ನೀರಿಗೆ 1 g", "missing"),                           # a short unit
    ("ಈ ಕ್ರಮದಲ್ಲಿ ಸೇರಿಸಿ. ", "ಈ ಕ್ರಮದಲ್ಲಿ ಸೇರಿಸಿ. 3 ಸಲ. ", "number 3"),       # a number nobody wrote
    ("ಈ ಕ್ರಮದಲ್ಲಿ ಸೇರಿಸಿ. ", "ಈ ಕ್ರಮದಲ್ಲಿ ಸೇರಿಸಿ. leaves ಮೇಲೆ. ", "English word"),
    ("2. Barrow", "Barrow", "point number"), ("2. Barrow", "3. Barrow", "point number"),
    (NB, "Barrow Basil", "name"),                                      # another product
    ("ಈ ಕ್ರಮದಲ್ಲಿ ಸೇರಿಸಿ", "ಸೇರಿಸಿ", "mixing order"),
    ("Foliar spray", "ಎಲೆಗಳ ಮೇಲೆ ಸಿಂಪಡಣೆ", "Foliar spray"),               # the application stays as in the Excel file
    ("ಈ ಕ್ರಮದಲ್ಲಿ ಸೇರಿಸಿ. ", "ಈ ಕ್ರಮದಲ್ಲಿ ಸೇರಿಸಿ. ಒೇ. ", "broken"),
])
def test_a_changed_script_is_refused(old, new, why):
    assert old in KN and why in ps.problem([A, B], "", KN.replace(old, new), "kn")


def test_two_doses_that_changed_places_are_refused():
    swapped = EN.replace(" 1 gram ", " 0.25 grams ").replace("0.25 millilitres", "1 millilitre")
    assert "is missing" in ps.problem([A, B], "", swapped, "en")


def test_the_note_and_the_days_must_be_in_it():
    item = [{"product": "Neem", "dose": "2 g per litre", "timing": "on 28 December 2026"}]
    text = "Neem. Mix 2 grams in 1 litre of water. For a 200 litre barrel, 400 grams."
    assert "28" in ps.problem(item, "", text, "en", date(2026, 12, 24))
    assert ps.problem(item, "", text, "en", date(2026, 12, 28)) == ""              # that day has come: it helps nobody any more
    assert ps.problem(item, "", text + " Use it on 28 December.", "en", date(2026, 12, 24)) == ""
    assert "note" in ps.problem([A], "Not at noon", f"{NA}, Foliar spray, 1 gram per litre of water, 200 grams per barrel.", "en")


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


def test_names_and_amounts_need_no_gemini_and_stay_as_in_the_excel_file():
    def nobody(*a, **k):
        raise AssertionError("asked")
    for lang, text in (("en", EN), ("kn", KN)):
        assert ps.write([A, B], language=lang, env=KEY, opener=nobody) == text
    drip = {"technical": "Bacillus Amylo", "product": "Farm Root", "dose": "2.5 litre per acre", "method": "Fertigation in drip"}
    for lang in ("hi", "te"):
        got = ps.write([A, B, drip], language=lang, env=KEY, opener=nobody).split("\n")
        assert got[0].startswith("Foliar spray, 200 ") and got[2].startswith("3. Farm Root Bacillus Amylo, Fertigation in drip, ")
    with pytest.raises(ScriptError, match="not set up"):
        ps.write([A, B], language="kn", env={})


def test_five_products_are_short():
    five = [{**B, "technical": f"Demo {n}", "same_tank": n != "A"} for n in "ABCDE"]
    assert all(len(ps.write(five, language=x, env=KEY)) < 480 for x in ("en", "hi", "kn", "te"))


def test_the_same_use_outside_the_tank_is_said_apart_and_every_tank_has_its_order():
    c = {**B, "technical": "Neem", "same_tank": False}
    apart = ps.write([A, B, c], language="en", env=KEY).split("\n")
    assert apart[2] == "3. Barrow Neem, Foliar spray, separately, 0.25 millilitres per litre of water, 50 millilitres per 200 litre barrel."
    assert ps.write([c, A, B], language="en", env=KEY).split("\n")[1].startswith("Foliar spray, in one 200 litre barrel")
    assert ps.write([{**A, "method": ""}, B], language="en", env=KEY).startswith("In one 200 litre barrel, add these in this order. ")
    assert NB + ", Drip, " in ps.write([A, {**B, "method": "Drip"}], language="en", env=KEY)      # another use inside the tank


def test_what_was_typed_freely_is_asked_and_asked_again_with_the_reason():
    item = {**B, "dose": "as per the advised schedule", "timing": "on 28 December 2026"}
    opener, asked = gemini({"texts": ["29 ಡಿಸೆಂಬರ್‌ಗೆ", "ಸೂಚಿಸಿದ ವೇಳಾಪಟ್ಟಿಯಂತೆ", "ಮಧ್ಯಾಹ್ನ ಬೇಡ"]}, {"texts": ["28 ಡಿಸೆಂಬರ್‌ಗೆ", "ಸೂಚಿಸಿದ ವೇಳಾಪಟ್ಟಿಯಂತೆ", "ಮಧ್ಯಾಹ್ನ ಬೇಡ"]})
    text = ps.write([item], "Not at noon", language="kn", today=date(2026, 12, 24), env=KEY, opener=opener)
    assert text == f"{NB}, Foliar spray, 28 ಡಿಸೆಂಬರ್‌ಗೆ, ಸೂಚಿಸಿದ ವೇಳಾಪಟ್ಟಿಯಂತೆ.\nಮಧ್ಯಾಹ್ನ ಬೇಡ."
    assert len(asked) == 2 and "refused" in asked[1] and "28 December" in asked[0] and "2026" not in asked[0] and "Bacillus" not in asked[0]


def test_products_that_do_not_go_together_are_not_said_as_one_tank():
    apart = [A, {**B, "same_tank": False}]
    assert "does not start a tank" in ps.problem(apart, "", KN, "kn")
    alone = ps.write(apart, language="en", env=KEY)
    assert "order" not in alone and "same tank" in ps.problem(apart, "", f"{alone}\nMix {NA} with {NB}.", "en")


def test_a_translation_that_stays_wrong_is_given_up():
    opener, _ = gemini({"texts": ["3 ದಿನ ಬಿಟ್ಟು"]})
    with pytest.raises(ScriptError, match="3"):
        ps.write([A, B], "After 5 days", language="kn", env=KEY, opener=opener)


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
    pieces = re.split(r"। |(?<=\.) (?=1\. )", said)                   # Sarvam cuts at "।" and before "1. "
    assert len(said) > 2 * LONGEST_PIECE / 1.5 and len(pieces) == 16 and max(map(len, pieces)) < LONGEST_PIECE
    corrected = " ".join([KN.split("\n")[0]] * 12)                   # all on one line, after a correction by hand
    assert max(map(len, re.split(r"। |(?<=\.) (?=1\. )", script_for_the_voice(corrected)))) < LONGEST_PIECE
    assert script_for_the_voice(corrected).replace("।", ".") == corrected
    assert script_for_the_voice(EN) == " ".join(EN.split())           # English is left as it is


def test_a_farmer_who_asks_for_another_language_gets_the_same_script_in_it(tmp_path):
    others = ps.in_other_languages([A, B], "", KN, "kn")
    assert "Script in English: Foliar spray, in one 200" in others and "Script in Hindi: Foliar spray, 200 लीटर" in others
    assert "Script in Telugu: " in others and "ಲೀಟರ್" not in others and others.count(f"2. {NB}, ") == 3
    assert ps.in_other_languages([A, B], "Not at noon", KN, "kn") == ""              # a note has no other version
    assert ps.in_other_languages([A, B], "", KN + "\nಧನ್ಯವಾದ.", "kn") == ""           # nor a text corrected by hand
    for on in ("", "on"):                                                            # only to an agent that knows the variable
        dial, folder = Dial(), tmp_path / (on or "off")
        folder.mkdir()
        ctx = context(**{**RX, "recommendation": True, "product_script": KN, "product_script_others": others})
        make(folder, dial, FakeTrustAI(ctx), now=Clock(T0), env={**FPO, "GATE0_ADVISORY_FPO_WAIT": "0", "SARVAM_CALL_SCRIPT": on}).handle_event(*ev())
        sent = dial.placed[0][2]
        assert "लीटर" not in sent["prescription_text"] and sent.get("call_script", "") == (others if on else "")
