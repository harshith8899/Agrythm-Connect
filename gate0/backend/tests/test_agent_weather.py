"""Weather during a visit or advisory call (user, 10 Dec 2026): when the farmer asks about the weather, the Sarvam agent
says "give me a second" and calls Agrythm Connect's GET /api/agent/weather?call_ref=<the call's event id>. The answer is
today's weather for the farmer's village from the same weather source as the weather calls. Only the agent can call it
(its own token, X-Agent-Token = GATE0_AGENT_TOOL_TOKEN), and it never returns a name, a phone number or any farmer detail
beyond the place."""
from test_fpo_calls import ev, heard, setup
from weathercall.contracts import WeatherReport

TOKEN = {"GATE0_AGENT_TOOL_TOKEN": "tool-secret", "GATE0_ADVISORY_FPO_WAIT": "0"}


def _called(tmp_path, env=TOKEN):
    v, dial, _ = setup(tmp_path, out=heard(procured="yes", understood="yes"), env=env)
    v.handle_event(*ev())
    return v, dial


class OneWeather:
    """Today's weather for any place (the mock provider knows only its demo places)."""
    def get_weather(self, place_name, latitude, longitude, call_date):
        return WeatherReport(place_name=place_name, summary="sunny", temp_min_c=18, temp_max_c=29, wind_kmh=14, rain_chance_pct=20,
                             humidity_pct=60, source="test")


def test_the_agent_gets_todays_weather_for_the_farmer_of_the_call(tmp_path):
    v, _ = _called(tmp_path)
    v._service._weather = OneWeather()
    code, body = v.weather_for_call("EV-RX", "tool-secret")
    assert code == 200 and body["available"] is True
    for key in ("place", "temp_min_c", "temp_max_c", "wind_kmh", "rain_chance_pct", "humidity_pct"):
        assert key in body
    assert not {"name", "phone", "farmer_id", "farmer_name"} & set(body)


def test_the_tool_is_closed_without_its_token(tmp_path):
    v, _ = _called(tmp_path, env={"GATE0_ADVISORY_FPO_WAIT": "0"})
    assert v.weather_for_call("EV-RX", "")[0] == 503                 # not set up: never open
    (tmp_path / "b").mkdir()
    v2, _ = _called(tmp_path / "b")
    assert v2.weather_for_call("EV-RX", "wrong")[0] == 401


def test_an_unknown_call_gets_nothing(tmp_path):
    v, _ = _called(tmp_path)
    assert v.weather_for_call("EV-NOPE", "tool-secret")[0] == 404


def test_no_weather_is_said_plainly(tmp_path):
    v, _ = _called(tmp_path)
    v._service._weather = type("NoWeather", (), {"get_weather": lambda *a, **k: None})()
    code, body = v.weather_for_call("EV-RX", "tool-secret")
    assert code == 200 and body["available"] is False and "not available" in body["message"]


def test_the_call_carries_its_reference_only_when_the_tool_is_on(tmp_path):
    _, dial = _called(tmp_path)
    assert "call_ref" not in dial.placed[0][2]                       # the agent refuses variables it does not declare
    (tmp_path / "c").mkdir()
    _, dial2 = _called(tmp_path / "c", env={**TOKEN, "SARVAM_VISIT_WEATHER_TOOL": "on"})
    assert dial2.placed[0][2]["call_ref"] == "EV-RX"
