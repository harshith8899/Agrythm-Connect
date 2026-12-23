"""A recommendation is told in fewer words than an advisory (user, 23 Dec 2026). Made-up farmers and products."""
from datetime import date

import pytest

from test_fpo_calls import FPO, RX, ev
from test_visit_calls import T0, Clock, Dial, FakeTrustAI, context, make
from weathercall.adapters.dialers import make_visit_dialler, simulated_transcript
from weathercall.adapters.trust_ai_http import prescription_text
from weathercall.call_openings import call_opening
from weathercall.products import RECOMMENDED, for_call, spoken_steps
from weathercall.visits import _spoken_advice

NOW = {"GATE0_ADVISORY_FPO_WAIT": "0"}
A = {"technical": "Triplex", "product": "Farm Root", "dose": "1 g per litre", "dose_tank": "15 g", "method": "Foliar Spray", "timing": "on 23 December 2026"}
B = {**A, "technical": "Bacillus", "dose": "8.5 ml per litre", "dose_tank": "127.5 ml", "same_tank": True}
DAY = date(2026, 12, 23)


def test_how_and_when_are_said_once_and_the_tank_last():
    assert for_call(prescription_text([A, B], "Not at noon"), date(2026, 12, 22)) == (
        "1. Triplex of Farm Root; 1 g per litre; 200 g per 200 litre barrel. 2. Bacillus of Farm Root; 8.5 ml per litre; 1.7 litres per 200 litre barrel. "
        "For all of them: Foliar Spray; on 23 December 2026. Mixing order: in the same tank, first Triplex of Farm Root, then Bacillus of Farm Root. "
        "Also: Not at noon. Only when he asks about a tank: Triplex of Farm Root: 15 g per 15 litre tank; Bacillus of Farm Root: 127.5 ml per 15 litre tank.")


def test_a_day_that_is_over_is_not_said_and_different_ways_stay_with_their_product():
    text = for_call(prescription_text([A, {**B, "method": "Drip"}]), DAY)
    assert "December" not in text and "For all" not in text and "barrel; Foliar Spray." in text and "barrel; Drip." in text


@pytest.mark.parametrize("dose", ["2 ml/l", "as per the advised schedule"])
def test_a_dose_is_never_moved_away_from_its_product(dose):
    text = for_call(prescription_text([{"product": p, "dose": dose} for p in ("Neem", "Karanj")]), DAY)
    assert text.count(dose) == 2 and "For all" not in text


def test_one_product_or_plain_words_stay_as_they_are():
    assert for_call("1. Neem; 2 ml per litre; spray.", DAY) == "1. Neem; 2 ml per litre; spray."
    assert for_call("Drain the water.", DAY) == "Drain the water."


def test_the_year_is_not_the_number_of_a_step():
    text = prescription_text([A, B])
    assert len([x for x in spoken_steps(text) if x[:2] in ("1.", "2.")]) == 2 and len(spoken_steps(text)) == 3
    assert _spoken_advice(text).count("on 23 December 2026.") == 2


@pytest.mark.parametrize("ticked", [True, False])
def test_the_call_says_recommended_only_when_it_is_ticked(tmp_path, ticked):
    dial, ctx = Dial(), context(**{**RX, "prescription_text": prescription_text([A, B]), "recommendation": ticked})
    v = make(tmp_path, dial, FakeTrustAI(ctx), now=Clock(T0), env={**FPO, **NOW})
    v.handle_event(*ev())
    sent = dial.placed[0][2]
    assert sent["call_type"] == "prescription" and sent["prescription_text"].startswith(RECOMMENDED) is ticked
    assert "15 g per 15 litre tank" in sent["prescription_text"].split("Only when he asks")[1]
    talk = sent["_opening"]
    assert ("ಶಿಫಾರಸು" in talk or "recommended" in talk) is ticked


def test_every_language_has_its_own_opening():
    said = {lang: call_opening("recommendation", lang, "Asha", "Kavya Hegde", "Watermelon", False) for lang in ("English", "Hindi", "Kannada", "Telugu")}
    assert "recommended for your watermelon crop" in said["English"] and "सुझाई" in said["Hindi"]
    assert "ಶಿಫಾರಸು" in said["Kannada"] and "సిఫార్సు" in said["Telugu"]


def test_the_simulated_call_is_short_and_leaves_the_tank_out():
    v = {"call_type": "prescription", "farmer_name": "Asha", "crop_name": "Watermelon", "agronomist_name": "Kavya Hegde",
         "prescription_text": RECOMMENDED + for_call(prescription_text([A, B]), DAY)}
    said = " ".join(t["text"] for t in simulated_transcript(v))
    assert "recommended products for your watermelon, approved by Kavya Hegde" in said and "200 g per 200 litre barrel" in said
    assert "15 litre" not in said and "Do you already have" not in said


def test_no_line_breaks_go_to_the_voice(monkeypatch):
    env = {"GATE0_TELEPHONY": "sarvam_agent", "SARVAM_VISIT_APP_ID": "a", "SARVAM_AGENT_API_KEY": "k", "SARVAM_ORG_ID": "o", "SARVAM_WORKSPACE_ID": "w",
           "SARVAM_APP_ID": "a", "SARVAM_CONNECTION_ID": "c", "SARVAM_AGENT_PHONE": "+910000000000"}
    dialler, why = make_visit_dialler(env)
    assert why == ""
    sent = []
    monkeypatch.setattr(dialler, "_request", lambda url, body=None, **kw: sent.append(body) or {"attempt_id": "x"})
    monkeypatch.setattr(dialler, "_wait_for_outcome", lambda *a: None)
    dialler.place("0000000000", "Kannada", {"prescription_text": "Advice: What to do:\n1. Drain the water\n\n2. Harvest now.", "call_script": ""})
    assert sent[0]["app_config"]["agent_variables"]["prescription_text"] == "Advice: What to do: 1. Drain the water. 2. Harvest now."
