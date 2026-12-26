"""The product list and the weather of the page (user, 26 Dec 2026). Made-up products and places; nothing leaves the test."""
import io
import json
import sys
import urllib.error
from datetime import timedelta
from pathlib import Path

import pytest

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T), str(HERE_T.parents[1]), str(HERE_T.parent)]
from mock_trust_ai import MockTrustAI  # noqa: E402
from server import route_get, route_post  # noqa: E402
from weathercall import product_script as ps  # noqa: E402

A = {"product": "Barrow", "technical": "Etofen", "dose": "1 g per litre", "method": "Foliar Spray"}
B = {"product": "Barrow", "technical": "Bacillus", "dose": "2 ml per litre", "method": "Foliar Spray", "same_tank": True}


@pytest.fixture
def app(tmp_path):
    a = MockTrustAI(tmp_path / "m.db", state_path=tmp_path / "s.json", env={}, background=False)
    a.script_fn = lambda items, notes, lang: ps._build(items, notes, lang, None, {})
    return a


def _fid(app):
    return next(f for f in app.farmers if app._record(f)["language"] == "kn")


def _keys(app):
    return {p["technical"]: p["key"] for p in app.product_names.list()["products"]}


def test_the_packet_name_reaches_the_script_and_the_call_but_not_the_saved_advisory(app):
    fid = _fid(app)
    app.save_advisory(fid, [A, B])
    before = app.write_product_script(fid, [A, B])["spoken"]
    assert "Barrow Etofen" in before
    k = _keys(app)
    out = app.product_names.save([{"key": k["Etofen"], "packet": "Zorro", "say": {"kn": "ಜೋರೋ"}}])
    assert next(p for p in out["products"] if p["key"] == k["Etofen"])["packet"] == "Zorro"
    script = app.write_product_script(fid, [A, B])["spoken"]
    assert "ಜೋರೋ" in script and "Etofen" not in script
    app.save_advisory(fid, [A, B], spoken=script, recommendation=True)
    items = app.context(fid)["prescription"]["items"]
    assert items[0]["packet"] == "Zorro" and items[0]["technical"] == "Etofen" and "packet" not in items[1]
    assert all("packet" not in i for i in app._record(fid)["prescription"]["items"])
    app.save_advisory(fid, [A, B], spoken=before, recommendation=True)
    with pytest.raises(ValueError, match="does not have its name"):           # an old script is not read with the old name
        app.approve_advisory(fid, "Asha")


def test_two_products_with_one_packet_name_are_said_in_full(app):
    app.product_names.seen([A, B])
    k = _keys(app)
    app.product_names.save([{"key": k["Etofen"], "packet": "Zorro", "say": {}}, {"key": k["Bacillus"], "packet": "zorro", "say": {}}])
    assert all("packet" not in i for i in app.product_names.named([A, B])) and app.product_names.named([A])[0]["packet"] == "Zorro"


def test_the_same_product_written_with_other_spaces_is_one_line(app):
    app.product_names.seen([A, {**A, "product": "BARROW ", "technical": "etofen."}, {**A, "technical": "Etofin"}])
    names = [p["technical"] for p in app.product_names.list()["products"]]
    assert names.count("Etofen") == 1 and "etofen." not in names and "Etofin" in names


@pytest.mark.parametrize("packet,say,why", [
    ("ಜೋರೋ", {}, "English letters"), ("Zorro", {"kn": "జోరో"}, "another language"), ("", {"kn": "ಜೋರೋ"}, "packet name first"),
    ("98450 12345", {}, "short name"), ("Zorro. Call now", {}, "short name")])
def test_a_wrong_name_is_refused(app, packet, say, why):
    app.product_names.seen([A])
    with pytest.raises(ValueError, match=why):
        app.product_names.save([{"key": _keys(app)["Etofen"], "packet": packet, "say": say}])
    assert app.product_names.named([A]) == [A]


def test_only_the_admin_changes_the_list(app):
    app.product_names.seen([A])
    body = {"products": [{"key": _keys(app)["Etofen"], "packet": "Zorro", "say": {}}]}
    assert route_post(app, "/api/product-names", body, headers={"X-Mock-Role": "agronomist"})[0] in (400, 403)
    assert route_post(app, "/api/product-names", body)[0] == 200
    assert "Zorro" in json.dumps(route_get(app, "/api/product-names")[1])


def test_the_letters_are_only_shown_and_wrong_ones_left_out(app):
    app.product_names.seen([A])
    app._env["GEMINI_API_KEY"] = "k"
    text = json.dumps({"names": [{"kn": "ಜೋರೋ", "te": "Zorro", "hi": "ज़ोरो"}]})
    app._open = lambda *a, **k: io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode())
    assert app.product_names.suggest(["Zorro"]) == {"names": {"Zorro": {"kn": "ಜೋರೋ", "te": "", "hi": "ज़ोरो"}}}
    assert app.product_names.named([A]) == [A]


def test_the_weather_falls_back_on_the_last_one_that_was_read(app, monkeypatch):
    monkeypatch.delenv("WEATHERAPI_KEY", raising=False)
    fid = next(f for f in app.farmers if app._record(f)["farm"]["lat"])
    day = app._now().date()
    daily = {"time": [(day + timedelta(days=n)).isoformat() for n in range(3)], **{k: [1, 2, 3] for k in (
        "temperature_2m_min", "temperature_2m_max", "precipitation_probability_max", "precipitation_sum", "wind_speed_10m_max", "relative_humidity_2m_mean")}}
    app._open = lambda *a, **k: io.BytesIO(json.dumps({"daily": daily}).encode())
    first = app.weather(fid)
    assert first["source"] == "Open-Meteo" and len(first["days"]) == 3 and "saved" not in first

    def busy(*a, **k):
        raise urllib.error.HTTPError("u", 429, "x", {}, None)
    app._open = busy
    app._weather_cache.clear()
    again = app.weather(fid)
    assert again["saved"] and again["days"] == first["days"] and again["fetched_at"] == first["fetched_at"] and "busy" in again["why"]
    app._exec("DELETE FROM mock_settings WHERE k=?", (f"weather:{fid}",))
    assert app.weather(fid) == {"available": False, "error": "The weather service is busy"}


def test_the_weather_comes_from_the_source_of_the_calls_when_it_is_set_up(app, monkeypatch):
    monkeypatch.setenv("WEATHERAPI_KEY", "k")
    fid = next(f for f in app.farmers if app._record(f)["farm"]["lat"])
    day = {"maxtemp_c": 30, "mintemp_c": 18, "maxwind_kph": 9, "avghumidity": 60, "daily_chance_of_rain": 10, "condition": {"text": "Sunny"}}
    asked = []

    def answer(url, **k):
        asked.append(url)
        return io.BytesIO(json.dumps({"forecast": {"forecastday": [{"date": app._now().date().isoformat(), "day": day}]}}).encode())
    app._open = answer
    got = app.weather(fid)
    assert got["source"] == "WeatherAPI.com" and got["days"][0]["temp_max"] == 30 and "weatherapi.com" in asked[0]
    assert "key" not in json.dumps(got)
