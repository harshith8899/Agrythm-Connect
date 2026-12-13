"""A simulated visit, advisory or products-ready call writes a short scripted transcript from the call's own details, so
the whole flow can be followed on the Agrythm Connect dashboard without a phone ringing (asked 8 Dec 2026)."""

from weathercall.adapters.dialers import MockVisitDialler, ScenarioVisitDialler, simulated_transcript
from weathercall.contracts import AttemptStatus

RX = "1. Mancozeb 75% WP; 2.5 g per litre of water; spray on the leaves.\n2. Neem oil 1500 ppm; 3 ml per litre; spray."
BASE = {"farmer_name": "Ravi", "agronomist_name": "Chetan Dabke", "crop_name": "Ginger", "village_name": "Halbarga",
        "now_text": "Tuesday, 8 December 2026, 10:00 AM"}


def said(turns, who):
    return " ".join(t["text"] for t in turns if t["speaker"] == who)


def test_the_visit_transcript_gives_the_visit_and_the_observations():
    t = simulated_transcript({**BASE, "call_type": "visit_acknowledgement", "observations_text": "Leaf spot on lower leaves"})
    assert t[0] == {"speaker": "Agent", "text": "(simulated call) Namaste, I am Chetan Dabke's assistant from Agrythm, "
                                                "calling about the visit to your ginger field. Am I speaking with Ravi?"}
    assert t[1]["speaker"] == "Farmer"                         # the farmer answers before anything else is said
    assert said(t, "Agent").count("Am I speaking with Ravi?") == 1   # asked once, then the call goes on
    assert "Chetan Dabke from Agrythm visited your ginger field" in said(t, "Agent")
    assert "In short, Chetan Dabke saw leaf spot on lower leaves" in said(t, "Agent")   # a summary, not read out
    assert {x["speaker"] for x in t} == {"Agent", "Farmer"}
    assert " ji" not in said(t, "Agent")                     # no 'ji' for anyone (user, 9 Dec 2026)


def test_the_observations_are_summarised_not_read_out():
    long = ("Small brown spots with yellow edges on lower leaves of about 10% of plants, mostly near the drain. "
            "Rhizomes healthy. Soil moist.")
    t = simulated_transcript({**BASE, "call_type": "visit_acknowledgement", "observations_text": long})
    agent = said(t, "Agent")
    assert long not in agent and "mostly near the drain" not in agent and "Soil moist" not in agent
    assert "small brown spots with yellow edges on lower leaves of about 10% of plants, and rhizomes healthy" in agent


def test_the_farmer_asks_what_a_product_is_for_and_hears_only_what_was_seen_at_the_visit():
    rx = "1. Mancozeb 75% WP; 2.5 g per litre; spray; within 2 days"
    with_obs = said(simulated_transcript({**BASE, "call_type": "prescription", "prescription_text": rx,
                                          "observations_text": "Leaf spot on lower leaves"}), "Agent")
    assert "chose it for what was seen at your visit: leaf spot on lower leaves" in with_obs
    without = said(simulated_transcript({**BASE, "call_type": "prescription", "prescription_text": rx}), "Agent")
    assert "I have noted your question, and Chetan Dabke will explain it" in without


def test_the_advisory_transcript_checks_the_products_then_reads_each_step():
    t = simulated_transcript({**BASE, "call_type": "prescription", "prescription_text": RX})
    agent = said(t, "Agent")
    assert "It needs Mancozeb 75% WP and Neem oil 1500 ppm, which you can get at your FPO. Do you already have it?" in agent
    i = next(n for n, x in enumerate(t) if x["text"].startswith("Step 1: Mancozeb"))
    assert t[i + 1]["speaker"] == "Farmer"                     # one step at a time, the farmer answers in between
    assert "Step 1: Mancozeb 75% WP. 2.5 g per litre of water, spray on the leaves." in agent   # same numbers, spoken
    assert "Step 2: Neem oil 1500 ppm. 3 ml per litre, spray." in agent
    assert agent.index("already have") < agent.index("2.5 g per litre")


def test_the_products_ready_transcript_gives_the_bill_and_no_dose():
    t = simulated_transcript({**BASE, "call_type": "fpo_ready", "prescription_text": RX, "bill_amount": "1250",
                              "fulfilment_text": "Ready to pick up at the FPO on 2026-12-08"})
    agent = said(t, "Agent")
    assert "1250 rupees" in agent and "Ready to pick up at the FPO on 2026-12-08" in agent and "2.5 g" not in agent


def test_the_scenario_shows_in_the_farmers_words():
    t = simulated_transcript({**BASE, "call_type": "visit_acknowledgement"}, scenario="farmer_issue")
    assert "yellow" in said(t, "Farmer")
    t = simulated_transcript({**BASE, "call_type": "visit_acknowledgement"}, scenario="callback")
    assert "5 PM" in said(t, "Farmer") and "17:00" in said(t, "Agent")


def test_the_simulated_dialler_returns_the_transcript_of_the_call_it_placed():
    d = MockVisitDialler()
    res = d.place("9000000000", "English", {**BASE, "call_type": "fpo_ready", "prescription_text": RX, "bill_amount": "900",
                                            "fulfilment_text": "Will be delivered to the farm on 2026-12-09"})
    out = d.outputs(res.provider_call_id)
    assert "900 rupees" in said(out["transcript"], "Agent")
    s = ScenarioVisitDialler("no_answer")
    res = s.place("", "English", {**BASE, "call_type": "visit_acknowledgement"})
    assert res.status is AttemptStatus.NO_ANSWER and s.outputs(res.provider_call_id)["transcript"] == []


def test_the_dashboard_list_carries_the_transcript(tmp_path):
    from test_visit_calls import FakeTrustAI, context, make
    from weathercall.server import visit_call_rows
    v = make(tmp_path, MockVisitDialler(), FakeTrustAI(context()))
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    row = visit_call_rows(v.calls(), [])[0]
    assert row["transcript"] and "visited your ginger field" in said(row["transcript"], "Agent")
