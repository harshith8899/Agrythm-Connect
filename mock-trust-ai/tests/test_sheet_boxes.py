"""Fetch fills the farmers' own boxes, Trigger calls what is in them (user, 26 Dec 2026). Made-up farmers; nothing leaves the test."""
import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_sheet_advisories import ADMIN, ready, sheet  # noqa: E402
from server import route_get, route_post  # noqa: E402
from sheet_import import read_workbook  # noqa: E402
from weathercall import product_script as ps  # noqa: E402

AGRO = {"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"}
OTHER = {"X-Mock-Role": "agronomist", "X-Mock-Actor": "Somebody Else"}
FPO = {"X-Mock-Role": "fpo", "X-Mock-Actor": "Basavaraj K"}
MINE = [{"product": "Neem oil", "dose": "2 ml per litre", "method": "Spray"}]


@pytest.fixture
def got(tmp_path):
    a = ready(tmp_path, sheet())
    fid = a.import_plots(read_workbook(sheet()), "Kavya Hegde")["farmer_ids"][0]
    yield a, fid
    a.close()


def fetch(a, who=ADMIN, **body):
    code, out = route_post(a, "/api/sheet/fetch", body, headers=who)
    assert code == 200, out
    return out


def box(a, fid):
    return a.sheet_box(fid)["advisory"]


def items(a, fid):
    return [i.get("technical") or i["product"] for i in a._record(fid)["prescription"]["items"]]


def trigger(a, who=ADMIN, **body):
    return route_post(a, "/api/sheet/trigger", {"visits": [], "advisories": [], "confirmed": True, "real": a._calls_simulated() is False, **body}, headers=who)


def test_fetch_fills_the_box_with_a_named_draft_and_calls_nobody(got):
    a, fid = got
    out = fetch(a)
    row = next(f for f in out["farmers"] if f["farmer_id"] == fid)
    assert row["advisory"]["label"] == "3rd Advisory, 19 December" and row["advisory"]["state"] == "ready"
    rx = a._record(fid)["prescription"]
    assert rx["status"] == "draft" and rx["recommendation"] is True and items(a, fid) == ["Triplex", "Bacillus", "Silicon wetter"]
    assert row["visit"]["label"] == "19 December" and row["visit"]["state"] == "ready" and "Traps missing" in a._record(fid)["draft_observation"]
    assert not a._logged("mock_trust_ai_events") and not a._visits(fid)
    assert "4321" not in json.dumps(out)                                     # no prices
    listed = next(f for f in a.summaries(role="admin") if f["farmer_id"] == fid)
    assert listed["sheet"] == {"label": "3rd Advisory, 19 December", "state": "ready"}
    assert a.farmer(fid, role="admin")["sheet"]["advisory"]["label"] == "3rd Advisory, 19 December"
    version = rx["version"]
    fetch(a)                                                                 # pressed again: nothing changes
    assert a._record(fid)["prescription"]["version"] == version and fid in [f["farmer_id"] for f in route_get(a, "/api/sheet/boxes", "", ADMIN, {})[1]["farmers"]]


def test_one_farmer_only_and_who_may_fetch(got):
    a, fid = got
    other = next(f for f in a.farmers if f != fid)
    assert fetch(a, farmer_id=other)["farmers"] == [] and a.sheet_box(fid) is None
    assert fetch(a, AGRO, farmer_id=fid)["farmers"][0]["farmer_id"] == fid
    out = fetch(a, OTHER)
    assert out["farmers"] == [] and out["not_here"] == []
    post = lambda who, path="/api/sheet/fetch", **b: route_post(a, path, b, headers=who)[0]      # noqa: E731
    assert post(OTHER, farmer_id=fid) == 403 and post(FPO) == 403 and post({"X-Mock-Role": "agronomist"}) == 403
    assert post(OTHER, "/api/sheet/take", farmer_id=fid) == 403 and post(FPO, "/api/sheet/take", farmer_id=fid) == 403
    assert route_get(a, "/api/sheet/boxes", "", FPO, {})[0] == 403 and trigger(a, AGRO, advisories=[fid])[0] == 403


def test_what_was_written_here_is_never_replaced_by_itself(got):
    a, fid = got
    a.save_advisory(fid, MINE, observation="Typed here.")
    fetch(a)
    assert items(a, fid) == ["Neem oil"] and a._record(fid)["draft_observation"] == "Typed here."
    s = a.sheet_box(fid)
    assert s["advisory"]["state"] == "waiting" and s["visit"]["state"] == "waiting"
    out = trigger(a, advisories=[fid], visits=[fid])[1]
    assert out["called"] == [] and all("something else" in x["why"] for x in out["left_out"])
    for what in ("advisory", "visit"):                                       # 'Use the sheet's'
        assert route_post(a, "/api/sheet/take", {"farmer_id": fid, "what": what}, headers=AGRO)[1][what]["state"] == "ready"
    assert items(a, fid)[0] == "Triplex" and "Whiteflies" in a._record(fid)["draft_observation"]
    a.save_advisory(fid, [{**a._record(fid)["prescription"]["items"][0], "dose": "5 ml per litre"}])          # corrected here
    assert box(a, fid)["state"] == "changed"
    fetch(a)
    assert box(a, fid)["state"] == "changed" and len(items(a, fid)) == 1     # the sheet has nothing new: the correction stays
    a.sheet.data = sheet(dose="12ml / ltr")
    fetch(a)
    assert box(a, fid)["state"] == "waiting" and len(items(a, fid)) == 1     # the sheet changed too: the person decides
    with pytest.raises(ValueError):
        a.take_from_sheet(next(f for f in a.farmers if f != fid))


def test_typed_on_the_page_and_not_saved_is_kept(got):
    a, fid = got
    fetch(a, unsaved={"advisory": [fid], "visit": [fid]})
    s = a.sheet_box(fid)
    assert s["advisory"]["state"] == s["visit"]["state"] == "waiting" and not (a._record(fid)["prescription"] or {}).get("items")


def test_an_untouched_box_follows_the_sheet(got):
    a, fid = got
    fetch(a)
    a.sheet.data = sheet(dose="12ml / ltr")
    fetch(a)
    assert a._record(fid)["prescription"]["items"][0]["dose"] == "12 ml per litre" and box(a, fid)["state"] == "check"       # not the dose of the script


def test_an_approved_one_stays_until_the_sheet_has_a_newer_one_and_its_call_is_over(got):
    a, fid = got
    fetch(a)
    assert len(trigger(a, advisories=[fid])[1]["called"]) == 1
    v = a._record(fid)["prescription"]["version"]
    fetch(a)
    assert box(a, fid)["state"] == "approved" and a._record(fid)["prescription"]["version"] == v
    a.sheet.data = sheet(dose="12ml / ltr")
    fetch(a)                                                                 # its call is not over: it is not taken away from it
    assert box(a, fid)["state"] == "waiting" and a._record(fid)["prescription"]["status"] == "approved"
    a._exec("DELETE FROM mock_trust_ai_events")
    a.take_from_sheet(fid)
    assert a._record(fid)["prescription"]["status"] == "draft"
    a.approve_advisory(fid, "Kavya Hegde", notify=False)
    a.sheet.data = sheet()
    fetch(a)
    assert a._record(fid)["prescription"]["items"][0]["dose"] == "10 ml per litre" and box(a, fid)["state"] == "ready"


def test_a_hand_written_approved_one_gives_way_only_to_a_newer_day(got):
    a, fid = got
    a.save_advisory(fid, MINE)
    a.approve_advisory(fid, "Kavya Hegde", notify=False)
    a._exec("UPDATE advisories SET approved_on='2026-12-20' WHERE farmer_id=?", (fid,))
    fetch(a)
    assert box(a, fid)["state"] == "waiting" and items(a, fid) == ["Neem oil"]
    a._exec("UPDATE advisories SET approved_on='2026-12-10' WHERE farmer_id=?", (fid,))
    fetch(a)
    assert box(a, fid)["state"] == "ready" and items(a, fid)[0] == "Triplex"


def test_an_empty_form_is_named_and_the_box_is_left_alone(got):
    from test_product_names import _new_sheet
    a, fid = got
    fetch(a)
    a.sheet.data = _new_sheet([("Foliar spray", None, None, None, None)])
    fetch(a)
    b = box(a, fid)
    assert b["state"] == "empty" and b["label"].startswith("3rd Advisory") and items(a, fid)[0] == "Triplex"
    assert "no products in the sheet yet" in trigger(a, advisories=[fid])[1]["left_out"][0]["why"]


def test_trigger_calls_what_is_in_the_box_both_at_one_moment(got):
    a, fid = got
    fetch(a)
    a.save_advisory(fid, [{**a._record(fid)["prescription"]["items"][0], "dose": "5 ml per litre"}])
    assert trigger(a, advisories=[fid], confirmed=False)[0] == 400
    assert "switched between" in trigger(a, advisories=[fid], real=a._calls_simulated() is not False)[1]["error"]
    assert "at least one" in trigger(a)[1]["error"] and not a._logged("mock_trust_ai_events", fid)
    old = trigger(a, advisories=[fid], versions={fid: 1})[1]
    assert old["called"] == [] and "changed after the list" in old["left_out"][0]["why"]
    out = trigger(a, advisories=[fid], visits=[fid, "TA-F999"], versions={fid: box(a, fid)["version"]})[1]
    assert [c["what"] for c in out["called"]] == ["observations", "advisory"] and out["left_out"][0]["farmer_id"] == "TA-F999"
    sent = {e["type"]: e for e in a._logged("mock_trust_ai_events", fid)}
    assert sent["visit_completed"]["call_at"] == sent["prescription_approved"]["call_at"] == out["call_at"]
    assert sent["visit_completed"]["occurred_at"][:10] == "2026-12-19"       # the day of the visit, not today
    assert a._record(fid)["prescription"]["items"][0]["dose"] == "5 ml per litre"
    again = trigger(a, advisories=[fid], visits=[fid])[1]
    assert again["called"] == [] and all("Already" in x["why"] for x in again["left_out"])
    alerts = box(a, fid)["alerts"]
    assert len(trigger(a, advisories=[fid], alerts={fid: alerts})[1]["called"]) == 1                       # called again on purpose
    assert len({e["prescription_version"] for e in a._logged("mock_trust_ai_events", fid) if e["type"] == "prescription_approved"}) == 2


def test_an_alert_must_have_been_seen(got):
    a, fid = got
    a.sheet.data = sheet(dose=None)
    fetch(a)
    b = box(a, fid)
    assert b["state"] == "check" and any("no dose" in x for x in b["alerts"])
    assert trigger(a, advisories=[fid])[1]["called"] == []
    assert len(trigger(a, advisories=[fid], alerts={fid: b["alerts"]})[1]["called"]) == 1
    assert a._logged("mock_trust_ai_events", fid)[0]["called_in_spite_of"] == b["alerts"]


def test_the_script_is_written_into_the_box_before_the_call(got):
    a, fid = got
    a.script_fn = lambda i, n, lang: ps._build(i, n, lang, None, {})
    fetch(a)
    assert box(a, fid)["needs_script"] and "not written yet" in trigger(a, advisories=[fid])[1]["left_out"][0]["why"]
    assert route_post(a, f"/api/farmers/{fid}/advisory/script", {"save": True}, headers=AGRO)[0] == 200
    b = box(a, fid)
    assert not b["needs_script"] and b["spoken"] and b["state"] == "ready"
    fetch(a)
    assert box(a, fid)["spoken"] == b["spoken"] and len(trigger(a, advisories=[fid])[1]["called"]) == 1


def test_real_calls_need_a_number_and_after_hours_the_answer_says_when(got):
    a, fid = got

    class Switch:                                             # real calls, and the calling hours are over
        def status(self):
            return {"real": True}

        def rings_at(self, at):
            return (at + timedelta(days=1)).replace(hour=8, minute=0, second=0)
    a._exec("UPDATE farmers SET phone='' WHERE farmer_id=?", (fid,))
    a.demo_mode = Switch()
    assert next(f for f in fetch(a)["farmers"] if f["farmer_id"] == fid)["blocked"] == "No phone number." and trigger(a, visits=[fid])[1]["called"] == []
    a.set_phone(fid, "9876543210")
    out = trigger(a, visits=[fid])[1]
    assert out["called"] and out["waits_until"][11:16] == "08:00" and out["waits_until"][:10] > out["call_at"][:10]


def test_a_deleted_farmer_leaves_nothing_behind(got):
    a, fid = got
    fetch(a)
    a.remove_farmer(fid)
    assert not a._sheet_kept(fid)
    fetch(a)
    assert fid not in [f["farmer_id"] for f in a.sheet_boxes()["farmers"]]


def test_a_new_product_name_reaches_the_script_with_the_next_fetch(got):
    a, fid = got
    a.script_fn = lambda i, n, lang: ps._build(i, n, lang, None, {})
    fetch(a)
    a.write_product_script(fid, save=True)
    key = next(p["key"] for p in a.product_names.list()["products"] if p["technical"] == "Bacillus")
    a.product_names.save([{"key": key, "packet": "Zorro", "say": {}}])
    fetch(a)
    assert box(a, fid)["needs_script"] and box(a, fid)["state"] == "ready"
    a.write_product_script(fid, save=True)
    assert "Zorro" in box(a, fid)["spoken"] and not box(a, fid)["needs_script"]


# ---- another advisory of the sheet can be chosen (user, 26 Dec 2026) ---------------------------------------------------------
def test_an_older_advisory_can_be_chosen_and_stays_until_the_sheet_has_a_newer_one(got):
    a, fid = got
    take = lambda who=AGRO, **b: route_post(a, "/api/sheet/take", {"farmer_id": fid, "what": "advisory", **b}, headers=who)      # noqa: E731
    fetch(a)
    b = box(a, fid)
    assert [(c["label"], c["products"]) for c in b["choices"]] == [("3rd Advisory, 19 December", 3), ("2nd Advisory, 9 December", 1)]
    assert b["chosen"] == b["choices"][0]["id"]
    old = b["choices"][1]["id"]
    code, out = take(pick=old)
    assert code == 200 and out["advisory"]["label"] == "2nd Advisory, 9 December" and out["advisory"]["chosen"] == old
    assert out["advisory"]["state"] == "check" and "The newest in the sheet is the 3rd Advisory, 19 December" in out["advisory"]["alerts"][0]
    assert items(a, fid) == ["Decide"]
    assert trigger(a, advisories=[fid])[1]["called"] == []                   # an older one is called only when the alert was seen
    fetch(a)
    assert items(a, fid) == ["Decide"] and box(a, fid)["chosen"] == old       # nothing new in the sheet: the choice stays
    assert take(pick=b["chosen"])[1]["advisory"]["state"] == "ready" and items(a, fid)[0] == "Triplex"
    take(pick=old)
    a.sheet.data = sheet(dose="12ml / ltr")
    fetch(a)
    assert box(a, fid)["label"] == "3rd Advisory, 19 December" and items(a, fid)[0] == "Triplex"
    assert take(pick="nothing|like it")[0] == 400 and take(FPO, pick=old)[0] == 403


def test_when_the_newest_form_is_empty_the_one_before_can_be_chosen(got):
    from datetime import datetime
    import io
    openpyxl = pytest.importorskip("openpyxl")
    a, fid = got
    wb = openpyxl.load_workbook(io.BytesIO(sheet()))
    ws = wb["Asha"]
    ws.append([])
    ws.append(["4th Advisory", "1 Barrel 200 lts", "Application Method", "Brand", "Trade Name", "Technical", "Dosage"])
    ws.append([None, datetime(2026, 12, 26), "Foliar Spray"])
    buf = io.BytesIO()
    wb.save(buf)
    a.sheet.data = buf.getvalue()
    fetch(a)
    b = box(a, fid)
    assert b["state"] == "empty" and [c["products"] for c in b["choices"]] == [0, 3, 1]
    with pytest.raises(ValueError, match="no products"):
        a.take_from_sheet(fid, pick=b["choices"][0]["id"])
    a.take_from_sheet(fid, pick=b["choices"][1]["id"])
    assert box(a, fid)["label"] == "3rd Advisory, 19 December" and items(a, fid)[0] == "Triplex"


def test_an_earlier_visit_can_be_chosen_and_one_already_sent_cannot(got):
    a, fid = got
    take = lambda who=AGRO, **b: route_post(a, "/api/sheet/take", {"farmer_id": fid, "what": "visit", **b}, headers=who)      # noqa: E731
    fetch(a)
    v = a.sheet_box(fid)["visit"]
    dates = [c["date"] for c in v["choices"]]
    assert v["date"] == dates[0] == "2026-12-19" and dates[1] == "2026-12-18" and dates == sorted(dates, reverse=True)
    out = take(pick="2026-12-18")[1]["visit"]
    assert out["state"] == "ready" and out["date"] == "2026-12-18" and out["newest"] == "19 December" and out["old"]
    text = a._record(fid)["draft_observation"]
    assert text and "Traps missing" not in text
    fetch(a)                                                                 # nothing new in the sheet: the choice stays
    assert a.sheet_box(fid)["visit"]["date"] == "2026-12-18" and a._record(fid)["draft_observation"] == text
    assert len(trigger(a, visits=[fid])[1]["called"]) == 1
    assert a._logged("mock_trust_ai_events", fid)[0]["occurred_at"][:10] == "2026-12-18"
    assert take(pick="2026-12-18")[0] == 400                                 # sent: not a second time
    fetch(a)
    v = a.sheet_box(fid)["visit"]
    assert v["date"] == "2026-12-19" and v["state"] == "ready" and {c["date"]: c["shut"] for c in v["choices"]}["2026-12-18"] == "recorded"
    assert take(pick="2020-01-01")[0] == 400 and take(FPO, pick="2026-12-19")[0] == 403
    now = a._now()
    a._now = lambda: now + timedelta(days=9)
    assert "too long ago" in take(pick="2026-12-19")[1]["error"]              # it would be recorded as a visit of today
