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


def _new_sheet(rows):
    """The product table with Trade Name and Technical as two columns (the agronomist's sheet since 26 Dec 2026)."""
    openpyxl = pytest.importorskip("openpyxl")
    from test_sheet_advisories import DAY, book, datetime
    wb = openpyxl.load_workbook(io.BytesIO(book(datetime(2026, 12, 18))))
    ws = wb["Asha"]
    ws.append([])
    ws.append(["3rd Advisory", "1 Barrel 200 lts", "Application Method", "Brand", "Trade Name", "Technical", "Dosage", "Total Qty (pcs)", "Amount"])
    for r in rows:
        ws.append([None, DAY, *r, 1, 4321])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


ROWS = [("Foliar Spray", "Farm Root", "Triplex", None, "10 ml / ltr"), ("Foliar Spray", "Farm Root", None, "Bacillus Amylo", "10 ml / ltr"),
        ("Foliar Spray", "Barrix", None, "Silicon wetter", "0.25ml / ltr"), ("Fertigation in drip", "Dhanuka", "Decide", "Etofenprox", "2 ltr / acre")]


def test_the_trade_name_column_is_what_the_farmer_hears(app):
    data = _new_sheet(ROWS)
    a = next(x for x in app.sheet_advisories(data)["advisories"] if x["name"] == "Asha Patil")
    assert [s["technical"] for s in a["steps"]] == ["Triplex", "Bacillus Amylo", "Silicon wetter", "Decide (Etofenprox)"]
    heard = [i.get("packet") for i in app.product_names.named(a["steps"])]
    assert heard == ["Triplex", None, "Barrix", "Decide"]                # two of Farm Root: the company does not tell which one
    assert [p for p in a["problems"] if "trade name" in p] == [
        "Farm Root Bacillus Amylo has no trade name, and the technical name is not said to the farmer. Write it in the sheet, or in Product names."]
    assert "4321" not in json.dumps(a)
    app.product_names.save([{"key": _keys(app)["Bacillus Amylo"], "packet": "Amylo Gold", "say": {}}])
    a = next(x for x in app.sheet_advisories(data)["advisories"] if x["name"] == "Asha Patil")
    assert not [p for p in a["problems"] if "trade name" in p]
    text = ps._build(app.product_names.named(a["steps"]), "", "en", None, {})
    assert not any(w in text for w in ("Bacillus", "Silicon", "Etofenprox")) and "2. Amylo Gold" in text


def test_a_name_corrected_in_the_list_stays_until_the_sheet_changes(app):
    app.sheet_advisories(_new_sheet(ROWS))
    app.product_names.save([{"key": _keys(app)["Triplex"], "packet": "Triplex Plus", "say": {"kn": "ಟ್ರಿಪ್ಲೆಕ್ಸ್"}}])
    app.sheet_advisories(_new_sheet(ROWS))
    assert app.product_names.named([{"product": "Farm Root", "technical": "Triplex"}])[0]["packet"] == "Triplex Plus"


def test_an_empty_form_of_the_next_advisory_is_shown_and_never_called(app):
    from sheet_import import read_workbook
    data = _new_sheet([("Foliar spray", None, None, None, None), ("Fertigation in drip", None, None, None, None)])
    app.import_plots(read_workbook(data), "Kavya Hegde")
    a = next(x for x in app.sheet_advisories(data)["advisories"] if x["name"] == "Asha Patil")
    assert a["steps"] == [] and a["blocked"] == "3rd Advisory of 19 December has no products yet. Fill in the table in the sheet."


def test_an_empty_row_and_zeros_of_a_formula_are_left_out():
    from sheet_advisories import advisories_in
    (a,) = [x for x in advisories_in(_new_sheet([*ROWS[:1], ("Fertigation in drip", None, None, None, None), ("0", "0", "0", 0, None)])) if x["name"] == "Asha Patil"]
    assert [s["technical"] for s in a["steps"]] == ["Triplex"] and a["problems"] == [] and "no product and is left out" in a["notes"][0]


@pytest.mark.parametrize("typed,said", [("0.25 ml/L (50 ml/200 L)", "0.25 ml per litre"), ("10 ml/L (2 L/200 L)", "10 ml per litre"),
                                        ("0.25 ml/L (500 ml/200 L)", "0.25 ml/L (500 ml/200 L)")])
def test_one_dose_written_twice(typed, said):
    from sheet_advisories import advisories_in, tidy_dose
    assert tidy_dose(typed) == said
    (a,) = [x for x in advisories_in(_new_sheet([("Foliar Spray", "Barrix", "Silwet", None, typed)])) if x["name"] == "Asha Patil"]
    assert any("do not agree" in p for p in a["problems"]) is ("(" in said)
