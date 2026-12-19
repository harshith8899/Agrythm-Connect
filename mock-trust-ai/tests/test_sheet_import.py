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
from sheet_import import fill_in, preview_rows, read_workbook  # noqa: E402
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
            (4, "Not Coloured", None, None, "Zaheerabad", 1, None, None, 50, "Plot C", False)]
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


def test_every_farmer_is_read_whatever_the_colour():
    """Colours are for the people who test, never for the application (user, 19 Dec 2026)."""
    plots = read_workbook(workbook(), today=date(2026, 12, 17))
    assert [p["sl_no"] for p in plots] == [1, 2, 3, 4]                    # 4 has no colour
    one, b1, b2, white = plots
    assert white["name"] == "Not Coloured" and white["sheet"] == "Plot C" and white["variety"] == "Simbha"
    assert one["phone"] == "9876500001" and one["language"] == "kn" and one["sheet"] == "Plot A"
    assert one["variety"] == "Simbha" and one["planted"] == "2026-12-02" and "pH" not in one["soil"] and "Ph 7.8" in one["soil"]
    assert [s["what"] for s in one["steps"]] == ["1st Spray"]
    assert (b1["plot"], b2["plot"]) == ("190/8", "190/7") and b1["plots_of_farmer"] == b2["plots_of_farmer"] == 2
    assert b1["language"] == "te" and b2["sheet"] == "Plot B2"


def test_a_farmer_without_a_link_never_gets_the_sheet_of_another():
    wb = openpyxl.Workbook()
    ix = wb.active
    ix.title = "INDEX"
    ix.append(["Sl No.", "Farmer Name", "Village", "Phone No."])
    ix.append([1, "Asha Reddy", "Hokrana B", None])                       # no link, and shares a word with the sheet of 2
    ix.append([2, "Bala Reddy", "Hokrana B", None])
    ix.append([3, None, None, None])                                      # an empty numbered row
    ix.cell(3, 2).hyperlink = Hyperlink(ref="B3", location="'Bala Reddy Hokrana'!A1")
    wb.create_sheet("Bala Reddy Hokrana").append(["x"])
    buf = io.BytesIO()
    wb.save(buf)
    assert [(p["name"], p["sheet"]) for p in read_workbook(buf.getvalue())] == [("Asha Reddy", ""), ("Bala Reddy", "Bala Reddy Hokrana")]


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
    assert out["added"] == 4 and out["updated"] == 0
    rec = a.farmer(out["farmer_ids"][1])
    assert rec["name"] == "Test Farmer Two" and rec["language"] == "te" and not rec["is_demo"]
    assert rec["crop_cycle"]["crop"] == "Watermelon" and rec["crop_cycle"]["variety"] == "Simbha"
    assert rec["team"]["agronomist"] == "Chetan Dabke"
    listed = {f["farmer_id"]: f for f in a.summaries()}
    assert listed[out["farmer_ids"][1]]["plot"] == "190/8" and listed[out["farmer_ids"][2]]["plot"] == "190/7"
    again = a.import_plots(plots, agronomist="Chetan Dabke")
    assert again["added"] == 0 and again["updated"] == 4 and again["farmer_ids"] == out["farmer_ids"]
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


def test_a_phone_number_found_later_stays_and_makes_no_second_farmer(tmp_path):
    """Most rows of the real sheet have no phone number yet (19 Dec 2026)."""
    a = app(tmp_path)
    plots = read_workbook(workbook(), rows=[4], today=date(2026, 12, 17))
    [fid] = a.import_plots(plots)["farmer_ids"]
    a.set_phone(fid, "9876500009")
    phone = lambda: a._one("SELECT phone FROM farmers WHERE farmer_id=?", (fid,))["phone"]
    typed = phone()
    assert typed and a.import_plots(plots)["updated"] == 1 and phone() == typed       # the sheet has none: kept
    plots[0]["phone"] = "9876500010"
    out = a.import_plots(plots)                                                       # now the sheet has one
    assert (out["added"], out["farmer_ids"]) == (0, [fid]) and phone().endswith("9876500010")
    assert a.import_plots(plots)["added"] == 0
    a.close()


def gaps_book(rows) -> bytes:
    wb = openpyxl.Workbook()
    ix = wb.active
    ix.title = "INDEX"
    ix.append(["Sl No.", "Farmer Name", "Village", "Phone No.", "Language"])
    for r in rows:
        ix.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


GAPS = [[1, "Asha", "Hokrana B", 9876500021, "Kannada"], [2, None, "Hokrana B", 9876500022, "Telugu"],
        [3, "Bala", None, None, None], [4, None, "Hokrana B", None, "Hindi"], [5, None, "Hokrana B", None, "Hindi"],
        [6, "Chitra", "Hokrana B", 12345, "Kannada"], [7, None, None, None, None]]


def test_missing_details_are_flagged_on_the_row_and_still_read():
    plots = read_workbook(gaps_book(GAPS))
    assert [(p["sl_no"], p["missing"]) for p in plots] == [                # 7 is only a number: no farmer there
        (1, []), (2, ["name"]), (3, ["phone", "language", "village"]), (4, ["name", "phone"]), (5, ["name", "phone"]), (6, ["phone"])]
    assert "not a valid mobile" in plots[5]["problems"][0] and [p["plots_of_farmer"] for p in plots] == [1] * 6
    assert preview_rows(plots)[1]["missing"] == ["name"]


def test_the_flags_stay_on_the_farmer_until_the_details_are_added(tmp_path):
    a = app(tmp_path)
    book = gaps_book(GAPS)
    ids = a.import_plots(read_workbook(book))["farmer_ids"]
    flags = lambda: {f["farmer_id"]: f["missing"] for f in a.summaries() if f["farmer_id"] in ids}
    assert [flags()[i] for i in ids] == [[], ["name"], ["phone", "language", "village"], ["name", "phone"], ["name", "phone"], ["phone"]]
    assert a.farmer(ids[2])["missing"] == ["phone", "language", "village"] and a._record(ids[2])["language"] == "kn"
    a.update_farmer(ids[2], {"farmers.language": "", "farmers.village": "Rampur"})      # the form with the language still not set
    assert flags()[ids[2]] == ["phone", "language"]
    a.update_farmer(ids[2], {"farmers.language": "te"})
    a.set_phone(ids[2], "9876500023")
    a.update_farmer(ids[3], {"farmers.name": "Devi"})
    assert flags()[ids[2]] == [] and flags()[ids[3]] == ["phone"]
    again = a.import_plots(read_workbook(book))                                         # the same sheet: nothing typed is lost
    assert again["added"] == 0 and flags()[ids[2]] == [] and flags()[ids[3]] == ["phone"]
    rec = a._record(ids[2])
    assert (rec["language"], rec["location"]["village"], a._record(ids[3])["name"]) == ("te", "Rampur", "Devi")
    filled = [list(r) for r in GAPS]
    filled[4] = [5, "Esha", "Hokrana B", 9876500025, "Hindi"]                           # name and number added in the sheet
    out = a.import_plots(read_workbook(gaps_book(filled)))
    assert out["added"] == 0 and a._record(ids[4])["name"] == "Esha" and flags()[ids[4]] == []
    assert all(f["missing"] == [] for f in a.summaries() if not f["added"])             # test farmers are never flagged
    a.close()


def test_missing_details_typed_before_importing(tmp_path):
    """(user, 19 Dec 2026) Only what the sheet lacks is taken, and the same sheet again makes no second farmer."""
    book = gaps_book(GAPS)
    shown = {p["sl_no"]: p["row"] for p in preview_rows(read_workbook(book))}
    typed = {str(shown[1]): {"phone": "9999999999", "name": "Other"},                    # the sheet has these: not touched
             str(shown[2]): {"name": " Devi "}, str(shown[4]): {"name": "Esha"},         # 4: only one of the two
             str(shown[3]): {"phone": "+91 98765 00023", "language": "te", "village": "Rampur"}, "999": {"name": "Nobody"}}
    a = app(tmp_path)
    ids = a.import_plots(fill_in(read_workbook(book), typed))["farmer_ids"]
    flags = {f["farmer_id"]: f["missing"] for f in a.summaries()}
    assert [flags[i] for i in ids] == [[], [], [], ["phone"], ["name", "phone"], ["phone"]]
    one, three = a._record(ids[0]), a._record(ids[2])
    assert (one["name"], one["_phone"][-10:]) == ("Asha", "9876500021")
    assert (three["_phone"][-10:], three["language"], three["location"]["village"]) == ("9876500023", "te", "Rampur")
    again = a.import_plots(read_workbook(book))                                          # the sheet itself still has the gaps
    assert again["added"] == 0 and again["farmer_ids"] == ids
    assert a._record(ids[2])["_phone"][-10:] == "9876500023" and a._record(ids[1])["name"] == "Devi"
    a.close()


def test_a_wrong_number_typed_stops_the_import_and_names_the_row():
    plots = read_workbook(gaps_book(GAPS))
    with pytest.raises(ValueError, match=r"Sl No\. 3 \(Bala\): the phone number"):
        fill_in(plots, {str(plots[2]["row"]): {"phone": "12345"}})
    with pytest.raises(ValueError, match="Kannada, Telugu"):
        fill_in(read_workbook(gaps_book(GAPS)), {str(plots[2]["row"]): {"language": "French"}})


# ---- the same sheet again, changed in between (user, 19 Dec 2026): no farmer twice, and no plot mixed up -------------------------
def season(rows) -> bytes:
    """rows: (sl, name, survey, hissa, village, phone, tab, planted)"""
    wb = openpyxl.Workbook()
    ix = wb.active
    ix.title = "INDEX"
    ix.append(["Sl No.", "Farmer Name", "Survey No", "Hissa No", "Village", "Phone No.", "Language"])
    for sl, name, sy, hi, vil, ph, tab, planted in rows:
        ix.append([sl, name, sy, hi, vil, ph, "Telugu"])
        if tab:
            ix.cell(ix.max_row, 2).hyperlink = Hyperlink(ref=f"B{ix.max_row}", location=f"'{tab}'!A1")
            ws = wb.create_sheet(tab)
            for r in (["x"], ["y"], ["Watermelon"], ["Variety", "Simbha"], [planted and datetime.fromisoformat(planted)]):
                ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


BEFORE = [(1, "Asha", None, None, "Hokrana B", 9876500031, "Asha", "2026-12-01"), (2, "Ravi", None, None, "Zaheerabad", None, "Ravi Z", "2026-11-21"),
          (3, "Krishna", None, None, "Zaheerabad", None, "Krishna R", "2026-11-20"), (4, "Channa", "190", 8, "Mandaknalli", None, "Channa 1", "2026-11-06"),
          (5, "Channa", "190", 7, "Mandaknalli", None, "Channa 2", "2026-11-07"), (6, "Bhima", None, None, "Katak", 9876500032, None, None)]


def ids_by(a, out, rows):
    return {r[6] or r[1]: fid for r, fid in zip(rows, out["farmer_ids"])}


@pytest.mark.parametrize("old_build", [False, True])
def test_a_row_put_in_the_middle_makes_one_new_farmer_only(tmp_path, old_build):
    a = app(tmp_path)
    first = a.import_plots(read_workbook(season(BEFORE)))
    was = ids_by(a, first, BEFORE)
    if old_build:                                        # farmers imported before this change were told by their Sl No.
        for r, fid in zip(BEFORE, first["farmer_ids"]):
            who, plot = r[5] or r[1].lower(), f"{r[2]}/{r[3]}" if r[2] else r[0]
            a._upsert("farmers", {"farmer_id": fid, "source_id": f"xl:{who}:{plot}"})
    after = [BEFORE[0], BEFORE[1], (3, "Ravi", None, None, "Zaheerabad", None, "Ravi Z 2", "2026-12-05"),
             *[(r[0] + 1, *r[1:]) for r in BEFORE[2:]]]
    out = a.import_plots(read_workbook(season(after)))
    assert (out["added"], out["updated"]) == (1, 6)
    now = ids_by(a, out, after)
    assert {k: v for k, v in now.items() if k != "Ravi Z 2"} == was                  # everybody kept their own record
    again = a.import_plots(read_workbook(season(after)))
    assert again["added"] == 0 and again["farmer_ids"] == out["farmer_ids"]
    a.close()


def test_rows_in_another_order_with_tabs_renamed_and_details_corrected(tmp_path):
    a = app(tmp_path)
    was = ids_by(a, a.import_plots(read_workbook(season(BEFORE))), BEFORE)
    after = [(1, "Channa", "190", 7, "Mandaknalli", 9876500033, "Channa 2nd Plot", "2026-11-07"),       # a phone, and the tab renamed
             (2, "Krishna Rao", None, None, "Zaheerabad", None, "Krishna R", "2026-11-20"),             # the name written in full
             (3, "Asha", None, None, "Hokrana B", 9876500039, "Asha", "2026-12-01"),                    # the phone corrected
             (4, "Ravi", "12", 1, "Zaheerabad", None, "Ravi Z", "2026-11-22"),                          # a survey number now, the date corrected
             (5, "Channa", "190", 8, "Mandaknalli", 9876500033, "Channa 1st Plot", "2026-11-06"),
             (6, "Bhima", None, None, "Katak", 9876500032, "Bhima K", "2026-12-10")]                    # a tab now
    out = a.import_plots(read_workbook(season(after)))
    assert out["added"] == 0
    assert out["farmer_ids"] == [was["Channa 2"], was["Krishna R"], was["Asha"], was["Ravi Z"], was["Channa 1"], was["Bhima"]]
    a.close()


def test_somebody_else_with_the_same_name_is_a_new_farmer(tmp_path):
    a = app(tmp_path)
    a.import_plots(read_workbook(season(BEFORE)))
    other = [(1, "Asha", None, None, "Rampur", None, "Asha R", "2026-12-01"),                           # another village
             (2, "Bhima", None, None, "Katak", 9876500044, None, None)]                                 # another phone, nothing else the same
    assert a.import_plots(read_workbook(season(other)))["added"] == 2
    a.close()


def test_one_row_chosen_by_its_number_is_matched_with_the_whole_sheet_in_mind(tmp_path):
    import base64
    from server import route_post
    a = app(tmp_path)
    a.import_plots(read_workbook(season(BEFORE)))
    after = [BEFORE[0], BEFORE[1], (3, "Ravi", None, None, "Zaheerabad", None, "Ravi Z 2", None)]
    body = {"file": base64.b64encode(season(after)).decode(), "rows": "3"}
    h = {"X-Mock-Role": "admin"}
    assert [p["known"] for p in route_post(a, "/api/import/preview", body, "", h)[1]["plots"]] == [False]
    assert route_post(a, "/api/import", body, "", h)[1]["added"] == 1                                   # not written over the first plot
    assert all(p["known"] for p in route_post(a, "/api/import/preview", {**body, "rows": ""}, "", h)[1]["plots"])
    a.close()


def test_importing_again_never_starts_calls_that_were_stopped(tmp_path):
    a = app(tmp_path)
    ids = a.import_plots(read_workbook(season(BEFORE)))["farmer_ids"]
    a.update_farmer(ids[0], {"farmers.active": False})
    a.import_plots(read_workbook(season(BEFORE)))
    assert a._record(ids[0])["active"] is False and a._record(ids[1])["active"] is True
    a.close()
