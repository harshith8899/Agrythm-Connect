"""User, 14 Dec 2026 (MoM 13 Dec): messages follow the channel in Settings. Meta cannot be asked beforehand whether a
number has WhatsApp; it says so after a send (error 131026, at once or on the webhook). Such a farmer gets the message by
email instead (SMS later), also when Settings say WhatsApp only, and from then on straight by email."""
from test_visit_messages_email import rows, setup
from weathercall.adapters.msg91_whatsapp import RecordingWhatsApp, WhatsAppHTTPError

NOT_ON_WA = WhatsAppHTTPError("HTTP 400 (code 131026) Message undeliverable")


def _flag(s):
    return s.db.execute("SELECT whatsapp FROM dash_farmers WHERE farmer_id='TA-F001'").fetchone()[0]


def test_whatsapp_only_sends_no_email_to_a_farmer_on_whatsapp(tmp_path):
    wa = RecordingWhatsApp()
    s, v, mail = setup(tmp_path, whatsapp=wa)
    s.message_channel = "whatsapp"
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert len(wa.sent) == 1 and mail.sent == []


def test_not_on_whatsapp_at_once_sends_the_email_even_with_whatsapp_only_and_remembers_it(tmp_path):
    wa = RecordingWhatsApp(fail=NOT_ON_WA)
    s, v, mail = setup(tmp_path, whatsapp=wa)
    s.message_channel = "whatsapp"
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert mail.sent == [] and _flag(s) == "no" and rows(s)[0][1:3] == ("whatsapp, then sms", "simulated")
    wa.fail = None                                     # next time WhatsApp is not tried at all
    out = s.send_whatsapp_once("TA-F001", "2026-12-05", "visit:other", "visit_acknowledgement",
                               ["Ravi", "Chetan", "Ginger", "02 Dec"], "9876543210", email=("Subject", "Text", "<p>Html</p>"))
    assert out == "simulated" and wa.sent == [] and mail.sent == [] and s.sms.sent    # straight to SMS (simulated)


def test_not_on_whatsapp_reported_later_on_the_webhook_sends_the_email(tmp_path):
    wa = RecordingWhatsApp()
    s, v, mail = setup(tmp_path, whatsapp=wa)
    s.message_channel = "whatsapp"
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert mail.sent == []
    assert s.whatsapp_status({"id": "REQ-1", "status": "failed",
                              "errors": [{"code": 131026, "title": "Message undeliverable"}]})
    assert mail.sent == [] and _flag(s) == "no" and s.sms.sent
    assert rows(s)[0][1:3] == ("whatsapp, then sms", "simulated")


def test_a_delivered_report_marks_the_farmer_as_on_whatsapp_and_others_are_ignored(tmp_path):
    wa = RecordingWhatsApp()
    s, v, mail = setup(tmp_path, whatsapp=wa)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert s.whatsapp_status({"id": "REQ-1", "status": "delivered"}) and _flag(s) == "yes"
    assert s.whatsapp_status({"id": "someone-else", "status": "failed"}) is False    # a soil-test message, not ours


def test_email_only_never_tries_whatsapp(tmp_path):
    wa = RecordingWhatsApp()
    s, v, mail = setup(tmp_path, whatsapp=wa)
    s.message_channel = "email"
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert wa.sent == [] and len(mail.sent) == 1
