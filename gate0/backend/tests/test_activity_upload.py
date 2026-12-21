from io import BytesIO
from types import SimpleNamespace
from unittest import TestCase
from openpyxl import Workbook
from weathercall.activity_upload import inspect_upload


class UploadTest(TestCase):
    def request(self, data, role="ops_manager"):
        req = SimpleNamespace(headers={"Content-Length":str(len(data))}, rfile=BytesIO(data))
        return inspect_upload(req, role, 2*1024*1024)

    def test_denied(self):
        self.assertEqual(self.request(b"invalid", "operator")[0], 403)

    def test_size_and_format(self):
        self.assertEqual(self.request(b"x"*2097153)[0], 413)
        self.assertEqual(self.request(b"invalid")[0], 400)

    def test_private_fields(self):
        b = Workbook()
        b.active.title = "INDEX"
        b.active.append(["Farmer Name","Survey No","Hissa No","Phone No.","Language"])
        b.active.append(["Example Farmer", 100, 1, "0000000000", "English"])
        out = BytesIO()
        b.save(out)
        code, report = self.request(out.getvalue())
        self.assertEqual(code, 200)
        self.assertNotIn("Example Farmer", str(report))
        self.assertNotIn("0000000000", str(report))
