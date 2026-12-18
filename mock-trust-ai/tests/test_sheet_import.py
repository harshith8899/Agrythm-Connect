"""Farmers and plots from the agronomist's workbook (user, 17 Dec 2026). Made-up names and numbers only."""
import io
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")
from openpyxl.styles import PatternFill  # noqa: E402
from openpyxl.worksheet.hyperlink import Hyperlink  # noqa: E402

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T)]
from sheet_import import preview_rows, read_workbook  # noqa: E402
from test_mock_trust_ai import app  # noqa: E402

PINK = PatternFill("solid", fgColor="FFF4CCCC")


def workbook() -> bytes:
    wb = openpyxl.Workbook()
    ix = wb.active
    ix.title = "INDEX"
    ix.append(["Sl No.", "Farmer Name", "Survey No", "Hissa No", "VIllage", "In Acre", "Phone No.", "Language", "Age"])
    rows = [(1, "Test Farmer One", None, None, "Hokrana B", 2, 9876500001.0, "Kannada", 40, "Plot A", True),
            (2, "Test Farmer Two", "Survey 190", 8, "Mandaknalli", 1.5, 9876500002.0, "Telugu", None, "Plot B1", True),
            (3, "Test Farmer Two", "Survey 190", 7, "Mandaknalli", 1.5, 9876500002.0, "Telugu", None, "Plot B2", True),
            (4, "Not Pink", None, None, "Zaheerabad", 1, None, None, 50, "Plot C", False)]
    for sl, name, sy, hi, vil, ac, ph, lang, age, sheet, pink in rows:
        ix.append([sl, name, sy, hi, vil, ac, ph, lang, age])
        r = ix.max_row
        ix.cell(r, 2).hyperlink = Hyperlink(ref=f"B{r}", location=f"'{sheet}'!A1")
        if pink:
            for c in ix[r]:
                c.fill = PINK
        ws = wb.create_sheet(sheet)
        ws.append([name, "Ph", "EC", "O.C", "N"])
        ws.append(["Soil testing", 7.8, 0.14, 0.68, 259.22])
        ws.append(["(280-560)"])
        ws.append(["Watermelon"])
        ws.append(["Variety", "Simbha"])
        ws.append([datetime(2026, 12, 2), "2 Acre"])
        ws.append(["Spacing", "6ft x 40 Cm"])
        ws.append(["Basal Dose", datetime(2026, 12, 1)])          # before planting: a copied template row, left out
        ws.append(["1st Spray", datetime(2026, 12, 10)])
        ws.append(["2nd Spray", datetime(2027, 1, 5)])            # still to come: left out
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_the_pink_rows_with_their_plot_sheets():
    plots = read_workbook(workbook(), today=date(2026, 12, 17))
    assert [p["sl_no"] for p in plots] == [1, 2, 3]                       # the white row is left out
    one, b1, b2 = plots
    assert one["phone"] == "9876500001" and one["language"] == "kn" and one["sheet"] == "Plot A"
    assert one["variety"] == "Simbha" and one["planted"] == "2026-12-02" and "pH" not in one["soil"] and "Ph 7.8" in one["soil"]
    assert [s["what"] for s in one["steps"]] == ["1st Spray"]
    assert (b1["plot"], b2["plot"]) == ("190/8", "190/7") and b1["plots_of_farmer"] == b2["plots_of_farmer"] == 2
    assert b1["language"] == "te" and b2["sheet"] == "Plot B2"


def test_rows_by_sl_no_and_the_preview_masks_the_phone():
    plots = read_workbook(workbook(), rows=[4, 1], today=date(2026, 12, 17))
    assert [p["sl_no"] for p in plots] == [1, 4]
    shown = preview_rows(plots)
    assert shown[0]["phone"] == "9876500001"                       # whole, so a wrong number is seen before importing
    assert shown[1]["phone"] == "" and any("mobile" in x for x in shown[1]["problems"])
    assert any("language" in x for x in shown[1]["problems"])             # no language: Kannada, and it says so


def test_import_makes_one_record_per_plot_and_updates_on_reimport(tmp_path):
    a = app(tmp_path)
    plots = read_workbook(workbook(), today=date(2026, 12, 17))
    out = a.import_plots(plots, agronomist="Chetan Dabke", fpo_operator="Basavaraj K")
    assert out["added"] == 3 and out["updated"] == 0
    rec = a.farmer(out["farmer_ids"][1])
    assert rec["name"] == "Test Farmer Two" and rec["language"] == "te" and not rec["is_demo"]
    assert rec["crop_cycle"]["crop"] == "Watermelon" and rec["crop_cycle"]["variety"] == "Simbha"
    assert rec["team"]["agronomist"] == "Chetan Dabke"
    listed = {f["farmer_id"]: f for f in a.summaries()}
    assert listed[out["farmer_ids"][1]]["plot"] == "190/8" and listed[out["farmer_ids"][2]]["plot"] == "190/7"
    again = a.import_plots(plots, agronomist="Chetan Dabke")
    assert again["added"] == 0 and again["updated"] == 3 and again["farmer_ids"] == out["farmer_ids"]
    a.close()


class IndiaPost:
    """India Post's directory: which districts have a post office of that name."""
    WHERE = {"Hokrana": [("Bidar", "Karnataka")], "Rampur": [("Bidar", "Karnataka"), ("Raichur", "Karnataka")]}

    def __init__(self):
        self.asked = []

    def __call__(self, req, timeout=None):
        import io
        import json
        import urllib.parse
        if "postalpincode" not in req.full_url:
            return io.BytesIO(b"{}")
        name = urllib.parse.unquote(req.full_url.rsplit("/", 1)[-1])
        self.asked.append(name)
        offices = [{"Name": name, "District": d, "State": st} for d, st in self.WHERE.get(name, [])]
        return io.BytesIO(json.dumps([{"Status": "Success" if offices else "Error", "PostOffice": offices or None}]).encode())


def test_the_district_is_found_from_the_village_and_never_guessed(tmp_path):
    """The sheet has villages only (user, 18 Dec 2026)."""
    from test_mock_trust_ai import app
    post = IndiaPost()
    a = app(tmp_path, opener=post)
    plots = [{"village": "Hokrana B", "problems": []}, {"village": "Hokrana B", "problems": []}, {"village": "Rampur", "problems": []},
             {"village": "Nowhere", "problems": []}, {"village": "Rampur", "district": "Raichur", "problems": []}]
    a.fill_districts(plots)
    assert [(p.get("district"), p.get("state")) for p in plots[:2]] == [("Bidar", "Karnataka")] * 2
    assert not plots[2].get("district") and "more than one district" in plots[2]["problems"][0]
    assert not plots[3].get("district") and "not found" in plots[3]["problems"][0]
    assert plots[4]["district"] == "Raichur" and plots[4]["problems"] == []        # what the sheet says wins
    assert post.asked.count("Hokrana") == 1                                         # one lookup per village


def test_importing_saves_the_district_and_keeps_one_set_by_hand(tmp_path):
    from test_mock_trust_ai import app
    a = app(tmp_path, opener=IndiaPost())
    plot = {"sl_no": 1, "name": "Roopa", "village": "Hokrana B", "phone": "9876500001", "language": "kn", "survey": "1", "hissa": "",
            "plot": "1", "acres": 2.0, "steps": [], "problems": []}
    [fid] = a.import_plots(a.fill_districts([dict(plot)]))["farmer_ids"]
    assert (a._record(fid)["location"]["district"], a._record(fid)["location"]["state"]) == ("Bidar", "Karnataka")
    a.update_farmer(fid, {"farmers.district": "Kalaburagi"})
    a.import_plots([dict(plot)])                                                    # imported again, directory down
    assert a._record(fid)["location"]["district"] == "Kalaburagi"


def test_zaheerabad_is_in_sangareddy(tmp_path):
    """India Post's directory still says Medak (Harshith, 18 Dec 2026)."""
    from test_mock_trust_ai import app
    assert app(tmp_path, opener=IndiaPost())._district_of(" zaheerabad ") == ("Sangareddy", "Telangana")
