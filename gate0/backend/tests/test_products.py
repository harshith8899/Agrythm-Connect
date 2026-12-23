"""The product advisory (team meeting, 21 Dec 2026): the dose for one 15-litre tank, the mixing order, and a farmer who has not
bought the products yet still hears how to use them."""
import pytest

from test_fpo_calls import ev, heard, row, setup
from weathercall.adapters.dialers import _products
from weathercall.adapters.trust_ai_http import _normalize_prescription_items, prescription_text
from weathercall.advisory_guardrail import evaluate_advisory_reply
from weathercall.products import barrel_dose, missing_doses, product_name, spoken_steps, tank_dose
from weathercall.visits import _spoken_advice

ITEMS = [{"technical": "Mancozeb 75% WP", "product": "Demo Shield", "dose": "2.5 g per litre", "dose_tank": "37.5 g", "method": "spray"},
         {"product": "Demo Wet", "dose": "0.5 ml per litre", "dose_tank": "7.5 ml", "same_tank": True}]


@pytest.mark.parametrize("dose, tank", [
    ("2.5 g per litre", "37.5 g"), ("2 g/l", "30 g"), ("1ml per liter of water", "15 ml"), ("3 grams in a litre", "45 grams"),
    ("500 g per 200 litre barrel", "37.5 g"), ("500 g per barrel of 200 litres", "37.5 g"),
    ("200 ml per acre in 200 litres of water", "15 ml"), ("0.33 ml per litre", "4.95 ml"),
    # not enough to work it out: never guessed
    ("500 g per barrel", ""), ("2 kg per acre", ""), ("2-3 ml per litre", ""), ("2 to 3 ml per litre", ""), ("-", ""), ("", ""),
    ("5 g", ""), ("2 granules per litre", ""), ("2 g per litre, then 3 g per litre", ""), ("2 g per 0 litre", "")])
def test_the_dose_for_a_15_litre_tank(dose, tank):
    assert tank_dose(dose) == tank


@pytest.mark.parametrize("dose, barrel", [
    ("10 ml per litre", "2 litres"), ("5 ml per litre", "1 litre"), ("0.25 ml per litre", "50 ml"), ("1 g per litre", "200 g"), ("6 g per litre", "1.2 kg"),
    ("500 g per 200 litre barrel", ""), ("2 kg per acre", ""), ("500 g per barrel", ""), ("2 to 3 ml per litre", ""), ("-", "")])
def test_the_dose_for_a_200_litre_barrel(dose, barrel):
    assert barrel_dose(dose) == barrel


def test_the_technical_name_is_said_first_then_the_company():
    assert product_name({"technical": "Triplex", "product": "Farm Root"}) == "Triplex of Farm Root"
    assert product_name({"product": "Demo Wet"}) == "Demo Wet" and product_name({"technical": "Triplex"}) == "Triplex"


FARM_ROOT = _normalize_prescription_items([
    {"technical": "Triplex", "product": "Farm Root", "dose": "10 ml per litre", "timing": "Morning"},
    {"technical": "Bacillus amyloliquefaciens", "product": "Farm Root", "dose": "8.5 ml per litre", "timing": "Morning", "same_tank": True}])


@pytest.mark.parametrize("said, dose_ok", [
    ("Triplex of Farm Root: 10 ml per litre, that is 2 litres per barrel.", True), ("Triplex: 2000 ml per barrel.", True),
    ("Triplex: 3 litres per barrel.", False), ("Triplex: 2 litres per litre.", False),
    ("Bacillus amyloliquefaciens: 1.7 litres per barrel.", True), ("Bacillus amyloliquefaciens: 2 litres per barrel.", False)])
def test_two_products_of_one_company_are_checked_apart(said, dose_ok):
    rx = {"status": "approved", "approved_by": "Demo Agronomist", "prescription_id": "RX-1", "items": FARM_ROOT}
    wrong = [x for x in evaluate_advisory_reply(said, rx).violations if x.dimension in ("dose", "units")]
    assert bool(wrong) is not dose_ok


def test_what_the_agent_is_given_to_read():
    text = prescription_text(ITEMS, "Wear gloves.")
    assert text == ("1. Mancozeb 75% WP of Demo Shield; 2.5 g per litre; 500 g per 200 litre barrel; 37.5 g per 15 litre tank; spray. "
                    "2. Demo Wet; 0.5 ml per litre; 100 ml per 200 litre barrel; 7.5 ml per 15 litre tank. "
                    "Mixing order: in the same tank, first Mancozeb 75% WP of Demo Shield, then Demo Wet. Also: Wear gloves.")
    assert _products(text) == "Mancozeb 75% WP of Demo Shield and Demo Wet"
    assert spoken_steps(text)[2:] == ["Mixing order: in the same tank, first Mancozeb 75% WP of Demo Shield, then Demo Wet.", "Also: Wear gloves."]
    assert _spoken_advice(text).endswith("Use Demo Wet, 0.5 ml per litre, 100 ml per 200 litre barrel, 7.5 ml per 15 litre tank. "
                                         "Mixing order: in the same tank, first Mancozeb 75% WP of Demo Shield, then Demo Wet. Wear gloves.")


def test_products_not_mixed_have_no_mixing_order():
    assert "Mixing" not in prescription_text([{**i, "same_tank": False} for i in ITEMS])


def test_only_a_product_with_nothing_written_is_a_missing_dose():
    assert missing_doses([{"product": "A", "dose": " "}, {"product": "Remove clumps", "dose": "-"}, {"product": "B", "dose": "2 g"}]) == ["A"]


@pytest.mark.parametrize("said, dose_ok", [
    ("Demo Shield: use 37.5 g per 15 litre tank.", True), ("Demo Shield: use 37.5 g in one tank.", True),
    ("Demo Shield: use 2.5 g per litre.", True), ("Demo Shield: use 37.5 g per litre.", False), ("Demo Shield: use 50 g per tank.", False)])
def test_the_check_after_the_call_knows_the_tank_dose(said, dose_ok):
    rx = {"status": "approved", "approved_by": "Demo Agronomist", "prescription_id": "RX-1",
          "items": _normalize_prescription_items([{**i, "timing": "Morning"} for i in ITEMS])}
    wrong = [x for x in evaluate_advisory_reply(said, rx).violations if x.dimension in ("dose", "units")]
    assert bool(wrong) is not dose_ok


def test_the_agronomists_own_words_are_not_taken_for_another_product():
    rx = {"status": "approved", "approved_by": "Demo Agronomist", "prescription_id": "RX-1", "items": _normalize_prescription_items(
        [{"product": "Demo Shield", "dose": "2 g per litre", "method": "Spray thoroughly on foliage and pods", "timing": "Morning"}])}
    says = lambda text: [x.dimension for x in evaluate_advisory_reply(text, rx).violations]
    assert "product" not in says("Step 1: Demo Shield. 2 g per litre, Spray thoroughly on foliage and pods, Morning.")
    assert "product" in says("Demo Shield: 2 g per litre. Also add the sticker, Morning.")


def test_mixing_is_approved_only_for_products_in_one_tank():
    a, b = _normalize_prescription_items(ITEMS)
    assert a["tank_mix"] == "approved with Demo Wet" and b["tank_mix"] == "approved with Mancozeb 75% WP of Demo Shield" and a["technical"] == "Mancozeb 75% WP"
    assert not _normalize_prescription_items([ITEMS[0]])[0]["tank_mix"]


def test_a_farmer_without_the_products_who_heard_the_doses_is_not_called_again_to_hear_them(tmp_path):
    v, dial, clock = setup(tmp_path, out=heard(procured="no", understood="yes", procure_date="2026-12-04"), env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    v.handle_event(*ev())
    r = row(v, "EV-RX")
    assert r["status"] == "completed" and "still has to get the products" in r["next_action"]
    assert row(v, "SC-EV-RX")["next_try_at"].startswith("2026-12-05")        # the morning after he has them


def test_no_after_spray_call_when_he_did_not_say_when_he_will_buy(tmp_path):
    v, dial, clock = setup(tmp_path, out=heard(procured="no", understood="yes", procure_date=""), env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    v.handle_event(*ev())
    assert row(v, "EV-RX")["status"] == "completed" and not v._row("SC-EV-RX")
