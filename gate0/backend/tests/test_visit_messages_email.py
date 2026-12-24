"""ACK-118: until SMS or WhatsApp is set up, the written message after a visit, advisory or products-ready call goes by email.

To the test address (GATE0_MAIL_TEST_TO) while testing, else to the farmer's email in the farmer tables. A demo farmer gets
nothing; a test phone without a test address never emails the real farmer.
"""
from datetime import datetime

from weathercall.adapters.dialers import MockDialler
from weathercall.adapters.mailer import RecordingMailer
from weathercall.adapters.msg91_whatsapp import NullWhatsApp, RecordingWhatsApp, WhatsAppHTTPError
from weathercall.messages import (KIND_ADVISORY, KIND_FPO_READY, KIND_VISIT, TRUST_AI_TEMPLATE_TEXT, build_trust_ai_email,
                                  trust_ai_whatsapp_values)
from weathercall.service import IST, DashboardService

T0 = datetime(2026, 12, 4, 10, 0, tzinfo=IST)
RX = "1. Mancozeb 75% WP; 2.5 g per litre of water; spray on the leaves.\n2. Neem oil 1500 ppm; 3 ml per litre; spray."


# ---- the text ---------------------------------------------------------------------------------------------------------
def test_each_email_says_what_its_call_said_and_nothing_more():
    s, text, html = build_trust_ai_email(KIND_VISIT, "Ravi", "Ginger", "Chetan Dabke", visit_date="02 Dec 2026")
    assert "Ginger" in s and "Chetan Dabke from Agrythm visited your Ginger field on 02 Dec 2026" in text
    assert "advisory is being prepared" in text and "Team Agrythm" in text and "cid:agrythm-logo" in html
    s, text, html = build_trust_ai_email(KIND_ADVISORY, "Ravi", "Ginger", "Chetan Dabke", advisory_text=RX)
    assert "approved by Chetan Dabke" in text and "1. Mancozeb 75% WP; 2.5 g per litre" in text
    assert "2. Neem oil 1500 ppm" in text and "contact your agronomist" in text
    s, text, html = build_trust_ai_email(KIND_FPO_READY, "Ravi", "Ginger", "Chetan Dabke", bill_amount="1250",
                                         fulfilment_text="Ready to pick up at the FPO on 2026-12-08")
    assert "ready" in s.lower() and "Rs 1250" in text and "Ready to pick up at the FPO on 2026-12-08" in text
    assert "we will call you" in text.lower() and "Mancozeb" not in text      # no doses or steps in this one


def test_html_is_escaped():
    _, _, html = build_trust_ai_email(KIND_VISIT, "<b>Ravi</b>", "Ginger", "Chetan", visit_date="02 Dec 2026")
    assert "<b>Ravi</b>" not in html and "&lt;b&gt;Ravi&lt;/b&gt;" in html


def test_the_products_ready_whatsapp_template_has_its_values():
    values = trust_ai_whatsapp_values(KIND_FPO_READY, "Ravi", "Ginger", "Chetan", bill_amount="1250",
                                      fulfilment_text="Will be delivered to the farm on 2026-12-09")
    assert values == ["Ravi", "Ginger", "1250", "Will be delivered to the farm on 2026-12-09"]
    assert all("{{%d}}" % i in TRUST_AI_TEMPLATE_TEXT[KIND_FPO_READY] for i in range(1, 5))


# ---- who gets it ------------------------------------------------------------------------------------------------------
def setup(tmp_path, ctx=None, env=None, visit_env=None, whatsapp=None, farmer_email="ravi@example.com"):
    from test_visit_calls import SECRET, Dial, FakeTrustAI, context
    from weathercall.visits import VisitCalls
    mail = RecordingMailer()
    s = DashboardService(str(tmp_path / "t.db"), dialler=MockDialler(), mailer=mail, whatsapp=whatsapp or NullWhatsApp(),
                         env={"GATE0_WEATHER": "mock", **(env or {})}, now=lambda: T0)
    s.add_farmer({"farmer_id": "TA-F001", "farmer_name": "Ravi Kumar Patil", "phone_number": "9876543210",
                  "preferred_language": "Kannada", "village": "Halbarga", "district": "Bidar", "call_consent": "Yes",
                  "active": "Yes", "email": farmer_email})
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": SECRET,"GATE0_VISIT_CALL_DELAY_HOURS": "0",
                           "GATE0_ADVISORY_FPO_WAIT": "0", **(visit_env or {})}, dialler=Dial(),
                   trust_ai=FakeTrustAI(context(**{"language": "en", **(ctx or {})})), background=False)
    return s, v, mail


def rows(s):
    return [tuple(r) for r in s.db.execute("SELECT kind, channel, status, note FROM dash_messages ORDER BY at, kind")]


def test_without_whatsapp_the_visit_and_advisory_go_by_email_to_the_farmer(tmp_path):
    s, v, mail = setup(tmp_path, ctx=dict(prescription_id="RX-1", prescription_status="approved", prescription_text=RX))
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    assert [to for to, _, _ in mail.sent] == ["ravi@example.com", "ravi@example.com"]
    assert "visited your Ginger field" in mail.sent[0][2] and "Mancozeb" in mail.sent[1][2]
    assert [(k.split(":")[0], ch, st) for k, ch, st, _ in rows(s)] == [("advisory", "email", "sent"),
                                                                     ("visit_acknowledgement", "email", "sent")]


def test_in_test_mode_the_email_goes_to_the_test_address_only(tmp_path):
    s, v, mail = setup(tmp_path, env={"GATE0_MAIL_TEST_TO": "team@example.com"})
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert [to for to, _, _ in mail.sent] == ["team@example.com"]
    assert mail.sent[0][1].startswith("[Test: Ravi Kumar Patil, TA-F001]")


def test_a_test_phone_without_a_test_address_never_emails_the_farmer(tmp_path):
    s, v, mail = setup(tmp_path, visit_env={"GATE0_VISIT_TEST_PHONE": "9000000009"})
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert mail.sent == []
    assert rows(s)[0][1:3] == ("email", "skipped") and "GATE0_MAIL_TEST_TO" in rows(s)[0][3]


def test_no_email_address_is_recorded_not_failed(tmp_path):
    s, v, mail = setup(tmp_path, farmer_email="")
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert mail.sent == [] and rows(s)[0][1:] == ("email", "skipped", "no email address for this farmer")


def test_whatsapp_first_and_email_only_when_it_fails(tmp_path):
    wa = RecordingWhatsApp()
    s, v, mail = setup(tmp_path, whatsapp=wa)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert len(wa.sent) == 1 and mail.sent == [] and rows(s)[0][1:3] == ("whatsapp", "sent")
    (tmp_path / "b").mkdir()
    s, v, mail = setup(tmp_path / "b", whatsapp=RecordingWhatsApp(fail=WhatsAppHTTPError("HTTP 400 template not approved")))
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert len(mail.sent) == 1 and rows(s)[0][1:] == ("whatsapp, then email", "sent", "WhatsApp: HTTP 400 template not approved")


def test_the_products_ready_call_is_followed_by_an_email_with_the_bill(tmp_path):
    import json
    from test_visit_calls import SECRET, sign
    s, v, mail = setup(tmp_path, ctx=dict(prescription_id="RX-1", prescription_status="approved", prescription_text=RX))
    body = json.dumps({"event_id": "EV-BILL", "type": "bill_ready", "occurred_at": T0.isoformat(), "farmer_id": "TA-F001",
                       "cycle_id": "TA-C001", "prescription_id": "RX-1", "visit_id": "", "agronomist_name": "Chetan Dabke",
                       "bill_amount": "1250", "fulfilment": "pickup", "ready_on": "2026-12-08"}).encode()
    assert v.handle_event(body, sign(SECRET, body))[0] == 202
    # the bill, then the dosage in writing with it (MoM 13 Dec 2026: products are named only once the FPO billed them)
    assert len(mail.sent) == 2 and "ready" in mail.sent[0][1].lower() and "Rs 1250" in mail.sent[0][2]
    assert "Mancozeb" in mail.sent[1][2] and "2.5 g per litre" in mail.sent[1][2]
    kinds = [r[0].split(":")[0] for r in rows(s)]
    assert sorted(kinds) == ["advisory", "fpo_ready"] and all(r[1:3] == ("email", "sent") for r in rows(s))


def test_a_demo_farmer_gets_no_email(tmp_path):
    s, v, mail = setup(tmp_path, ctx=dict(phone="", is_demo=True, call_scenario="completed"))
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1")
    assert mail.sent == []


def test_visit_message_says_what_was_seen_and_needs_it():
    import pytest
    from weathercall.messages import KIND_VISIT_SUMMARY, filled_text
    values = trust_ai_whatsapp_values(KIND_VISIT, "Ravi", "Watermelon", "Chetan", visit_date="19 Dec 2026",
                                      observations="Leaf spots\non a few plants")
    assert values[4] == "Leaf spots on a few plants"
    assert "What we saw: Leaf spots on a few plants" in filled_text(KIND_VISIT, values)
    with pytest.raises(ValueError):
        trust_ai_whatsapp_values(KIND_VISIT, "Ravi", "Watermelon", "Chetan", visit_date="19 Dec 2026")
    both = trust_ai_whatsapp_values(KIND_VISIT_SUMMARY, "Ravi", "Watermelon", "Chetan", visit_date="19 Dec 2026",
                                    observations="Leaf spots", advisory_text=RX)
    text = filled_text(KIND_VISIT_SUMMARY, both)
    assert "What we saw: Leaf spots" in text and "What to do: " in text
    s, plain, _ = build_trust_ai_email(KIND_VISIT_SUMMARY, "Ravi", "Watermelon", "Chetan", visit_date="19 Dec 2026",
                                       observations="Leaf spots", advisory_text=RX)
    assert "What we saw: Leaf spots" in plain and "What to do:" in plain
