from datetime import date
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from openpyxl import Workbook,load_workbook
from openpyxl.worksheet.hyperlink import Hyperlink
from weathercall.watermelon import scan,stage,FollowUps


class ParserTest(TestCase):
    def setUp(self):
        w = Workbook()
        i = w.active
        i.title = "INDEX"
        i.append(["Farmer Name","Survey No","Hissa No","Phone No.","Language"])
        for n in range(2,5):
            i.append(["Demo",100,n,None,"English"])
            i[f"A{n}"].hyperlink=Hyperlink(ref=f"A{n}",location=f"'Plot {n}'!A1")
            t = w.create_sheet(f"Plot {n}")
            t.append(["Observation","Date","Recmd application date" if n<4 else "","Application Method"])
            for method in ["Spray","Spray","Drip"]:
                t.append(["Notes",date(2026,12,19),date(2026,12,20),method])
            t.append(["Other",date(2026,12,19),None,"Traps"])
        f=BytesIO()
        w.save(f)
        self.raw=f.getvalue()
        self.report=scan(self.raw)
        self.store=FollowUps(":memory:")
        self.addCleanup(self.store.db.close)
        self.approval=dict(snapshot=self.report["snapshot"],approved={
            a["id"]:dict(farmer_id="F",plot_id=str(a["tab"]),**dict.fromkeys(a["needs"],True))
            for a in self.report["activities"]})

    def test_dates_and_grouping(self):
        self.assertEqual(len(self.report["activities"]),4)
        self.assertEqual(self.report["activities"][0]["lines"],[2,3])
        self.assertEqual(len(self.report["review"]),3)

    def test_missing_verification(self):
        next(iter(self.approval["approved"].values()))["consent"]=False
        with self.assertRaises(ValueError):
            stage(self.raw,self.approval,self.store)

    def test_immutable_snapshot(self):
        self.approval["snapshot"]="other"
        with self.assertRaises(ValueError):
            stage(self.raw,self.approval,self.store)

    def test_repeat_and_export(self):
        for _ in range(2):
            digest=stage(self.raw,self.approval,self.store)
        self.assertEqual(len(self.store.agenda(date(2026,12,21))["F"]),4)
        result=self.store.export(digest)
        self.assertEqual(load_workbook(BytesIO(result)).worksheets[-2].max_row,5)
        with ZipFile(BytesIO(result)) as dst,ZipFile(BytesIO(self.raw)) as src:
            for name in src.namelist():
                if name.startswith("xl/worksheets/"):
                    self.assertEqual(src.read(name),dst.read(name))
