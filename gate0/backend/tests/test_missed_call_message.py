"""ACK-112: every try of a visit or advisory call went unanswered: one short message says who called, why and where to ring back.
It never holds the advice, and it takes the place of the written copy."""
import pytest

from test_visit_calls import A, Clock, Dial, FakeTrustAI, SECRET, context
from test_visit_messages_email import RX, T0, rows
from weathercall.adapters.dialers import MockDialler
from weathercall.adapters.mailer import RecordingMailer
from weathercall.adapters.msg91_whatsapp import NullWhatsApp, RecordingWhatsApp
from weathercall.contracts import ProviderCallResult
from weathercall.messages import (FARMER_SAMPLES, FARMER_TEMPLATE_TEXT, KIND_ADVISORY_MISSED, KIND_VISIT_MISSED,
                                  build_trust_ai_email, filled_text, spoken_number, trust_ai_whatsapp_values)
from weathercall.service import DashboardService
from weathercall.visits import NETWORK_DROP, UNRESOLVED, VisitCalls

LINE = "918000000000"          # made up


def setup(tmp_path, dial=None, ctx=None, env=None, visit_env=None, whatsapp=None):
    mail, clock = RecordingMailer(), Clock(T0)
    s = DashboardService(str(tmp_path / "t.db"), dialler=MockDialler(), mailer=mail, whatsapp=whatsapp or NullWhatsApp(),
                         env={"GATE0_WEATHER": "mock", **(env or {})}, now=clock)
    s.add_farmer({"farmer_id": "TA-F001", "farmer_name": "Ravi Kumar Patil", "phone_number": "9876543210",
                  "preferred_language": "Kannada", "village": "Halbarga", "district": "Bidar", "call_consent": "Yes",
                  "active": "Yes", "email": "ravi@example.com"})
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": SECRET, "GATE0_VISIT_CALL_DELAY_HOURS": "0", "SARVAM_AGENT_PHONE": LINE,
                           "GATE0_ADVISORY_FPO_WAIT": "0", **(visit_env or {})}, dialler=dial or Dial(status=A.NO_ANSWER),
                   trust_ai=FakeTrustAI(context(prescription_id="RX-1", prescription_status="approved", prescription_text=RX,
                                                **(ctx or {}))), background=False)
    return s, v, mail, clock


def tries(v, clock):
    """The second and the third try: 30 minutes, then an hour later."""
    for at in (T0.replace(minute=30), T0.replace(hour=11, minute=30)):
        clock.at = at
        v.run_due_retries()


@pytest.mark.parametrize("status", [A.NO_ANSWER, A.BUSY])
def test_an_unanswered_advisory_call_sends_one_email_after_the_last_try(tmp_path, status):
    s, v, mail, clock = setup(tmp_path, Dial(status=status))
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    assert mail.sent == []                                         # a try is still coming
    tries(v, clock)
    clock.at = T0.replace(hour=14)
    v.run_due_retries()
    assert len(v.dialler.placed) == 3 and len(mail.sent) == 1
    to, subject, text = mail.sent[0]
    assert to == "ravi@example.com" and subject == "We tried to call you about your Ginger crop"
    assert "the advisory for your Ginger crop from Chetan Dabke" in text and "+91 80000 00000" in text
    assert "Mancozeb" not in text and "2.5 g" not in text          # never the advice
    assert [(k.split(":")[0], c, st) for k, c, st, _ in rows(s)] == [("advisory_missed", "email", "sent")]
    row = v.calls()[0]
    assert row["outcome"] == UNRESOLVED and row["next_action"].endswith("missed-call message sent by email")


def test_an_unanswered_visit_call_says_which_visit(tmp_path):
    s, v, mail, clock = setup(tmp_path)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    tries(v, clock)
    assert len(mail.sent) == 1 and "Chetan Dabke's visit to your Ginger field on 02 Dec 2026" in mail.sent[0][2]
    assert "Leaf spots" not in mail.sent[0][2]


def test_answered_on_a_later_try_sends_the_written_copy_and_no_missed_message(tmp_path):
    dial = Dial(status=A.NO_ANSWER)
    s, v, mail, clock = setup(tmp_path, dial)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    dial.status = A.ANSWERED
    tries(v, clock)
    assert [r[0].split(":")[0] for r in rows(s)] == ["visit_acknowledgement"]


def test_no_message_after_a_provider_failure_or_for_a_demo_farmer(tmp_path):
    s, v, mail, clock = setup(tmp_path, Dial(status=A.FAILED))
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1")
    tries(v, clock)
    assert mail.sent == [] and "missed-call" not in v.calls()[0]["next_action"]
    (tmp_path / "b").mkdir()
    s, v, mail, clock = setup(tmp_path / "b", ctx=dict(phone="", is_demo=True, call_scenario="no_answer"))
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1")
    tries(v, clock)
    assert mail.sent == []


def test_no_message_without_consent(tmp_path):
    s, v, mail, clock = setup(tmp_path, ctx=dict(consent=False))
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1")
    tries(v, clock)
    assert v.dialler.placed == [] and mail.sent == []


def test_a_dropped_call_is_not_called_missed(tmp_path):
    class Drop(Dial):
        def place(self, *a):
            super().place(*a)
            return ProviderCallResult(A.NO_ANSWER, provider_call_id="ATT-1", error=NETWORK_DROP)
    s, v, mail, clock = setup(tmp_path, Drop())
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1")
    for m in range(5, 400, 5):
        clock.at = T0.replace(hour=10 + m // 60, minute=m % 60)
        v.run_due_retries()
    assert not any("missed" in r[0] for r in rows(s))


def test_messages_off_and_test_mode(tmp_path):
    s, v, mail, clock = setup(tmp_path)
    v.messages_off = {"advisory"}
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1")
    tries(v, clock)
    assert mail.sent == [] and "messages are off in Settings" in v.calls()[0]["next_action"]
    (tmp_path / "b").mkdir()
    s, v, mail, clock = setup(tmp_path / "b", visit_env={"GATE0_VISIT_TEST_PHONE": "9000000009"})
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1")
    tries(v, clock)
    assert mail.sent == [] and "missed-call message not sent: test mode" in v.calls()[0]["next_action"]


def test_whatsapp_when_it_is_on(tmp_path):
    wa = RecordingWhatsApp()
    s, v, mail, clock = setup(tmp_path, whatsapp=wa)
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    tries(v, clock)
    assert [(k, vals) for _, k, vals in wa.sent] == [
        ("advisory_missed", ["Ravi Kumar Patil", "advisory", "Ginger", "Chetan Dabke", "+91 80000 00000"])] and mail.sent == []


def test_the_text_for_a_recommendation_and_without_a_number():
    _, text, _ = build_trust_ai_email(KIND_ADVISORY_MISSED, "Ravi", "Ginger", "Chetan", recommendation=True, advisory_text=RX)
    assert "the product recommendation for your Ginger crop" in text and "on the number we called from" in text
    assert "Mancozeb" not in text
    assert trust_ai_whatsapp_values(KIND_VISIT_MISSED, "Ravi", "", "")[1:] == ["crop", "your agronomist", "", "the number we called from"]


@pytest.mark.parametrize("kind", [KIND_VISIT_MISSED, KIND_ADVISORY_MISSED])
def test_the_template_and_its_sample_fit(kind):
    assert "{{" not in filled_text(kind, FARMER_SAMPLES[kind]) and "{{6}}" not in FARMER_TEMPLATE_TEXT[kind]


def test_the_number_is_easy_to_read():
    assert {spoken_number(x) for x in ("918000000000", "+91 8000000000", "08000000000", "8000000000")} == {"+91 80000 00000"}
    assert spoken_number("") == ""
