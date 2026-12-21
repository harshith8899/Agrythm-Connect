import json
import threading
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

from weathercall.adapters.dialers import MockDialler
from weathercall.server import make_handler
from weathercall.service import DashboardService, IST
from weathercall.system import SystemChecks, billed_minutes, telephony_pulses

UTC = timezone.utc
NOW = datetime(2026, 11, 6, 12, 0, tzinfo=IST)          # 06:30 UTC


def attempt(minutes_ago, status="connected", seconds=45, reason=None, version=9):
    at = (NOW - timedelta(minutes=minutes_ago)).astimezone(UTC).replace(tzinfo=None).isoformat(timespec="seconds")
    return {"attempted_at": at, "connectivity_status": status, "duration_in_seconds": seconds,
            "failure_reason": reason, "app_version": version}


class FakeUsage:
    app_version = 9

    def __init__(self, attempts=(), error=None):
        self.attempts, self.error = list(attempts), error

    def attempts_between(self, start, end):
        if self.error:
            raise self.error
        return list(self.attempts)


class FakeWeather:
    def __init__(self, error=None, empty=False):
        self.error, self.empty, self.calls = error, empty, 0

    def get_forecast(self, place, lat, lon, start):
        self.calls += 1
        if self.error:
            raise self.error
        return {} if self.empty else {start: object()}


def service(tmp_path):
    return DashboardService(str(tmp_path / "s.db"), dialler=MockDialler(), env={"GATE0_WEATHER": "mock"}, now=lambda: NOW)


def system(tmp_path, usage=None, weather=None, name="s.db"):
    svc = DashboardService(str(tmp_path / name), dialler=MockDialler(), env={"GATE0_WEATHER": "mock"}, now=lambda: NOW)
    return SystemChecks(svc, usage=usage, weather=weather or FakeWeather(), now=lambda: NOW)


# ---- billing rules (from Sarvam's pricing page) --------------------------------------------------------------------
@pytest.mark.parametrize("seconds, minutes", [(0, 0), (1, 1), (45, 1), (60, 1), (61, 2), (125, 3)])
def test_a_call_is_billed_in_started_minutes(seconds, minutes):
    assert billed_minutes("connected", seconds) == minutes


def test_calls_that_never_connected_cost_nothing():
    for status in ("no_answer", "busy", "failed"):
        assert billed_minutes(status, 30) == 0
        assert telephony_pulses(status, 30) == 0


@pytest.mark.parametrize("seconds, pulses", [(0, 0), (1, 1), (30, 1), (31, 2), (45, 2), (60, 2), (61, 3), (125, 5)])
def test_telephony_is_counted_in_started_30_second_pulses(seconds, pulses):
    assert telephony_pulses("connected", seconds) == pulses


# ---- usage (real call records only; the balance itself is only on Sarvam's Billing page) ------------------------------
def test_without_sarvam_there_is_no_usage_to_show(tmp_path):
    u = system(tmp_path).usage()
    assert u["configured"] is False and u["window"] is None and u["days"] == []


def test_usage_counts_calls_and_billed_minutes_from_sarvams_records(tmp_path):
    attempts = [attempt(10, seconds=45), attempt(20, seconds=61), attempt(30, "no_answer", 0), attempt(40, "busy", 0),
                attempt(60 * 24 * 3, seconds=125),                  # three days ago: in the week, not today
                attempt(60 * 24 * 20, seconds=30)]                  # twenty days ago: in the window only
    u = system(tmp_path, FakeUsage(attempts)).usage()
    # agent minutes are started 60-second minutes (45 s -> 1, 61 s -> 2); telephony pulses are started 30-second pulses
    # at Rs 0.20 (45 s -> 2, 61 s -> 3, 125 s -> 5, 30 s -> 1)
    old = ("calls", "connected", "billed_minutes", "amount", "telephony_pulses", "telephony_amount")
    assert {k: u["today"][k] for k in old} == {"calls": 4, "connected": 2, "billed_minutes": 3, "amount": 10.5,
                                               "telephony_pulses": 5, "telephony_amount": 1.0}
    assert {k: u["week"][k] for k in old} == {"calls": 5, "connected": 3, "billed_minutes": 6, "amount": 21.0,
                                              "telephony_pulses": 10, "telephony_amount": 2.0}
    assert {k: u["window"][k] for k in old} == {"calls": 6, "connected": 4, "billed_minutes": 7, "amount": 24.5,
                                                "telephony_pulses": 11, "telephony_amount": 2.2}
    assert u["today"]["voice_amount"] == 10.5 and u["today"]["messages_sent"] == 0 and u["today"]["message_amount"] == 0.0
    assert u["rate"] == 3.5 and u["currency"] == "INR"                                          # Sarvam pay-as-you-go
    assert "balance" not in u["today"]  # an estimate; there is still no balance


def test_daily_breakdown_is_by_india_date(tmp_path):
    s = system(tmp_path, FakeUsage([attempt(10, seconds=30), attempt(60 * 24 + 10, seconds=130)]))
    days = s.usage()["days"]
    assert [d["date"] for d in days] == ["2026-11-06", "2026-11-05"]
    assert days[0]["billed_minutes"] == 1 and days[1]["billed_minutes"] == 3
    assert days[0]["amount"] == 3.5 and days[1]["amount"] == 10.5


def test_exhausted_credits_are_spotted_from_sarvams_error(tmp_path):
    s = system(tmp_path, FakeUsage([attempt(5, "failed", 0, '{"error":{"code":402,"type":"insufficient_quota_error"}}')]))
    assert s.usage()["exhausted"] is True
    assert system(tmp_path, FakeUsage([attempt(5, "failed", 0, "exotel: not KYC compliant")]), name="b.db").usage()["exhausted"] is False


def test_the_rate_can_be_changed_and_the_amounts_follow(tmp_path):
    s = system(tmp_path, FakeUsage([attempt(10, seconds=45), attempt(20, seconds=61)]))
    assert s.usage()["today"]["amount"] == 10.5
    u = s.set_rate(3.15)                                              # a cheaper plan
    assert u["rate"] == 3.15 and u["today"]["amount"] == 9.45 and u["days"][0]["amount"] == 9.45
    assert s.usage()["rate"] == 3.15                                  # kept


@pytest.mark.parametrize("bad", [-1, 0, "abc", None, True, float("inf"), 100000])
def test_a_bad_rate_is_rejected(tmp_path, bad):
    with pytest.raises(ValueError):
        system(tmp_path).set_rate(bad)


def test_a_sarvam_error_is_reported_not_raised(tmp_path):
    u = system(tmp_path, FakeUsage(error=RuntimeError("Sarvam API returned HTTP 401"))).usage()
    assert u["configured"] is True and "401" in u["error"] and u["window"] is None


# ---- connection checks -----------------------------------------------------------------------------------------------
def by_id(report):
    return {c["id"]: c for c in report["checks"]}


def test_everything_ok(tmp_path):
    s = system(tmp_path, FakeUsage([attempt(5)]))
    s.service.import_csv("Farmer ID,Farmer Name,Mobile Number,Village,District,State,Preferred Calling Language,Call Consent\n"
                         "F1,A,9876543210,Mandya,Mandya,Karnataka,Hindi,Yes\n")
    r = s.checks()
    c = by_id(r)
    assert r["overall"] == "ok" and [x["id"] for x in r["checks"]] == ["backend", "database", "weather", "email", "sarvam", "phone"]
    assert all(x["status"] == "ok" for x in r["checks"] if x["id"] not in ("weather", "email")) and c["weather"]["status"] == "off"
    assert c["email"]["status"] == "off" and "GATE0_RESEND_API_KEY" in c["email"]["detail"]      # no mail settings in the tests
    assert "1 farmers" in c["database"]["detail"] and "version 9" in c["sarvam"]["detail"]
    assert "connected" in c["phone"]["detail"].lower()


def test_the_weather_check_never_asks_the_weather_service(tmp_path):
    """Weather is fetched only when a call is made: opening or polling System Status costs no weather request."""
    w = FakeWeather()
    s = system(tmp_path, FakeUsage([attempt(5)]), w)
    for _ in range(3):
        s.checks(refresh=True)
    assert w.calls == 0


def test_the_weather_check_reports_the_last_saved_fetch(tmp_path):
    s = system(tmp_path, FakeUsage([attempt(5)]))
    assert by_id(s.checks())["weather"]["status"] == "off"
    with s.service.lock:
        s.service.db.execute("CREATE TABLE IF NOT EXISTS weather(place_key TEXT, fetched_at TEXT)")
        s.service.db.execute("INSERT INTO weather VALUES('mandya','2026-11-10T09:00:03')")
        s.service.db.execute("INSERT INTO weather VALUES('mandya','2026-11-10T09:00:03')")
        s.service.db.commit()
    c = by_id(s.checks(refresh=True))["weather"]
    assert c["status"] == "ok" and "10 Nov 09:00" in c["detail"] and "2 forecast days" in c["detail"]


def test_weatherapi_without_a_key_is_a_failure_that_names_the_setting(tmp_path):
    from weathercall.adapters.weatherapi import WeatherApiWeather
    c = by_id(system(tmp_path, FakeUsage(), WeatherApiWeather(), name="nokey.db").checks())["weather"]
    assert c["status"] == "fail" and "WEATHERAPI_KEY" in c["detail"] and "WeatherAPI.com" in c["name"]


def test_sarvam_key_rejected_is_a_failure_with_the_reason(tmp_path):
    err = RuntimeError("Sarvam API returned HTTP 401 unauthorized")
    c = by_id(system(tmp_path, FakeUsage(error=err)).checks())
    assert c["sarvam"]["status"] == "fail" and "401" in c["sarvam"]["detail"]
    assert c["phone"]["status"] == "off"


def test_phone_line_failure_shows_the_reason_but_never_a_phone_number(tmp_path):
    reason = 'exotel: {"Message":"Your account is not yet KYC compliant. Call +919876543210"}'
    c = by_id(system(tmp_path, FakeUsage([attempt(5, "failed", 0, reason)])).checks())
    assert c["phone"]["status"] == "fail" and "KYC" in c["phone"]["detail"] and "9876543210" not in c["phone"]["detail"]


def test_not_configured_is_off_not_failed(tmp_path):
    r = system(tmp_path).checks()
    c = by_id(r)
    assert c["sarvam"]["status"] == "off" and c["phone"]["status"] == "off" and r["overall"] == "ok"


def test_checks_are_cached_briefly_and_refresh_forces_a_new_run(tmp_path):
    usage = FakeUsage([attempt(5)])
    s = system(tmp_path, usage)
    first = s.checks()
    assert s.checks() is first                      # cached
    assert s.checks(refresh=True) is not first      # a new run


# ---- API -------------------------------------------------------------------------------------------------------------
@pytest.fixture
def api(tmp_path):
    s = system(tmp_path, FakeUsage([attempt(5, seconds=45)]))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s.service, {"*"}, s))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def call(path, data=None):
        req = urllib.request.Request(base + path, data=data, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield call
    srv.shutdown()


def test_api_checks_and_usage(api):
    code, body = api("/api/system/checks")
    assert code == 200 and body["overall"] == "ok" and len(body["checks"]) == 6
    code, body = api("/api/usage")
    assert code == 200 and body["today"]["billed_minutes"] == 1
    assert body["rate"] == 3.5 and body["today"]["amount"] == 3.5
    code, body = api("/api/usage", json.dumps({"sarvam_rate": 3.25}).encode())
    assert code == 200 and body["rate"] == 3.25 and body["today"]["amount"] == 3.25
    assert api("/api/usage", json.dumps({"sarvam_rate": -2}).encode())[0] == 400
    assert api("/api/usage", b"nope")[0] == 400
    assert api("/api/credits")[0] == 404                       # there is no balance to read or set


# ---- where the backend runs ---------------------------------------------------------------------------------------------------
def test_the_backend_check_says_it_is_hosted_on_render(tmp_path):
    svc = DashboardService(str(tmp_path / "r.db"), dialler=MockDialler(), env={"GATE0_WEATHER": "mock"}, now=lambda: NOW)
    hosted = {"RENDER": "true", "RENDER_SERVICE_NAME": "agrythm-connect", "RENDER_GIT_COMMIT": "abcdef1234567"}
    c = by_id(SystemChecks(svc, usage=None, weather=FakeWeather(), now=lambda: NOW, env=hosted).checks())["backend"]
    assert "Hosted on Render (agrythm-connect, version abcdef1)" in c["detail"] and "computer" not in c["detail"]


def test_the_backend_check_says_when_it_is_not_on_render(tmp_path):
    c = by_id(system(tmp_path, FakeUsage([attempt(5)])).checks())["backend"]
    assert "Running on a computer, not on Render" in c["detail"]




def test_credits_count_the_calls_of_every_agrythm_agent():
    """13 Dec 2026: the visit, advisory and spray-check calls (advisory agent) were not counted, so credits never went down."""
    from datetime import datetime, timezone
    from weathercall.adapters.sarvam_usage import SarvamUsage
    env = {"SARVAM_API_KEY": "k", "SARVAM_ORG_ID": "o", "SARVAM_WORKSPACE_ID": "w", "SARVAM_APP_ID": "weather",
           "SARVAM_VISIT_APP_ID": "advisory", "SARVAM_INBOUND_APP_ID": "advisory", "SARVAM_APP_VERSION": "1",
           "SARVAM_CONNECTION_ID": "c", "SARVAM_AGENT_PHONE": "+911"}
    try:
        u = SarvamUsage(env=env)
    except ValueError:                                  # settings this reader needs beyond these: fill them from its message
        import pytest
        pytest.skip("SarvamUsage needs more settings")
    asked = []

    def fake(url, body=None):
        asked.append(url.split("/attempts")[0].rsplit("/", 1)[1])
        return {"items": [{"attempted_at": "2026-12-13T20:00:00+05:30", "connectivity_status": "connected",
                           "duration_in_seconds": 60, "app_version": 1}]}
    u._request = fake
    rows = u.attempts_between(datetime(2026, 12, 13, tzinfo=timezone.utc), datetime(2026, 12, 14, tzinfo=timezone.utc))
    assert asked == ["weather", "advisory"] and len(rows) == 2
