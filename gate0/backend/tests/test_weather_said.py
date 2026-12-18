"""The weather is shown only on a call where the agent told it (user, 18 Dec 2026)."""
import json

import pytest
from test_agent_weather import OneWeather
from test_call_log_rows import row as log_row
from test_fpo_calls import ev, heard, row, setup
from weathercall.server import visit_call_rows
from weathercall.weather_said import weather_given

NOW = {"GATE0_ADVISORY_FPO_WAIT": "0"}


def said(text, who="Agent"):
    return [{"speaker": "Agent", "text": "Namaste"}, {"speaker": who, "text": text}]


@pytest.mark.parametrize("text", ["Today it is 18 to 29 degrees.", "It is 29°C now.", "तापमान 18 से 29 डिग्री रहेगा।",
                                  "ತಾಪಮಾನ 18 ರಿಂದ 29 ಡಿಗ್ರಿ ಇರುತ್ತದೆ.", "ఉష్ణోగ్రత 18 నుండి 29 డిగ్రీల మధ్య ఉంటుంది."])
def test_the_temperature_said_by_the_agent_counts_in_every_language(text):
    assert weather_given(said(text)) is True


@pytest.mark.parametrize("turns", [None, [], said("Sorry, I could not get today's weather right now."),
                                   said("Spray in the evening, 2.5 grams per litre."), said("Is it 30 degrees today?", "Farmer")])
def test_anything_else_does_not(turns):
    assert weather_given(turns) is False


def _advisory(tmp_path, text):
    v, _, _ = setup(tmp_path, out=heard(procured="yes", understood="yes", transcript=said(text)), env=NOW)
    v._service._weather = OneWeather()
    v.handle_event(*ev())
    return row(v, "EV-RX")


def test_an_advisory_call_where_the_weather_was_told_keeps_its_figures(tmp_path):
    c = _advisory(tmp_path, "Today it is 18 to 29 degrees.")
    assert c["weather"] == {"temp_min": 18, "temp_max": 29, "wind": 14, "rain": 20, "humidity": 60, "source": "test"}
    [r] = visit_call_rows([c], [])
    assert r["weather_given"] is True and r["weather_temp"] == "18-29"
    assert (r["weather_windspeed"], r["weather_rainfall"], r["weather_humidity"]) == (14, 20, 60)


def test_an_advisory_call_without_weather_shows_none(tmp_path):
    c = _advisory(tmp_path, "Spray in the evening.")
    assert c["weather"] == {}
    [r] = visit_call_rows([c], [])
    assert r["weather_given"] is False and r["weather_temp"] is None


def test_a_later_try_without_weather_clears_it(tmp_path):
    v, _, _ = setup(tmp_path, out=heard(procured="yes", understood="yes", transcript=said("18 to 29 degrees")), env=NOW)
    v._service._weather = OneWeather()
    v.handle_event(*ev())
    v._update("EV-RX", transcript=json.dumps(said("Goodbye")))
    assert row(v, "EV-RX")["weather"] == {}


def test_a_row_from_before_this_has_no_weather():
    [r] = visit_call_rows([log_row()], [])
    assert r["weather_given"] is False


def test_a_weather_call_says_whether_it_was_told():
    from weathercall.service import _weather_told
    assert _weather_told("answered", "yes", []) is True                       # understood: it was told
    assert _weather_told("answered", "no", []) is True
    assert _weather_told("answered", "no_response", said("18 to 29 degrees")) is True
    assert _weather_told("answered", "", said("Please call me later", "Farmer")) is False
    assert _weather_told("no_answer", "", []) is False
