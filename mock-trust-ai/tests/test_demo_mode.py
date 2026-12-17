"""The page's Real / Simulated switch (user, 17 Dec 2026): Simulated sends nothing; Real uses what gate0/.env sets up."""
import sys
from pathlib import Path
from types import SimpleNamespace

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(HERE_T.parents[1]), str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T)]
from run_demo import DemoMode  # noqa: E402
from weathercall.adapters.dialers import MockVisitDialler  # noqa: E402
from weathercall.adapters.mailer import NullMailer  # noqa: E402
from weathercall.adapters.msg91_whatsapp import NullWhatsApp  # noqa: E402


def parts():
    return SimpleNamespace(dialler="start"), SimpleNamespace(dialler="start", mailer="start", whatsapp="start"), \
        SimpleNamespace(pre=SimpleNamespace(sender="start"))


def test_simulated_sends_nothing():
    visits, service, mock = parts()
    m = DemoMode(service, visits, mock, {})
    st = m.set(False)
    assert st["real"] is False and set(st["parts"].values()) == {"simulated"}
    assert isinstance(visits.dialler, MockVisitDialler) and not getattr(service.dialler, "live", False)
    assert isinstance(service.mailer, NullMailer) and isinstance(service.whatsapp, NullWhatsApp) and mock.pre.sender is None


def test_real_says_what_is_not_set_up_and_can_switch_back():
    visits, service, mock = parts()
    m = DemoMode(service, visits, mock, {"GATE0_RESEND_API_KEY": "k", "GATE0_MAIL_FROM": "a@b.c"})   # only email set up
    st = m.set(True)
    assert st["real"] is True
    assert st["parts"] == {"calls": "not set up", "email": "real", "whatsapp": "not set up"}
    assert service.mailer.live is True
    m.set(False)
    assert isinstance(service.mailer, NullMailer) and m.status()["real"] is False


def test_the_test_phone_is_shown_masked():
    visits, service, mock = parts()
    st = DemoMode(service, visits, mock, {"GATE0_VISIT_TEST_PHONE": "9876543210"}).status()
    assert "9876543210" not in st["test_phone"] and st["test_phone"].endswith("3210")
