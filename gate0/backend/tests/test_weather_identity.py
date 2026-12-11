"""The weather call asks 'Am I speaking with ...' only on the farmer's first calls too (user, 8 Dec 2026). The count is the
same one the visit and advisory calls use: answered calls of any kind. Sent to the weather agent only with
SARVAM_WEATHER_IDENTITY=on (it refuses a call with a detail it does not declare)."""
from datetime import datetime

from weathercall.adapters.dialers import MockDialler
from weathercall.adapters.mailer import RecordingMailer
from weathercall.contracts import FarmerContext, Language
from weathercall.service import IST, DashboardService

T0 = datetime(2026, 12, 8, 9, 0, tzinfo=IST)


class W:
    place_name, temp_min_c, temp_max_c, wind_kmh, rain_chance_pct, humidity_pct = "Halbarga", 21, 32, 14, 30, 65


def service(tmp_path, **env):
    s = DashboardService(str(tmp_path / "w.db"), dialler=MockDialler(), mailer=RecordingMailer(),
                         env={"GATE0_WEATHER": "mock", **env}, now=lambda: T0)
    return s


def farmer():
    return FarmerContext(farmer_id="F1", display_name="Ravi", language=Language("kn"), place_name="Halbarga",
                         latitude=17.9, longitude=77.5, consent=True, active=True, phone="9000000000")


def answered(s, n, understood="yes"):
    for i in range(n):
        s.db.execute("INSERT INTO dash_results(farmer_id, call_date, status, understood_weather) VALUES(?,?,?,?)",
                     ("F1", f"2026-11-{10 + i:02d}", "completed", understood))
    s.db.commit()


def test_without_the_switch_the_weather_call_is_unchanged(tmp_path):
    v = service(tmp_path)._variables(farmer(), W())
    assert "identity_check" not in v and "call_topic" not in v


def test_the_first_three_weather_calls_ask_who_it_is(tmp_path):
    s = service(tmp_path, SARVAM_WEATHER_IDENTITY="on")
    seen = []
    for _ in range(5):
        seen.append(s._variables(farmer(), W())["identity_check"])
        s.db.execute("INSERT INTO dash_results(farmer_id, call_date, status, understood_weather) VALUES(?,?,?,?)",
                     ("F1", f"2026-11-{10 + len(seen):02d}", "completed", "yes"))
        s.db.commit()
    assert seen == ["yes", "yes", "yes", "no", "no"]
    assert s._variables(farmer(), W())["call_topic"] == "today's weather for Halbarga"


def test_unanswered_weather_calls_do_not_count(tmp_path):
    s = service(tmp_path, SARVAM_WEATHER_IDENTITY="on")
    answered(s, 5, understood="no_response")
    assert s._variables(farmer(), W())["identity_check"] == "yes"


def test_visit_and_advisory_calls_count_for_the_weather_call(tmp_path):
    from test_visit_calls import FakeTrustAI, context
    from weathercall.visits import VisitCalls
    s = service(tmp_path, SARVAM_WEATHER_IDENTITY="on")
    VisitCalls(s, env={"TRUST_AI_WEBHOOK_SECRET": "x"}, trust_ai=FakeTrustAI(context()), background=False)
    for i in range(3):
        s.db.execute("INSERT INTO visit_calls(event_id, received_at, event_type, farmer_id, status, outcome, acknowledged) "
                     "VALUES(?,?,?,?,?,?,?)", (f"E{i}", "2026-12-01T10:00:00+05:30", "visit_completed", "F1", "completed",
                                               "Completed", "yes"))
    s.db.commit()
    assert s._variables(farmer(), W())["identity_check"] == "no"
    assert s.confirmed_calls("F1") == 3
