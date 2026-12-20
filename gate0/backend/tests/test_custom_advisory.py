"""Two kinds of advisory (CEO, MoM 13 Dec 2026). A product advisory has products and doses, bought at the FPO. A custom
advisory is advice only, with no products (harvest in time, irrigation, fertigation): no FPO wait, no products check, no
after-spray call; the agent hears call type custom_advisory and explains the advice."""
from test_advisory_call import NEXT_MORNING
from test_fpo_calls import ev, heard, row, setup
from weathercall.adapters.trust_ai_http import prescription_text

ADVICE = "Advice: Harvest the crop within the next 5 days. Stop irrigation 2 days before harvest."
CUSTOM = {"prescription_status": "approved", "prescription_text": ADVICE, "advisory_kind": "custom"}


def _custom(tmp_path, out=None):
    from test_fpo_calls import Clock, Dial, FakeTrustAI, FPO, T0, context, make
    clock, dial = Clock(T0), Dial(out=out)
    v = make(tmp_path, dial, FakeTrustAI(context(prescription_id="RX-1", **CUSTOM)), now=clock,
             env={**FPO, "GATE0_ADVISORY_FPO_WAIT": ""})
    return v, dial, clock


def test_the_text_of_a_custom_advisory_is_the_advice_itself():
    assert prescription_text([], "Harvest within 5 days.", "custom") == "Advice: Harvest within 5 days."
    assert prescription_text([{"product": "Mancozeb", "dose": "2 g"}], "", "product") == "1. Mancozeb; 2 g."


def test_a_custom_advisory_calls_at_once_with_its_own_call_type_and_no_spray_check(tmp_path):
    v, dial, clock = _custom(tmp_path, out=heard(understood="yes", procured="no"))
    v.handle_event(*ev())
    assert len(dial.placed) == 1                                     # no FPO wait: called straight away
    sent = dial.placed[0][2]
    assert sent["call_type"] == "custom_advisory" and sent["prescription_text"] == ADVICE
    r = row(v, "EV-RX")
    assert r["status"] == "completed" and "after-spray" not in (r["next_action"] or "")   # procured is ignored too
    clock.at = NEXT_MORNING
    v.run_due_retries()
    assert len(dial.placed) == 1                                     # and no spray check the next morning


def test_a_product_advisory_still_waits_for_the_fpo(tmp_path):
    v, dial, _ = setup(tmp_path, env={"GATE0_ADVISORY_FPO_WAIT": ""})
    v.handle_event(*ev())
    assert dial.placed == [] and row(v, "EV-RX")["status"] == "waiting"


def test_trust_ais_kind_reaches_the_call():
    from weathercall.adapters.trust_ai_http import to_context
    raw = {"farmer": {"farmer_id": "TA-F001", "name": "Ravi", "language": "kn"}, "location": {}, "farm": {},
           "crop_cycle": {"cycle_id": "C1", "crop": "Watermelon"}, "team": {},
           "prescription": {"prescription_id": "RX-1", "status": "approved", "items": [], "kind": "custom",
                            "notes": "Harvest within 5 days."}}
    ctx = to_context(raw)
    assert ctx["advisory_kind"] == "custom" and ctx["prescription_text"] == "Advice: Harvest within 5 days."
    raw["prescription"].pop("kind")                                  # an older Trust AI without the field: a product one
    assert to_context(raw)["advisory_kind"] == "product"


def test_the_approved_translation_is_what_is_said_and_nothing_is_cut():
    long = "Keep the words. " * 200
    assert prescription_text([], long, "custom") == "Advice: " + long.strip()
    assert prescription_text([], "Water less.", "custom", "ನೀರು ಕಡಿಮೆ ಕೊಡಿ.") == "Advice: ನೀರು ಕಡಿಮೆ ಕೊಡಿ."
