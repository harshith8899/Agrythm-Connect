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
        for action in ("current", "save", "inspect", "download"):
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
