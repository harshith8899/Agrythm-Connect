"""ACK-71: the written message after a call goes by WhatsApp (MSG91) first, email if WhatsApp is off or fails."""
import io
import json
import urllib.error
from datetime import date, datetime

import pytest

from weathercall.adapters.mailer import RecordingMailer
from weathercall.adapters.dialers import MockDialler
from weathercall.adapters.msg91_whatsapp import (Msg91WhatsApp, NullWhatsApp, RecordingWhatsApp, WhatsAppHTTPError,
                                                 make_whatsapp, to_msisdn)
from weathercall.messages import KINDS, WHATSAPP_TEMPLATE_TEXT, whatsapp_values
from weathercall.service import IST, DashboardService

T0 = datetime(2026, 12, 4, 10, 0, tzinfo=IST)
DAY = date(2026, 12, 4)
WEATHER = {"temp_min": 21, "temp_max": 32, "wind": 14, "rain": 30, "humidity": 65}


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener(sent, body=None, code=200):
    def go(req, timeout=0):
        sent.append(req)
        if code != 200:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(json.dumps(body or {}).encode()))
        return Answer(json.dumps(body or {"status": "success", "hasError": False, "request_id": "R-1"}).encode())
    return go


def test_the_msg91_request_matches_their_template_api():
    sent = []
    wa = Msg91WhatsApp("KEY", "91 80000 00000", language="en", opener=opener(sent))
    assert wa.send("9876543210", "weather", ["Ravi", "Bidar"]) == "R-1"
    req = sent[0]
    assert req.full_url == "https://control.msg91.com/api/v5/whatsapp/whatsapp-outbound-message/bulk/"
    assert req.get_method() == "POST" and req.get_header("Authkey") == "KEY"
    body = json.loads(req.data)
    assert body == {"integrated_number": "918000000000", "content_type": "template", "payload": {
        "type": "template", "template": {
            "name": "agrythm_weather_update", "language": {"code": "en", "policy": "deterministic"},
            "to_and_components": [{"to": ["919876543210"], "components": {
                "body_1": {"type": "text", "value": "Ravi"}, "body_2": {"type": "text", "value": "Bidar"}}}]}}}
    assert "KEY" not in repr(wa)


def test_a_refusal_names_the_code_but_never_a_number():
    wa = Msg91WhatsApp("KEY", "918000000000", opener=opener([], {"errors": "bad number 919876543210"}, code=400))
    with pytest.raises(WhatsAppHTTPError) as e:
        wa.send("9876543210", "weather", ["x"])
    assert e.value.safe_text.startswith("HTTP 400") and "9876543210" not in e.value.safe_text
    wa = Msg91WhatsApp("KEY", "918000000000", opener=opener([], {"hasError": True, "errors": "template not approved"}))
    with pytest.raises(WhatsAppHTTPError):
        wa.send("9876543210", "weather", ["x"])


def test_whatsapp_is_off_unless_chosen_with_key_and_number():
    assert isinstance(make_whatsapp({}), NullWhatsApp)
    assert isinstance(make_whatsapp({"GATE0_WHATSAPP": "msg91", "MSG91_AUTHKEY": "k"}), NullWhatsApp)
    wa = make_whatsapp({"GATE0_WHATSAPP": "msg91", "MSG91_AUTHKEY": "k", "MSG91_WHATSAPP_NUMBER": "918000000000",
                        "MSG91_WA_TEMPLATES": "weather=my_weather"})
    assert isinstance(wa, Msg91WhatsApp) and wa.templates["weather"] == "my_weather"
    assert wa.templates["missed"] == "agrythm_weather_missed_call"
    assert to_msisdn("+91 98765 43210") == "919876543210" and to_msisdn("09876543210") == "919876543210"


def test_every_template_has_exactly_the_values_we_send():
    for kind in KINDS:
        values = whatsapp_values("Ravi", "Bidar", WEATHER, kind, "14:15")
        for i in range(1, len(values) + 1):
            assert "{{%d}}" % i in WHATSAPP_TEMPLATE_TEXT[kind]
        assert "{{%d}}" % (len(values) + 1) not in WHATSAPP_TEMPLATE_TEXT[kind]


def service(tmp_path, whatsapp, mailer=None, env=None):
    s = DashboardService(str(tmp_path / "w.db"), dialler=MockDialler(), mailer=mailer or RecordingMailer(),
                         whatsapp=whatsapp, env={"GATE0_WEATHER": "mock", **(env or {})}, now=lambda: T0)
    s.add_farmer({"farmer_id": "F1", "farmer_name": "Ravi", "phone_number": "9876543210", "preferred_language": "Kannada",
                  "village": "Halbarga", "district": "Bidar", "call_consent": "Yes", "active": "Yes",
                  "email": "ravi@example.com"})
    return s


def channel(s):
    return s.db.execute("SELECT channel, status, note FROM dash_messages WHERE farmer_id='F1'").fetchone()


def test_the_message_goes_by_whatsapp_first_and_not_by_email(tmp_path):
    wa, mail = RecordingWhatsApp(), RecordingMailer()
    s = service(tmp_path, wa, mail)
    assert s._send_message("F1", DAY, "weather", WEATHER) == "sent"
    assert wa.sent == [("9876543210", "weather", ["Ravi", "Halbarga", "21", "32", "14", "30", "65"])]
    assert mail.sent == [] and channel(s) == ("whatsapp", "sent", "")


def test_when_whatsapp_fails_the_email_still_goes(tmp_path):
    mail = RecordingMailer()
    s = service(tmp_path, RecordingWhatsApp(fail=WhatsAppHTTPError("HTTP 400 template not approved")), mail)
    assert s._send_message("F1", DAY, "weather", WEATHER) == "sent"
    assert len(mail.sent) == 1 and channel(s) == ("whatsapp, then email", "sent", "WhatsApp: HTTP 400 template not approved")


def test_without_whatsapp_set_up_nothing_changes(tmp_path):
    mail = RecordingMailer()
    s = service(tmp_path, NullWhatsApp(), mail)
    assert s._send_message("F1", DAY, "weather", WEATHER) == "sent" and len(mail.sent) == 1 and channel(s)[0] == "email"


def test_in_test_mode_whatsapp_goes_only_to_the_test_number(tmp_path):
    wa = RecordingWhatsApp()
    s = service(tmp_path, wa, env={"GATE0_WHATSAPP_TEST_TO": "9000000001"})
    s._send_message("F1", DAY, "weather", WEATHER)
    assert [to for to, *_ in wa.sent] == ["9000000001"]
    assert s.mail_status()["whatsapp"] == {"provider": "recording", "live": True, "test_to": s.mail_status()["whatsapp"]["test_to"],
                                           "test_mode": True}
    assert "9000000001" not in json.dumps(s.mail_status())


# ---- after the Trust AI calls (visit acknowledgement and advisory) -----------------------------------------------------
def test_after_a_visit_and_an_advisory_call_the_real_farmer_gets_it_in_writing(tmp_path):
    from test_visit_calls import Dial, FakeTrustAI, context
    from weathercall.messages import TRUST_AI_TEMPLATE_TEXT
    from weathercall.visits import VisitCalls
    wa = RecordingWhatsApp()
    s = DashboardService(str(tmp_path / "t.db"), dialler=MockDialler(), mailer=RecordingMailer(), whatsapp=wa,
                         env={"GATE0_WEATHER": "mock"}, now=lambda: T0)
    ta = FakeTrustAI(context(language="en", prescription_id="RX-1", prescription_status="approved",
                             prescription_text="1. Mancozeb 75% WP; 2.5 g per litre of water; spray on the leaves."))
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": "x"}, dialler=Dial(), trust_ai=ta, background=False)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    assert [(to, kind) for to, kind, _ in wa.sent] == [("9876543210", "visit_acknowledgement"), ("9876543210", "advisory")]
    assert wa.sent[0][2] == ["Ravi Kumar Patil", "Chetan Dabke", "Ginger", "02 Dec 2026", "Leaf spots on the lower leaves"]
    assert wa.sent[1][2][3] == "1. Mancozeb 75% WP; 2.5 g per litre of water; spray on the leaves."
    for kind, (_, _, values) in zip(("visit_acknowledgement", "advisory"), wa.sent):
        assert all("{{%d}}" % i in TRUST_AI_TEMPLATE_TEXT[kind] for i in range(1, len(values) + 1))
    kinds = [r[0] for r in s.db.execute("SELECT kind FROM dash_messages WHERE channel='whatsapp' AND status='sent'")]
    assert sorted(k.split(":")[0] for k in kinds) == ["advisory", "visit_acknowledgement"]


def test_a_demo_farmer_never_gets_a_whatsapp(tmp_path):
    from test_visit_calls import Dial, FakeTrustAI, context
    from weathercall.visits import VisitCalls
    wa = RecordingWhatsApp()
    s = DashboardService(str(tmp_path / "t.db"), dialler=MockDialler(), whatsapp=wa, env={"GATE0_WEATHER": "mock"}, now=lambda: T0)
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": "x"}, dialler=Dial(),
                   trust_ai=FakeTrustAI(context(phone="", is_demo=True, call_scenario="completed")), background=False)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1")
    assert wa.sent == []


def _visit_setup(tmp_path, dial, env=None, **ctx):
    from test_visit_calls import FakeTrustAI, context
    from weathercall.visits import VisitCalls
    wa = RecordingWhatsApp()
    s = DashboardService(str(tmp_path / "t.db"), dialler=MockDialler(), whatsapp=wa, env={"GATE0_WEATHER": "mock"}, now=lambda: T0)
    v = VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": "x", **(env or {})}, dialler=dial,
                   trust_ai=FakeTrustAI(context(**{"language": "en", **ctx})), background=False)
    return v, wa


def test_the_visit_message_gives_the_day_of_the_visit_not_of_the_call(tmp_path):
    from test_visit_calls import Dial
    v, wa = _visit_setup(tmp_path, Dial(), visit_date="2026-12-01")
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert wa.sent[0][2][3] == "01 Dec 2026"


def test_in_test_mode_the_whatsapp_goes_to_the_test_phone_never_the_farmer(tmp_path):
    from test_visit_calls import Dial
    v, wa = _visit_setup(tmp_path, Dial(), env={"GATE0_VISIT_TEST_PHONE": "9000000009"})
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1")
    assert [to for to, _, _ in wa.sent] == ["9000000009"]


def test_no_whatsapp_after_a_provider_failure_but_one_after_no_answer(tmp_path):
    from test_visit_calls import A, Dial
    v, wa = _visit_setup(tmp_path, Dial(status=A.FAILED))
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1")
    assert wa.sent == []
    (tmp_path / "b").mkdir()
    v2, wa2 = _visit_setup(tmp_path / "b", Dial(status=A.NO_ANSWER))
    v2.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1")
    assert wa2.sent == []                                         # a retry is still coming: no message yet
    for due in (T0.replace(minute=30), T0.replace(hour=11, minute=30)):   # the Gate 0 retries (30 min, then 1 h)
        v2._now = lambda at=due: at
        v2.run_due_retries()
    assert [k for _, k, _ in wa2.sent] == ["visit_missed"]                 # ACK-112: we tried to call you
