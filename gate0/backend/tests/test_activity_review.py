import json
import sqlite3
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.hyperlink import Hyperlink

from weathercall.activity_review import review_request


def sample(label="Demo"):
    book = Workbook()
    sheet = book.active
    sheet.title = "INDEX"
    sheet.append(["Farmer Name", "Survey No", "Hissa No", "Phone No.", "Language"])
    sheet.append([label, 100, 2, None, "English"])
    sheet["A2"].hyperlink = Hyperlink(ref="A2", location="'Plot'!A1")
    plot = book.create_sheet("Plot")
    plot.append(["Recmd application date", "Application Method"])
    plot.append(["2026-12-20", "Inspection"])
    out = BytesIO()
    book.save(out)
    return out.getvalue()


class ReviewTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "demo.sqlite"
        env = patch.dict("os.environ", {"ACK132_REVIEW_DB": ""})
        env.start()
        self.addCleanup(env.stop)
        self.raw = sample()

    def request(self, action, data=b"", digest="", admin=True):
        request = SimpleNamespace(
            headers={"Content-Length": str(len(data)), "X-Activity-Snapshot": digest},
            rfile=BytesIO(data), _send=lambda code, body: (code, body), _send_file=lambda f: (200, f))
        return review_request(request, action, ("demo", admin), self.path, 2097152,
                              lambda data, name, mime: data)

    def test_permission_checks(self):
        for action in ("current", "save", "inspect", "download", "record"):
            self.assertEqual(self.request(action, admin=False)[0], 403)

    def test_preview_and_validation(self):
        self.assertEqual(self.request("inspect", self.raw)[0], 200)
        self.assertEqual(self.request("save", self.raw, "wrong")[0], 409)
        self.assertEqual(self.request("current")[0], 404)
        self.assertEqual(self.request("save", b"broken")[0], 400)

    def test_save_reopen_and_conflict(self):
        for i, raw in enumerate((self.raw, self.raw, sample("Changed"))):
            digest = self.request("inspect", raw)[1]["snapshot"]
            self.assertEqual(self.request("save", raw, digest)[0], 409 if i == 2 else 200)
        current = self.request("current")[1]
        self.assertEqual(current["snapshot"], self.request("inspect", self.raw)[1]["snapshot"])
        self.assertEqual(len(current["activities"]), 1)

    def test_download_preserves_original(self):
        digest = self.request("inspect", self.raw)[1]["snapshot"]
        self.request("save", self.raw, digest)
        out = self.request("download")[1]
        book = load_workbook(BytesIO(out))
        self.assertEqual(book["Agrythm progress"]["G2"].value, "Held for review")
        self.assertEqual(book["Agrythm responses"].max_row, 1)
        with ZipFile(BytesIO(self.raw)) as src, ZipFile(BytesIO(out)) as dst:
            for name in src.namelist():
                if name.startswith("xl/worksheets/"):
                    self.assertEqual(src.read(name), dst.read(name))


    def save_and_response(self):
        preview = self.request("inspect", self.raw)[1]
        digest = preview["snapshot"]
        activity = preview["activities"][0]["id"]
        self.assertEqual(self.request("save", self.raw, digest)[0], 200)
        return dict(mode="simulation", snapshot=digest, event_id="mock-1", activity_id=activity,
                    recorded="2026-12-22", status="planned", answer="Will do tomorrow",
                    revised="2026-12-23", bill="unknown", receipt="unknown")

    def record(self, payload):
        return self.request("record", json.dumps(payload).encode())

    def test_simulated_history_export_and_reopen(self):
        payload = self.save_and_response()
        self.assertEqual(self.record(payload)[0], 200)
        self.assertEqual(self.record(payload)[0], 200)  # idempotent replay
        changed = dict(payload, answer="changed")
        self.assertEqual(self.record(changed)[0], 400)
        complete = dict(payload, event_id="mock-2", recorded="2026-12-23", status="completed",
                        actual="2026-12-23", revised="", bill="yes", receipt="no", answer="=1+2")
        self.assertEqual(self.record(complete)[0], 200)
        self.assertEqual(self.record(complete)[0], 200)
        self.assertEqual(self.record(dict(payload, event_id="mock-3"))[0], 400)
        current = self.request("current")[1]
        self.assertEqual(len(current["simulated_responses"]), 2)
        self.assertEqual(current["simulated_responses"][-1]["status"], "completed")
        out = self.request("download")[1]
        book = load_workbook(BytesIO(out))
        progress, history = book["Agrythm progress"], book["Agrythm responses"]
        self.assertEqual(progress["G2"].value, "Simulated: completed")
        self.assertEqual(progress["J2"].value, "2026-12-23")
        self.assertEqual(progress["N2"].value, "yes")
        self.assertEqual(progress["O2"].value, "no")
        self.assertEqual(history.max_row, 3)
        self.assertEqual(history["D3"].value, "=1+2")
        self.assertEqual(history["D3"].data_type, "s")
        self.assertIn("SIMULATED", history["L3"].value)
        with ZipFile(BytesIO(out)) as dst, ZipFile(BytesIO(self.raw)) as src:
            for name in src.namelist():
                if name.startswith("xl/worksheets/"):
                    self.assertEqual(src.read(name), dst.read(name))

    def test_reject_invalid_or_live_response(self):
        payload = self.save_and_response()
        for changes in ({"mode":"real"}, {"snapshot":"stale"}, {"activity_id":"unknown"},
                        {"recorded":"not a date"}, {"status":"completed"},
                        {"status":"completed","actual":"2026-12-24","revised":""},
                        {"status":"missed"}, {"status":"postponed","revised":""}):
            self.assertEqual(self.record(dict(payload, **changes))[0], 400, changes)
        self.assertEqual(self.request("current")[1]["simulated_responses"], [])

    def test_missed_and_failed_write_remain_unresolved(self):
        payload = self.save_and_response()
        missed = dict(payload, status="missed", answer="", revised="")
        with sqlite3.connect(str(self.path) + ".activities.sqlite") as db:
            db.execute("CREATE TRIGGER reject_mock BEFORE INSERT ON activity_simulations BEGIN SELECT RAISE(ABORT,'failed'); END")
        self.assertEqual(self.record(missed)[0], 503)
        self.assertEqual(self.request("current")[1]["simulated_responses"], [])
        with sqlite3.connect(str(self.path) + ".activities.sqlite") as db:
            db.execute("DROP TRIGGER reject_mock")
        self.assertEqual(self.record(missed)[0], 200)
        result = self.request("current")[1]["simulated_responses"][0]
        self.assertEqual(result["status"], "missed")
        self.assertIn("Unresolved", result["next_action"])

    def test_unlinked_and_undated_activities_not_recordable(self):
        book = load_workbook(BytesIO(self.raw))
        book["INDEX"]["A2"].hyperlink = None
        book["Plot"].append([None, "Spray"])
        buf = BytesIO()
        book.save(buf)
        self.raw = buf.getvalue()
        payload = self.save_and_response()
        self.assertEqual(self.record(payload)[0], 400)
