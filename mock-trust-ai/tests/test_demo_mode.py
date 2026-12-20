"""The page's Real / Simulated switch (user, 17 Dec 2026): it is about calls only; emails and WhatsApp always go out when set up."""
import sys
from pathlib import Path
from types import SimpleNamespace

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(HERE_T.parents[1]), str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T)]
from run_demo import DemoMode  # noqa: E402
from weathercall.adapters.dialers import MockVisitDialler  # noqa: E402
from weathercall.adapters.msg91_whatsapp import NullWhatsApp  # noqa: E402


def parts():
    return SimpleNamespace(dialler="start", drop_simulated=lambda: 0), \
        SimpleNamespace(dialler="start", mailer="start", whatsapp="start", forget_simulated_today=lambda: 0), \
        SimpleNamespace(pre=SimpleNamespace(sender="start"))


def test_simulated_stops_only_the_calls():
    visits, service, mock = parts()
    m = DemoMode(service, visits, mock, {"GATE0_RESEND_API_KEY": "k", "GATE0_MAIL_FROM": "a@b.c"})   # only email set up
    st = m.set(False)
    assert st["real"] is False and st["parts"] == {"calls": "simulated", "email": "real", "whatsapp": "not set up"}
    assert isinstance(visits.dialler, MockVisitDialler) and not getattr(service.dialler, "live", False)
    assert service.mailer.live is True                                  # the email still goes out
    assert isinstance(service.whatsapp, NullWhatsApp) and mock.pre.sender is None   # not set up: off


def test_real_places_the_calls_and_says_what_is_not_set_up():
    visits, service, mock = parts()
    m = DemoMode(service, visits, mock, {"GATE0_RESEND_API_KEY": "k", "GATE0_MAIL_FROM": "a@b.c"})
    st = m.set(True)
    assert st["real"] is True and st["parts"] == {"calls": "not set up", "email": "real", "whatsapp": "not set up"}
    m.set(False)
    assert isinstance(visits.dialler, MockVisitDialler) and service.mailer.live is True and m.status()["real"] is False


def test_the_test_phone_is_shown_masked():
    visits, service, mock = parts()
    st = DemoMode(service, visits, mock, {"GATE0_VISIT_TEST_PHONE": "9876543210"}).status()
    assert "9876543210" not in st["test_phone"] and st["test_phone"].endswith("3210")
