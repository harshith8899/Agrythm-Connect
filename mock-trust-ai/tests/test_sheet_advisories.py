"""The product tables in the agronomist's Google Sheet (user, 23 Dec 2026): read without prices, compared with his script, and made
a draft only when nothing is wrong. Nobody is called."""
import io
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")
from openpyxl.comments import Comment  # noqa: E402

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T), str(HERE_T.parents[1]), str(HERE_T.parent)]
from server import route_get, route_post  # noqa: E402
from sheet_advisories import advisories_in, script_check, tidy_dose  # noqa: E402
from sheet_import import read_workbook  # noqa: E402
from sheet_notes import visits_in  # noqa: E402
from test_mcp_server import call, sc, wire  # noqa: E402
from test_sheet_notes import ADMIN, book, ready  # noqa: E402

DAY = datetime(2026, 12, 19)
HEAD = ["1 Barrel 200 lts", "Application Method", "Brand", "Technical / Trade name", "Dosage", "Total Qty (pcs)", "Amount", "Total", "Billing"]
SCRIPT = ("English\nHello Asha.\n1. Farm Root Triplex, 10 ml per litre, that is 2 litres per barrel of 200 litres.\n"
          "2. Farm Root Bacillus, 8.5 ml per litre.\n3. Barrix Silicon wetter, 0.25 ml per litre.\nಧನ್ಯವಾದಗಳು")


def sheet(script=SCRIPT, dose="10ml / ltr", rows=None):
    """Asha's tab with an old table and a new one, as the agronomist writes them: the visit's rows are the table's own rows."""
    wb = openpyxl.load_workbook(io.BytesIO(book(datetime(2026, 12, 18))))
    ws = wb["Asha"]
    ws.append([])
    ws.append(["2nd Advisory", *HEAD])
    ws.append(["Field observation", datetime(2026, 12, 9), "Foliar Spray", "Dhanuka", "Decide", "1gm / Ltr", 1, 800, 800])
    ws.append([])
    ws.append(["3rd Advisory", *HEAD])
    ws.append(["Agronomy observations", DAY, "Foliar Spray", "Farm Root", "Triplex", dose, 10, 4321, 43210])
    ws.cell(ws.max_row, 2).comment = Comment("1. Whiteflies seen.", "x")
    ws.append(["Farmer-call script", DAY, "Foliar Spray", "Farm Root", "Bacillus", "8.5ml /ltr", 2, 1500, 3000])
    ws.cell(ws.max_row, 2).comment = Comment(script, "x") if script else None
    ws.append([None, None, "Foliar Spray", "Barrix", "Silicon wetter", "0.25 ml / ltr", 1, 98765, 98765])
    for r in rows or []:
        ws.append(r)
    ws.append([None, None, None, None, None, None, 13, 55555, 55555, "YES"])
    ws.append([])
    ws.append(["Agronomy observations", DAY])
    ws.cell(ws.max_row, 2).comment = Comment("1. Whiteflies seen.\n2. Traps missing.", "x")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_the_newest_table_is_read_and_never_a_price():
    (a,) = advisories_in(sheet())
    assert (a["name"], a["title"], a["date"], a["problems"]) == ("Asha Patil", "3rd Advisory", "2026-12-19", [])
    assert [(s["technical"], s["product"], s["dose"], s.get("same_tank", False)) for s in a["steps"]] == [
        ("Triplex", "Farm Root", "10 ml per litre", False), ("Bacillus", "Farm Root", "8.5 ml per litre", True),
        ("Silicon wetter", "Barrix", "0.25 ml per litre", True)]
    assert a["script_check"] == "The script agrees with the table."
    assert not any(p in json.dumps(a) for p in ("4321", "1500", "3000", "98765", "55555"))


def test_a_visit_has_only_the_notes_not_the_products_beside_them():
    v = visits_in(sheet())[0]
    assert v["date"] == "2026-12-19" and v["observations"] == "1. Whiteflies seen.\n2. Traps missing."      # the same line once
    assert v["message"].startswith("English\nHello Asha.")                  # "Farmer-call script" is the message


@pytest.mark.parametrize("typed, said", [("10ml / ltr", "10 ml per litre"), ("1gm/ltr", "1 g per litre"), ("2kgs / acre", "2 kg per acre"),
                                         (10.0, "10"), ("500 g per barrel", "500 g per barrel"), ("2-3 ml / ltr", "2-3 ml / ltr")])
def test_a_dose_as_it_is_read_out(typed, said):
    assert tidy_dose(typed) == said


@pytest.mark.parametrize("change, problem", [
    (dict(script=SCRIPT.replace("8.5 ml", "10 ml")), "The script says 10 ml per l, the table says Farm Root Bacillus: 8.5 ml per litre."),
    (dict(script=SCRIPT.replace("2 litres per barrel", "3 litres per barrel")), "The script says 3 l per barrel"),
    (dict(script=SCRIPT.replace("3. Barrix Silicon wetter, 0.25 ml per litre.\n", "")), "Barrix Silicon wetter is in the table but not in the script."),
    (dict(dose=None), "Farm Root Triplex has no dose."), (dict(dose=10.0), "has only the number 10 as its dose"),
    (dict(rows=[[None, None, "Foliar Spray", None, None, "2 ml / ltr"]]), "has no product name")])
def test_what_is_wrong_is_said(change, problem):
    assert any(problem in p for p in advisories_in(sheet(**change))[0]["problems"])


def test_a_script_without_products_does_not_stop_the_advisory():
    for script in ("Hello Asha. Your advisory is being prepared.", "", "Asha: apply the Bacillus as advised, on your 5 acres.",
                   "1. Plants are 43 days old.\n2. Put Triplex as per the schedule.\nಧನ್ಯವಾದಗಳು"):
        (a,) = advisories_in(sheet(script=script))
        assert a["problems"] == [] and "made from the table" in a["script_check"]
    row = [{"technical": "Triplex", "product": "Farm Root", "dose": "10 ml per litre"}]
    assert "gives no doses" in script_check("ನಮಸ್ಕಾರ", row)[1]
    for amount in ("ಪ್ರತಿ ಲೀಟರ್‌ಗೆ 10 ಮಿ.ಲೀ", "లీటరుకు 10 మి.లీ", "प्रति लीटर 10 मिली"):
        assert "Read them yourself" in script_check(amount, row)[1]


def test_the_visit_says_whether_its_message_has_product_doses(tmp_path):
    for script, has in ((SCRIPT, True), ("Hello Asha. Your crop is 43 days old. Continue 19-19-19.", False)):
        folder = tmp_path / str(has)
        folder.mkdir()
        a = ready(folder, sheet(script=script))
        a.import_plots(read_workbook(sheet()))
        v = route_get(a, "/api/field-notes", "date=2026-12-19", ADMIN, {})[1]["visits"][0]
        assert v["message_has_product_doses"] is has
        a.close()


def test_the_chat_makes_a_draft_from_the_sheet_after_a_yes(tmp_path):
    a = ready(tmp_path, sheet())
    f = wire(a)
    assert "import the sheet first" in sc(call(f, "draft_sheet_advisory", farmer="asha"))["problems"][0]
    fid = a.import_plots(read_workbook(sheet()))["farmer_ids"][0]
    got = sc(call(f, "read_sheet_advisories"))
    assert got["count"] == 1 and got["advisories"][0]["farmer_id"] == fid and got["advisories"][0]["status"] == "new"
    asked = sc(call(f, "draft_sheet_advisory", farmer="asha"))
    assert "Farm Root Triplex, 10 ml per litre" in json.dumps(asked) and not (a._record(fid)["prescription"] or {}).get("items")
    saved = sc(call(f, "draft_sheet_advisory", farmer="asha", confirmed=True))
    assert saved["saved"] and a._record(fid)["prescription"]["status"] == "draft" and len(a._record(fid)["prescription"]["items"]) == 3
    assert not a.farmer(fid)["events"]                                    # nobody is called
    again = sc(call(f, "draft_sheet_advisory", farmer="asha", confirmed=True))
    assert again["saved"] is False and again["status"] == "draft"
    a.close()


def test_a_difference_or_a_passed_date_stops_the_draft(tmp_path):
    a = ready(tmp_path, sheet(script=SCRIPT.replace("8.5 ml", "10 ml")))
    fid = a.import_plots(read_workbook(sheet()))["farmer_ids"][0]
    f = wire(a)
    out = sc(call(f, "draft_sheet_advisory", farmer="asha", confirmed=True))
    assert "8.5 ml per litre" in out["problems"][0] and not (a._record(fid)["prescription"] or {}).get("items")
    assert route_get(a, "/api/sheet-advisories", "", {"X-Mock-Role": "fpo", "X-Mock-Actor": "Basavaraj K"}, {})[0] == 403
    assert route_get(a, "/api/sheet-advisories", "", ADMIN, {})[0] == 200
    a.close()


def test_the_day_it_was_advised_for_is_said_and_a_passed_day_stops_it(tmp_path):
    """Some tabs have one more column: Recmd application date."""
    def with_day(day):
        wb = openpyxl.load_workbook(io.BytesIO(book(datetime(2026, 12, 18))))
        ws = wb["Asha"]
        ws.append([])
        ws.append(["3rd Advisory", "1 Barrel 200 lts", "Recmd application date", *HEAD[1:5], "Unit Packing", "Amount"])
        ws.append(["Agronomy observations", DAY, day, "Drip Application", "Econema", "EPN HI", "2kgs / acre", "1 Ltr", 650])
        ws.append(["Farmer-call script", DAY])
        ws.cell(ws.max_row, 2).comment = Comment("Asha: EPN HI of Econema, 3 kg per acre.", "x")
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    a = ready(tmp_path, with_day(datetime(2026, 12, 20)))
    a.import_plots(read_workbook(book()))
    get = lambda: route_get(a, "/api/sheet-advisories", "", ADMIN, {})[1]["advisories"][0]          # noqa: E731
    got = get()
    assert got["steps"] == [{"technical": "EPN HI", "product": "Econema", "dose": "2 kg per acre", "method": "Drip Application",
                             "timing": "on 20 December 2026"}]
    assert len(got["problems"]) == 1 and "3 kg per acre" in got["problems"][0]      # the script under the short table is read too
    a.sheet.data = with_day(datetime(2026, 12, 16))
    late = get()
    assert "has passed" in late["problems"][-1] and "has passed" in late["alerts"][-1]
    assert a.trigger_sheet([], [late["farmer_id"]])["called"] == []
    assert len(a.trigger_sheet([], [late["farmer_id"]], "Kavya Hegde", alerts={late["farmer_id"]: late["alerts"]})["called"]) == 1      # called anyway (24 Dec 2026)
    a.close()


# ---- 'Call all' (user, 23 Dec 2026) ----------------------------------------------------------------------------------------
def test_call_all_approves_and_sends_the_ready_ones_after_one_yes(tmp_path):
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    post = lambda path, body, who=ADMIN: route_post(a, path, body, headers=who)                     # noqa: E731
    assert "confirm the list" in post("/api/sheet-advisories/call", {"farmer_ids": [fid]})[1]["error"]
    assert post("/api/sheet-advisories/call", {"farmer_ids": [fid], "confirmed": True}, {"X-Mock-Role": "fpo", "X-Mock-Actor": "Basavaraj K"})[0] == 403
    assert not (a._record(fid)["prescription"] or {}).get("items")
    code, out = post("/api/sheet-advisories/call", {"farmer_ids": [fid, "TA-F999"], "confirmed": True})
    assert code == 200 and [c["farmer_id"] for c in out["called"]] == [fid] and out["left_out"][0]["farmer_id"] == "TA-F999"
    rx = a._record(fid)["prescription"]
    sent = [e for e in a._logged("mock_trust_ai_events", fid) if e["type"] == "prescription_approved"]
    assert rx["status"] == "approved" and len(rx["items"]) == 3 and len(sent) == 1 and sent[0]["call_at"] == out["call_at"]
    again = post("/api/sheet-advisories/call", {"farmer_ids": [fid], "confirmed": True})[1]
    assert again["called"] == [] and "Already approved" in again["left_out"][0]["why"]
    a.close()


def test_call_all_leaves_out_what_the_sheet_has_wrong_and_reads_a_file_too(tmp_path):
    import base64
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    body = {"file": base64.b64encode(sheet(dose=None)).decode(), "farmer_ids": [fid], "confirmed": True}
    assert route_post(a, "/api/sheet-advisories", body, headers=ADMIN)[1]["advisories"][0]["why_not"] == "The sheet needs a correction."
    out = route_post(a, "/api/sheet-advisories/call", body, headers=ADMIN)[1]
    assert out["called"] == [] and "has no dose" in out["left_out"][0]["why"] and not a._logged("mock_trust_ai_events", fid)
    a.save_advisory(fid, [{"product": "Demo Oil", "dose": "2 ml per litre"}], "")
    assert route_get(a, "/api/sheet-advisories", "", ADMIN, {})[1]["advisories"][0]["replaces_draft"] is True
    a.close()


def test_the_chat_lists_first_and_calls_only_the_farmers_it_listed(tmp_path):
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    f = wire(a)
    asked = sc(call(f, "call_sheet_advisories", confirmed=True))              # a yes without the list is no yes
    assert asked["status"] == "needs_confirmation" and asked["call_again_with"]["farmer_ids"] == fid
    assert not a._logged("mock_trust_ai_events", fid)
    done = sc(call(f, "call_sheet_advisories", farmer_ids=fid, confirmed=True))
    assert [c["farmer_id"] for c in done["called"]] == [fid]
    a.close()


def test_the_farmers_can_be_imported_from_the_live_sheet(tmp_path):
    a = ready(tmp_path, sheet())
    assert route_post(a, "/api/import/preview", {"from_sheet": True}, headers=ADMIN)[1]["plots"]
    a.close()


# ---- a product without a dose is said as the script says it (user, 23 Dec 2026) ------------------------------------------------
VISIT_SCRIPT = ("Hello Asha. Two points.\nFirst, apply nineteen-all (19:19:19) and calcium nitrate as per the advised schedule.\n"
                "Second, install fruit-fly traps and sticky traps.\nThank you.")


def row(name, dose=None, method="Fertigation in drip"):
    return [None, None, method, "Demo Co", name, dose, 5, 777, 3885]


def test_a_product_without_a_dose_is_said_in_the_words_of_the_script():
    (a,) = advisories_in(sheet(VISIT_SCRIPT, rows=[row("19;19;19 25Kg"), row("Calcium 25Kg"), row("Fruit fly Traps", 10, "Installations"),
                                                   row("Sticky traps", None, "Install")]))
    assert a["problems"] == [] and a["not_said"] == []
    assert [(s["technical"], s["dose"]) for s in a["steps"][3:]] == [
        ("19;19;19", "as per the advised schedule"), ("Calcium", "as per the advised schedule"),      # the pack size is not heard as a dose
        ("Fruit fly Traps", "in the field"), ("Sticky traps", "in the field")]
    assert any("the table has 10" in n for n in a["notes"])


def test_a_product_with_no_dose_that_the_script_does_not_name_is_left_out_and_shown():
    (a,) = advisories_in(sheet(VISIT_SCRIPT, rows=[row("Calcium 25Kg"), row("Boron 500Gm")]))
    assert a["not_said"] == ["Demo Co Boron"] and "Boron" not in json.dumps(a["steps"]) and not a["problems"]


def test_a_spray_without_a_dose_still_stops_when_the_script_only_names_it():
    (a,) = advisories_in(sheet("Hello Asha. Spray Triplex today.", dose=None))
    assert a["problems"] == ["Farm Root Triplex has no dose."]


def test_each_farmer_hears_the_unit_of_his_own_table():
    doses = [next(s["dose"] for s in advisories_in(sheet(None, rows=[row("Silwet", d, "Drip")]))[0]["steps"] if s["technical"] == "Silwet")
             for d in ("0.25 gm / ltr", "0.25 ml / ltr")]
    assert doses == ["0.25 g per litre", "0.25 ml per litre"]


# ---- Fetch and Trigger (user, 23 Dec 2026) -----------------------------------------------------------------------------------
def test_one_fetch_opens_the_workbook_once_and_lets_it_go(tmp_path, monkeypatch):
    """It was opened six times for one Fetch: 26 seconds on the server (24 Dec 2026)."""
    a = ready(tmp_path, sheet())
    same, changed = sheet(), sheet(dose="12ml / ltr")
    a.import_plots(read_workbook(sheet()), "Kavya Hegde")
    before = {"visits": a.sheet_visits(a.sheet.download()), **a.sheet_advisories(a.sheet.download())}
    opened, load = [], openpyxl.load_workbook
    monkeypatch.setattr(openpyxl, "load_workbook", lambda *x, **k: opened.append(1) or load(*x, **k))
    assert a.fetch_sheet() == before and len(opened) == 1
    a.sheet = type(a.sheet)(changed)                 # changed in the sheet: the next Fetch shows it
    assert "12 ml per litre" in json.dumps(a.fetch_sheet()) and len(opened) == 2
    a.sheet = type(a.sheet)(b"not a workbook")
    with pytest.raises(ValueError):
        a.fetch_sheet()
    a.sheet = type(a.sheet)(same)
    assert a.fetch_sheet() == before and len(opened) == 3             # let go after an error too
    a.close()


def test_fetch_shows_observations_and_advisories_and_saves_nothing(tmp_path):
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    code, got = route_post(a, "/api/sheet/fetch", {}, headers=ADMIN)
    asha = next(v for v in got["visits"] if v["farmer_id"] == fid)
    assert code == 200 and asha["date"] == "2026-12-19" and "Whiteflies" in asha["observations"] and asha["why_not"] == ""
    assert [x["farmer_id"] for x in got["advisories"]] == [fid]
    assert "4321" not in json.dumps(got) and not a._logged("mock_trust_ai_events", fid)
    assert len({v["tab"] for v in got["visits"]}) == len(got["visits"])          # only the newest visit of a plot
    a.close()


def test_trigger_sends_both_for_the_same_moment_only_after_the_yes(tmp_path):
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    body = {"visits": [fid], "advisories": [fid], "real": a._calls_simulated() is False}
    post = lambda more, who=ADMIN: route_post(a, "/api/sheet/trigger", {**body, **more}, headers=who)      # noqa: E731
    assert post({})[0] == 400 and post({"confirmed": True}, {"X-Mock-Role": "fpo", "X-Mock-Actor": "Basavaraj K"})[0] == 403
    assert not a._logged("mock_trust_ai_events", fid)
    assert "switched between" in post({"confirmed": True, "real": not body["real"]})[1]["error"] and not a._logged("mock_trust_ai_events", fid)
    out = post({"confirmed": True, "visits": [fid, "TA-F999"]})[1]
    assert [c["what"] for c in out["called"]] == ["observations", "advisory"] and out["left_out"][0]["farmer_id"] == "TA-F999"
    sent = {e["type"]: e for e in a._logged("mock_trust_ai_events", fid)}
    assert sent["visit_completed"]["call_at"] == sent["prescription_approved"]["call_at"] == out["call_at"]
    assert [v["visited_on"] for v in a._rows("SELECT visited_on FROM visits WHERE farmer_id=? AND status='done'", (fid,))] == ["2026-12-19"]
    again = post({"confirmed": True})[1]                                          # pressed again: nobody is called twice
    assert again["called"] == [] and "Already" in again["left_out"][0]["why"] and "Already" in again["left_out"][1]["why"]
    assert "at least one" in post({"visits": [], "advisories": [], "confirmed": True})[1]["error"]
    a.close()


def test_after_the_calling_hours_the_answer_says_when_the_phones_ring(tmp_path):
    class Switch:                                             # real calls, and the calling hours are over
        def status(self):
            return {"real": True}

        def rings_at(self, at):
            return (at + timedelta(days=1)).replace(hour=8, minute=0, second=0)
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    a.set_phone(fid, "9876543210")
    a.demo_mode = Switch()
    out = a.trigger_sheet([fid], [])
    assert out["called"] and out["waits_until"][11:16] == "08:00" and out["waits_until"][:10] > out["call_at"][:10]
    assert a.trigger_sheet([fid], [])["waits_until"] == ""     # nobody was sent
    a.close()


def test_a_new_one_is_a_recommendation_unless_the_box_is_not_ticked(tmp_path):
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    steps, rx = [{"product": "Neem oil", "dose": "2 ml per litre", "method": "Spray"}], lambda: a._record(fid)["prescription"]
    save = lambda **b: route_post(a, f"/api/farmers/{fid}/advisory/save", {"items": steps, **b}, headers=ADMIN)[1]      # noqa: E731
    first = save()
    assert first["recommendation"] is True and save()["version"] == first["version"]
    no = save(recommendation=False)
    assert no["recommendation"] is False and no["version"] == first["version"] + 1 and save()["recommendation"] is False
    assert save(kind="custom", notes="Harvest now.", recommendation=True)["recommendation"] is False
    body = {"visits": [], "advisories": [fid], "real": a._calls_simulated() is False, "confirmed": True}
    assert route_post(a, "/api/sheet/trigger", {**body, "recommendation": False}, headers=ADMIN)[1]["called"]
    assert rx()["status"] == "approved" and rx()["recommendation"] is False
    a.close()


# ---- the spoken script (user, 24 Dec 2026): written, read, then approved ------------------------------------------------------
def spoken(items, notes="", language="en"):
    from weathercall import product_script as ps
    return ps.write(items, notes, language=language, env={"GEMINI_API_KEY": "k"}, opener=None)      # names and amounts: nothing is asked


def with_scripts(tmp_path, data=None):
    a = ready(tmp_path, data or sheet())
    a.script_fn, fid = spoken, a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    a._exec("UPDATE farmers SET language='en' WHERE farmer_id=?", (fid,))
    return a, fid


OIL = [{"product": "Demo Oil", "dose": "2 ml per litre"}]


def test_a_recommendation_is_not_approved_before_its_script_was_written(tmp_path):
    a, fid = with_scripts(tmp_path)
    a.save_advisory(fid, OIL, "")
    with pytest.raises(ValueError, match="not written yet"):
        a.approve_advisory(fid, "Kavya Hegde")
    code, got = route_post(a, f"/api/farmers/{fid}/advisory/script", {"items": OIL}, headers=ADMIN)
    assert code == 200 and got["needed"] and "2 millilitres" in got["spoken"]
    a.save_advisory(fid, OIL, "", spoken=got["spoken"].replace("2 millilitres", "3 millilitres"))
    with pytest.raises(ValueError, match="does not match the product table"):
        a.approve_advisory(fid, "Kavya Hegde")
    assert not a._logged("mock_trust_ai_events", fid)
    a.save_advisory(fid, OIL, "", spoken=got["spoken"])
    assert a.approve_advisory(fid, "Kavya Hegde")["status"] == "approved"
    a.close()


def test_a_script_goes_when_the_products_change_and_stays_when_nothing_does(tmp_path):
    a, fid = with_scripts(tmp_path)
    kept = a.save_advisory(fid, OIL, "", spoken=spoken(OIL))
    assert a.save_advisory(fid, OIL, "")["version"] == kept["version"] and a._record(fid)["prescription"]["spoken"]
    assert a.save_advisory(fid, [{**OIL[0], "dose": "3 ml per litre"}], "", spoken=spoken(OIL))["spoken"] == ""
    a.save_advisory(fid, OIL, "", spoken=spoken(OIL))
    assert a.save_advisory(fid, OIL, "", recommendation=False)["spoken"] == ""        # the longer call is told from the table
    assert a.approve_advisory(fid, "Kavya Hegde")["status"] == "approved"
    a.close()


def test_without_gemini_a_recommendation_is_told_from_the_table_as_before(tmp_path):
    a, fid = with_scripts(tmp_path)
    a.script_fn = None
    a.save_advisory(fid, OIL, "")
    assert route_post(a, f"/api/farmers/{fid}/advisory/script", {"items": OIL}, headers=ADMIN)[1]["needed"] is False
    assert a.approve_advisory(fid, "Kavya Hegde")["status"] == "approved"
    a.close()


def test_trigger_calls_with_the_script_that_was_read_on_the_page(tmp_path):
    a, fid = with_scripts(tmp_path)
    steps = a.sheet_advisories()["advisories"][0]["steps"]
    left = a.trigger_sheet([], [fid])["left_out"]
    assert "not written yet" in left[0]["why"]                              # nobody has read it: nobody is called
    read = spoken(steps).replace("in this order. ", "in this order. Slowly. ")
    assert a.trigger_sheet([], [fid], scripts={fid: read.replace("8.5 ", "85 ")})["called"] == []
    assert len(a.trigger_sheet([], [fid], scripts={fid: read})["called"]) == 1
    assert a._record(fid)["prescription"]["spoken"] == read
    a.close()


def test_the_chat_shows_the_script_before_the_yes(tmp_path):
    a, fid = with_scripts(tmp_path)
    f = wire(a)
    asked = sc(call(f, "call_sheet_advisories"))
    assert "millilitres" in asked["advisories"][0]["he_hears"]
    assert len(sc(call(f, "call_sheet_advisories", farmer_ids=fid, confirmed=True))["called"]) == 1
    a.save_advisory(fid, OIL, "")
    assert "2 millilitres" in json.dumps(sc(call(f, "approve_advisory", farmer=fid)))
    assert a._record(fid)["prescription"]["spoken"] == spoken(OIL)
    assert "approved" in json.dumps(sc(call(f, "approve_advisory", farmer=fid, confirmed=True)))
    a.close()


# ---- an alert is shown and does not stop the call when the admin calls anyway (user, 24 Dec 2026) ------------------------------
def test_an_alert_can_be_overridden_and_no_dose_is_made_up(tmp_path):
    from weathercall.products import DOSE_LATER
    a = ready(tmp_path, sheet(dose=None))
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    post = lambda **b: route_post(a, "/api/sheet/trigger", {"visits": [], "advisories": [fid], "confirmed": True,      # noqa: E731
                                                            "real": a._calls_simulated() is False, **b}, headers=ADMIN)[1]
    got = a.sheet_advisories()["advisories"][0]
    assert got["blocked"] == "" and any("has no dose" in x for x in got["alerts"]) and got["steps"][0]["dose"] == DOSE_LATER
    assert post()["called"] == [] and post(alerts={fid: []})["called"] == []                  # nobody has seen the alerts
    out = post(alerts={fid: got["alerts"][:1]})
    assert out["called"] == [] and "New since" in out["left_out"][0]["why"]
    assert not a._logged("mock_trust_ai_events", fid)
    assert len(post(alerts={fid: got["alerts"]})["called"]) == 1
    (sent,) = a._logged("mock_trust_ai_events", fid)
    assert sent["called_in_spite_of"] == got["alerts"] and sent["called_by"]
    assert a._record(fid)["prescription"]["items"][0]["dose"] == DOSE_LATER
    a.close()


def test_one_already_sent_can_be_called_again(tmp_path):
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    assert len(a.trigger_sheet([], [fid])["called"]) == 1
    first = a._record(fid)["prescription"]["version"]
    got = a.sheet_advisories()["advisories"][0]
    assert "Already approved" in got["alerts"][0] and a.trigger_sheet([], [fid])["called"] == []
    assert len(a.trigger_sheet([], [fid], alerts={fid: got["alerts"]})["called"]) == 1
    versions = [e["prescription_version"] for e in a._logged("mock_trust_ai_events", fid)]
    assert sorted(versions) == [first, first + 1] and a._record(fid)["prescription"]["status"] == "approved"      # Connect rings once per version
    a.close()


def test_a_farmer_who_is_not_here_stays_blocked(tmp_path):
    a = ready(tmp_path, sheet())
    got = a.sheet_advisories()["advisories"][0]
    assert got["farmer_id"] == "" and "import the sheet first" in got["blocked"]
    assert a.trigger_sheet([], ["TA-F999"], alerts={"TA-F999": ["x"]})["called"] == []
    a.close()
