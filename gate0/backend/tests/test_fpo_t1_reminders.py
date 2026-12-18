"""T+1 / T+2 (MoM 13 Dec 2026, confirmed 15 Dec): while an approved advisory waits for the FPO's bill, the FPO gets a
reminder email every 3 hours in working hours (06:00-21:00), until the bill comes in or 21:00 on T+1 passes. Testing mode
(a short wait in Settings): every minute. The email goes to the FPO's address from Trust AI (or the test address)."""
from datetime import datetime, timedelta

from test_fpo_calls import RX, T0, bill, ev, heard
from test_visit_calls import IST, Clock, Dial, FakeTrustAI, context, make

AT = lambda h, m=0, d=2: datetime(2026, 12, d, h, m, tzinfo=IST)


def _waiting(tmp_path, email="fpo@example.com"):
    clock, dial = Clock(T0), Dial(out=heard(procured="yes", understood="yes"))
    v = make(tmp_path, dial, FakeTrustAI(context(**RX, fpo_email=email)), now=clock, env={"GATE0_ADVISORY_FPO_WAIT": ""})
    v.handle_event(*ev())                                   # approved 2 Dec 11:30: bill by 3 Dec 21:00
    return v, dial, clock, v._service.mailer


def test_every_3_hours_in_working_hours_until_the_deadline(tmp_path):
    v, _, clock, mail = _waiting(tmp_path)
    assert v.run_fpo_reminders(AT(12, 30)) == 0             # not 3 hours yet
    assert v.run_fpo_reminders(AT(14, 30)) == 1
    to, subject, text = mail.sent[0][:3]
    assert to == "fpo@example.com" and "9:00 PM on 03 Dec 2026" in subject and "cannot be extended" in text
    assert "9876543210" not in text                         # never the farmer's phone
    assert v.run_fpo_reminders(AT(15, 30)) == 0             # 1 hour later: not again
    assert v.run_fpo_reminders(AT(17, 30)) == 1
    assert v.run_fpo_reminders(AT(23, 0)) == 0              # outside 06:00-21:00
    assert v.run_fpo_reminders(AT(6, 30, d=3)) == 1
    assert v.run_fpo_reminders(AT(21, 30, d=3)) == 0        # the deadline has passed
    assert len(mail.sent) == 3


def test_no_more_reminders_once_the_bill_is_in(tmp_path):
    v, _, clock, mail = _waiting(tmp_path)
    clock.at = AT(13, 0)
    v.handle_event(*bill())
    assert v.run_fpo_reminders(AT(14, 30)) == 0 and not any("Reminder" in m[1] for m in mail.sent)


def test_no_email_address_no_reminder(tmp_path):
    v, _, _, mail = _waiting(tmp_path, email="")
    assert v.run_fpo_reminders(AT(14, 30)) == 0 and mail.sent == []


def test_testing_mode_reminds_every_minute_at_any_hour(tmp_path):
    clock = Clock(AT(22, 0))
    v = make(tmp_path, Dial(), FakeTrustAI(context(**RX, fpo_email="fpo@example.com")), now=clock,
             env={"GATE0_ADVISORY_FPO_WAIT": ""})
    v.fpo_delay = timedelta(minutes=3)                      # Settings, Testing mode: the deadline 3 minutes after approval
    v.handle_event(*ev())
    sent = [v.run_fpo_reminders(AT(22, m)) for m in (0, 1, 2, 4)]
    assert sent == [0, 1, 1, 0]                             # every minute, and none after the 3-minute deadline
