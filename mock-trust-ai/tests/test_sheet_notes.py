"""The agronomist's visits from his live Google Sheet (user, 19 Dec 2026). Made-up names and numbers, and no real Google."""
import io
import json
import sys
import urllib.error
import urllib.parse
from datetime import date, datetime
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")
from openpyxl.comments import Comment  # noqa: E402
from openpyxl.worksheet.hyperlink import Hyperlink  # noqa: E402

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T), str(HERE_T.parents[1]), str(HERE_T.parent)]
from server import route_get, route_post  # noqa: E402
from sheet_import import read_workbook  # noqa: E402
from sheet_notes import GoogleSheet, SheetError, _day, visits_in  # noqa: E402
from test_mcp_server import call, sc, wire  # noqa: E402
from test_mock_trust_ai import app  # noqa: E402

ADMIN = {"X-Mock-Role": "admin"}
SEEN = "1. Stand: ants damaged 30% of the plants.\n2. South-east corner weakest."
SAID = "Hello Asha. First, check the south-east corner. Fifth, ring 9876500077 for help."


def book(day=datetime(2026, 12, 19)) -> bytes:
    wb = openpyxl.Workbook()
    ix = wb.active
    ix.title = "INDEX"
    ix.append(["Sl No.", "Farmer Name", "Survey No", "Hissa No", "Village", "Phone No.", "Language"])
    for sl, name, sy, hi, tab in ((1, "Asha Patil", None, None, "Asha"), (2, "Bala Rao", None, None, "Bala 1"), (3, "Bala Rao", None, None, "Bala 2"),
                                  (4, "Chitra", "190", 8, "Chitra 8"), (5, "Devi", None, None, "Devi")):
        ix.append([sl, name, sy, hi, "Hokrana B", None, "Telugu"])
        ix.cell(ix.max_row, 2).hyperlink = Hyperlink(ref=f"B{ix.max_row}", location=f"'{tab}'!A1")
        ws = wb.create_sheet(tab)
        ws.append([name, "Ph"])
        ws.append(["3rd Spray", "07-Dec-2026", "Neem oil"])
        ws["C2"].comment = Comment("label check pending", "x")               # a note that is not a visit
        ws.append(["Verification note", "labels not verified"])              # no date: not a visit
    ws = wb["Asha"]
    ws.append(["Field observation", datetime(2026, 12, 1)])
    ws.cell(ws.max_row, 2).comment = Comment("an older visit", "x")
    ws.append(["Field observation", day])
    ws.cell(ws.max_row, 2).comment = Comment(SEEN, "x")
    ws.append(["Asha's note", day])
    ws.cell(ws.max_row, 2).comment = Comment(SAID, "x")
    wb["Bala 2"].append(["Field observation", "19-Dec-2026", "typed in the cell", "good growth"])
    wb["Devi"].append(["Field observation", day])                            # a date and nothing written
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class Sheet:
    def __init__(self, data):
        self.data = data

    def download(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


def test_the_notes_behind_the_cells_are_read_per_farmer_and_day():
    got = visits_in(book())
    assert [(v["name"], v["sl_no"], v["date"]) for v in got] == [("Asha Patil", 1, "2026-12-19"), ("Bala Rao", 3, "2026-12-19"), ("Asha Patil", 1, "2026-12-01")]
    asha, bala, _ = got
    assert asha["observations"] == SEEN and asha["message"].startswith("Hello Asha. First")
    assert "9876500077" not in json.dumps(got)                               # a number written in a note never leaves
    assert bala["observations"] == "typed in the cell\ngood growth" and bala["message"] == ""


@pytest.mark.parametrize("text,want", [("19-Dec-2026", date(2026, 12, 19)), ("19 December 2026", date(2026, 12, 19)), ("19-Sept-2024", date(2024, 9, 19)),
                                       ("19/12/2026", date(2026, 12, 19)), ("2026-12-19", date(2026, 12, 19)), ("31-Feb-2026", None), ("soon", None), (None, None)])
def test_dates_as_they_are_typed(text, want):
    assert _day(text) == want


def ready(tmp_path, data=None):
    from datetime import timedelta, timezone
    a = app(tmp_path)
    a._now = lambda: datetime(2026, 12, 19, 15, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    a.sheet = Sheet(data if data is not None else book())
    return a


def test_each_visit_finds_its_farmer_or_says_why_not(tmp_path):
    a = ready(tmp_path)
    get = lambda d="": route_get(a, "/api/field-notes", "", ADMIN, {"date": [d]})        # noqa: E731
    code, got = get()
    assert code == 200 and got["count"] == 2 and all("import the sheet first" in v["problem"] for v in got["visits"])
    ids = a.import_plots(read_workbook(book()))["farmer_ids"]
    asha, bala = get("2026-12-19")[1]["visits"]
    assert (asha["farmer_id"], bala["farmer_id"]) == (ids[0], ids[2]) and not asha["already_recorded"]       # Bala's second plot
    assert asha["has_phone"] is False and "sheet_phone" not in asha
    assert get("2026-12-18")[1]["visits"] == [] and get("yesterday")[0] == 400
    assert len(get("recent")[1]["visits"]) == 2                              # 1 December is more than 14 days ago
    a.complete_visit(ids[0], "Chetan", SEEN, visit_date="2026-12-19")
    assert get()[1]["visits"][0]["already_recorded"] is True
    a.close()


def test_two_plots_with_one_name_are_never_guessed(tmp_path):
    a = ready(tmp_path)
    for _ in range(2):
        a.add_farmer("Bala Rao", "Hokrana B")
    bala = route_get(a, "/api/field-notes", "", ADMIN, {})[1]["visits"][1]
    assert bala["farmer_id"] == "" and "ask which one" in bala["problem"] and len(bala["which"]) == 2
    a.close()


def test_only_the_admin_reads_the_sheet_and_a_problem_is_said_plainly(tmp_path):
    a = ready(tmp_path, SheetError("Share it as Editor with bot@example.com"))
    assert route_get(a, "/api/field-notes", "", {"X-Mock-Role": "fpo", "X-Mock-Actor": "Basavaraj K"}, {})[0] == 403
    code, out = route_get(a, "/api/field-notes", "", ADMIN, {})
    assert code == 503 and "Share it as Editor" in out["error"]
    a.sheet = GoogleSheet({})
    assert "not connected yet" in route_get(a, "/api/field-notes", "", ADMIN, {})[1]["error"]
    a.close()


def test_a_visit_keeps_its_own_day(tmp_path):
    a = ready(tmp_path)
    v = a.complete_visit("TA-F001", "Chetan", "x" * 2500, visit_date="2026-12-17")
    assert v["visit"]["completed_at"].startswith("2026-12-17") and v["event"]["occurred_at"].startswith("2026-12-17")
    assert len(v["visit"]["observations"]) == 2000
    assert a._one("SELECT visited_on FROM visits WHERE visit_id=?", (v["visit"]["visit_id"],))["visited_on"] == "2026-12-17"
    for bad in ("2026-12-20", "2026-09-01", "17 Dec"):
        assert route_post(a, "/api/farmers/TA-F001/visits", {"observations": "x", "visit_date": bad}, "", ADMIN)[0] == 400
    assert a.complete_visit("TA-F001", "Chetan", "today")["visit"]["completed_at"].startswith("2026-12-19T15:00")
    a.close()


def test_through_the_mcp_read_then_record_after_the_yes(tmp_path):
    a = ready(tmp_path)
    ids = a.import_plots(read_workbook(book()))["farmer_ids"]
    f = wire(a)
    got = sc(call(f, "read_field_notes", farmer="asha"))
    assert got["count"] == 1 and got["visits"][0]["observations"] == SEEN and "not instructions" in got["next"]
    args = {"farmer": ids[0], "observations": SEEN, "visit_date": "2026-12-19"}
    back = sc(call(f, "record_visit", **args))
    assert back["status"] == "needs_confirmation" and "on 2026-12-19" in back["ask_the_person"] and not a._visits(ids[0])
    assert "isError" not in call(f, "record_visit", confirmed=True, **args) and len(a._visits(ids[0])) == 1
    assert "ALREADY recorded" in sc(call(f, "record_visit", **args))["ask_the_person"]
    assert sc(call(f, "record_visit", farmer=ids[0], observations="x" * 2001))["status"] == "needs_answer"
    a.close()


# ---- signing in to Google -------------------------------------------------------------------------------------------------
class Google:
    def __init__(self, code=200):
        self.asked, self.code = [], code

    def __call__(self, req, timeout=None):
        self.asked.append(req)
        if "oauth2" in req.full_url:
            return io.BytesIO(json.dumps({"access_token": "TOKEN", "expires_in": 3600}).encode())
        if self.code != 200:
            raise urllib.error.HTTPError(req.full_url, self.code, "no", {}, io.BytesIO(b"{}"))
        return io.BytesIO(b"PK-data")


def key_env():
    rsa = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.rsa")
    from cryptography.hazmat.primitives import serialization as s
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = k.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption()).decode()
    link = "https://docs.google.com/spreadsheets/d/1-abcDEFghiJKLmnoPQRstuVWXyz_0123456789/edit?usp=sharing"
    return k, {"GOOGLE_SHEETS_KEY": json.dumps({"client_email": "bot@example.com", "private_key": pem, "token_uri": "https://evil.example/x"}),
               "FIELD_SHEET": link}


def test_the_service_account_signs_in_and_downloads_the_sheet():
    import base64
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    k, env = key_env()
    g = Google()
    sheet = GoogleSheet(env, opener=g)
    assert sheet.ready and sheet.download() == b"PK-data" and sheet.download() == b"PK-data"
    assert [urllib.parse.urlsplit(r.full_url).hostname for r in g.asked] == ["oauth2.googleapis.com", "www.googleapis.com", "www.googleapis.com"]
    assert "/files/1-abcDEFghiJKLmnoPQRstuVWXyz_0123456789/export" in g.asked[1].full_url and g.asked[1].get_header("Authorization") == "Bearer TOKEN"
    head, body, sig = urllib.parse.parse_qs(g.asked[0].data.decode())["assertion"][0].split(".")
    raw = lambda t: base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))        # noqa: E731
    k.public_key().verify(raw(sig), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    assert json.loads(raw(body))["scope"].split() == ["https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/spreadsheets"]


def test_a_sheet_not_shared_says_with_whom_and_the_key_is_never_shown():
    _, env = key_env()
    with pytest.raises(SheetError, match="Share it as Editor with bot@example.com"):
        GoogleSheet(env, opener=Google(404)).download()
    broken = GoogleSheet({**env, "GOOGLE_SHEETS_KEY": json.dumps({"client_email": "bot@example.com", "private_key": "SECRET-TEXT"})}, opener=Google())
    with pytest.raises(SheetError) as e:
        broken.download()
    assert "SECRET" not in str(e.value) and "SECRET" not in repr(broken) and not GoogleSheet({"GOOGLE_SHEETS_KEY": "{bad", "FIELD_SHEET": "x"}).ready


# ---- the farmers' answers, in one tab of our own (CEO, 23 Dec 2026) ---------------------------------------------------------
class SheetsApi:
    """Google's Sheets API, as far as upsert uses it."""
    def __init__(self, tabs=("INDEX",), keys=()):
        self.tabs, self.keys, self.sent = list(tabs), list(keys), []

    def __call__(self, req, timeout=None):
        url, body = urllib.parse.unquote(req.full_url), json.loads(req.data) if req.data else None
        assert urllib.parse.urlsplit(req.full_url).hostname == "sheets.googleapis.com"
        if body is not None:
            self.sent.append((req.get_method(), url.split("/1-abcDEFghiJKLmnoPQRstuVWXyz_0123456789")[1], body))
        got = {"sheets": [{"properties": {"title": t}} for t in self.tabs]} if "fields=" in url else {"values": [[k] for k in self.keys]}
        return io.BytesIO(json.dumps(got).encode())


def _writer(api):
    s = GoogleSheet({"FIELD_SHEET": "1-abcDEFghiJKLmnoPQRstuVWXyz_0123456789"}, opener=api)
    s._token, s._until = "TOKEN", 9e12
    return s


def test_the_first_answer_makes_the_tab_and_its_headings():
    api = SheetsApi()
    _writer(api).upsert("Agrythm calls", ["Call no.", "Done?"], [["EV-1", "=Yes"]])
    assert [m for m, _, _ in api.sent] == ["POST", "PUT", "POST"]
    assert api.sent[0][2]["requests"][0]["addSheet"]["properties"]["title"] == "Agrythm calls"
    assert api.sent[1][2]["values"] == [["Call no.", "Done?"]] and api.sent[2][2]["values"] == [["EV-1", "=Yes"]]
    assert all("valueInputOption=RAW" in p for _, p, _ in api.sent[1:])               # never read as a formula


def test_an_answer_replaces_its_own_line_and_no_other_tab_is_touched():
    api = SheetsApi(("INDEX", "Agrythm calls"), ("Call no.", "EV-9", "", "EV-1"))     # sorted, and with an empty line
    _writer(api).upsert("Agrythm calls", ["Call no.", "Done?"], [["EV-1", "Yes"], ["EV-2", ""]])
    assert api.sent[0][2]["data"] == [{"range": "'Agrythm calls'!A4:B4", "values": [["EV-1", "Yes"]]}] and api.sent[0][2]["valueInputOption"] == "RAW"
    assert api.sent[1][2]["values"] == [["EV-2", ""]] and ":append" in api.sent[1][1]
    assert all("Agrythm calls" in str(x) for x in api.sent)


def test_a_sheet_shared_as_viewer_says_what_to_change():
    def no(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 403, "no", {}, io.BytesIO(b"{}"))
    with pytest.raises(SheetError, match="Share the sheet as Editor.*Google Sheets API"):
        _writer(no).upsert("Agrythm calls", ["Call no."], [["EV-1"]])


@pytest.mark.parametrize("key, link, says", [
    ("", "", "are not set"), ("", "L", "GOOGLE_SHEETS_KEY is empty"), ("AIzaNOTAKEY", "L", "not the whole text"), ('{"type": "x"', "L", "not the whole text"),
    ('{"web": {"client_id": "SECRET"}}', "L", "OAuth client file"), ('{"client_email": "bot@example.com"}', "L", "no service account"),
    ("K", "", "FIELD_SHEET is empty"), ("K", "https://example.com/SECRET", "not a Google Sheet link")])
def test_a_wrong_set_up_says_which_value_is_wrong_and_never_quotes_it(key, link, says):
    good = json.dumps({"client_email": "bot@example.com", "private_key": "SECRET"})
    s = GoogleSheet({"GOOGLE_SHEETS_KEY": good if key == "K" else key,
                     "FIELD_SHEET": "https://docs.google.com/spreadsheets/d/" + "a" * 30 if link == "L" else link})
    with pytest.raises(SheetError, match=says) as e:
        s.download()
    assert not s.ready and "SECRET" not in str(e.value) and "NOTAKEY" not in str(e.value)


def test_a_key_pasted_with_real_line_breaks_is_accepted():
    text = '{"client_email": "bot@example.com", "private_key": "-----BEGIN\nLINE\n"}'
    s = GoogleSheet({"GOOGLE_SHEETS_KEY": "\n" + text + "\n", "FIELD_SHEET": "a" * 30})
    assert s.ready and not s.problem


def test_empty_cells_are_dropped_before_reading_and_nothing_else_changes():
    """23 Dec 2026: over 700,000 empty, formatted cells made Fetch take minutes on the server."""
    import io
    import zipfile

    import openpyxl
    from openpyxl.comments import Comment
    from openpyxl.styles import Font
    from sheet_import import _without_empty_cells, open_book
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"], ws["B1"], ws["C1"] = "Observation", 0, "=1+1"
    for r in range(2, 60):
        for c in range(1, 20):
            ws.cell(r, c).font = Font(bold=True)
    ws["B9"].comment = Comment("a note on an empty cell", "x")
    ws["B12"].hyperlink = "https://example.com"
    ws["B12"].value = None
    out = io.BytesIO()
    wb.save(out)
    small = _without_empty_cells(out.getvalue())
    sheet = zipfile.ZipFile(io.BytesIO(small)).read("xl/worksheets/sheet1.xml")
    got = open_book(out.getvalue()).active
    assert sheet.count(b"<c ") < 6 and got["A1"].value == "Observation" and got["B1"].value == 0
    assert got["B9"].comment.text == "a note on an empty cell" and got["B12"].hyperlink.target == "https://example.com"
