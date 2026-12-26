"""The farmer hears the short name on the packet (user, 26 Dec 2026); the full name stays in the message and for his question. Made-up products."""
from datetime import datetime, timedelta

from test_fpo_calls import heard
from test_spray_check import NOW_ADVISORY, _advisory, row
from test_visit_calls import IST
from weathercall import product_script as ps
from weathercall.adapters.trust_ai_http import _normalize_prescription_items, prescription_text
from weathercall.advisory_guardrail import evaluate_advisory_reply
from weathercall.contracts import AttemptStatus
from weathercall.products import full_names, with_full_names

A = {"technical": "Etofen + Diafen", "product": "Barrow", "dose": "1 g per litre", "method": "Foliar spray", "packet": "Zorro",
     "say": {"kn": "ಜೋರೋ", "te": "జోరో"}}
B = {"technical": "Bacillus", "product": "Barrow", "dose": "0.25 ml per litre", "method": "Foliar spray", "same_tank": True}


def test_the_script_has_the_packet_name_in_his_letters():
    kn, hi = ps._build([A, B], "", "kn", None, {}), ps._build([A, B], "", "hi", None, {})
    assert "1. ಜೋರೋ, " in kn and "Etofen" not in kn and "2. Barrow Bacillus" in kn      # no packet name yet: the full name
    assert "1. Zorro, " in hi                                                    # no Hindi letters yet
    assert ps.problem([A, B], "", kn, "kn") == "" and ps.problem([A, B], "", hi, "hi") == ""
    assert "does not have its name" in ps.problem([A, B], "", kn.replace("ಜೋರೋ", "ಜೋರು"), "kn")
    assert "Script in Telugu" in ps.in_other_languages([A, B], "", kn, "kn") and "జోరో" in ps.in_other_languages([A, B], "", kn, "kn")


def test_a_number_in_the_name_is_not_a_dose():
    n = {"product": "Srishti", "technical": "19;19;19", "dose": "5 g per litre", "packet": "19:19:19", "say": {"kn": "ನೈನ್‌ಟೀನ್ ಆಲ್"}}
    for lang in ("kn", "en"):
        assert ps.problem([n], "", ps._build([n], "", lang, None, {}), lang) == ""


def test_the_long_advisory_and_its_mixing_order_use_the_packet_name():
    text = prescription_text([A, B])
    assert text.startswith("1. Zorro; 1 g per litre") and "first Zorro, then Barrow Bacillus" in text and "Etofen" not in text
    assert full_names([A, B]) == "Only when he asks for the technical name: Zorro is Barrow Etofen + Diafen."
    assert full_names([B]) == ""


def test_the_message_has_both_names():
    text = with_full_names(ps._build([A, B], "", "kn", None, {}) + "\nಜೋರೋ ಮೊದಲು.", [A, B])
    assert "1. Zorro (Barrow Etofen + Diafen), " in text and text.endswith("Zorro ಮೊದಲು.") and "ಜೋರೋ" not in text
    assert with_full_names("Barrow Bacillus", [B]) == "Barrow Bacillus" and with_full_names("Zorros", [A]) == "Zorros"
    pct = {**A, "packet": "Zinc 12%", "say": {}}
    assert "Zinc 12% (Barrow" in with_full_names(ps._build([pct], "", "en", None, {}), [pct])


def test_the_dose_check_knows_the_packet_name():
    rx = {"status": "approved", "items": _normalize_prescription_items([A, B])}
    assert rx["items"][0]["product"] == "Barrow Etofen + Diafen" and "Zorro" in rx["items"][0]["aliases"]
    good, bad = (evaluate_advisory_reply(proposed_reply=f"Zorro, {n} grams per litre of water.", prescription=rx) for n in (1, 9))
    assert good != bad


def test_a_check_call_is_not_carried_into_the_next_morning(tmp_path):
    v, dial, clock = _advisory(tmp_path, understood="yes")
    dial.status = AttemptStatus.BUSY
    dial.out = heard(sprayed="")
    clock.at = datetime(2026, 12, 3, 19, 50, tzinfo=IST)     # the calling hours end at 20:00
    ev = {**row(v, "SC-EV-RX"), "event_id": "SC-EV-RX"}
    assert v._plan_retry(ev, 1, AttemptStatus.BUSY, {}) is None
    assert v._plan_retry({**ev, "event_type": "prescription_approved"}, 1, AttemptStatus.BUSY, {}).hour == 8
    clock.at = datetime(2026, 12, 3, 10, 0, tzinfo=IST)
    assert v._plan_retry(ev, 1, AttemptStatus.BUSY, {}) == clock.at + timedelta(minutes=30)
