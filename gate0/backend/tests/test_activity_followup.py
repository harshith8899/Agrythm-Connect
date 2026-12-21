import io
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook, load_workbook

from weathercall.activity_followup import FollowUps

DAY = date(2026, 12, 21)
NEXT = DAY + timedelta(days=1)


class TestActivities(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.sqlite"
        self.store = FollowUps(self.path)
        self.addCleanup(self.store.db.close)
        book = Workbook()
        book.active.append(["Demo", "=1+1"])
        book.active.append(["Inspection"])
        book.active.append(["Check"])
        buf = io.BytesIO()
        book.save(buf)
        self.raw = buf.getvalue()
        self.rows = [("A", "F", "190/1", "2026-12-20", "Inspection", "Sheet", 2),
                     ("B", "F", "190/2", "2026-12-22", "Check", "Sheet", 3)]
        self.source = self.store.ingest(self.raw, self.rows)

    def test_multiple_plots_reimport_restart(self):
        other = FollowUps(self.path)
        self.addCleanup(other.db.close)
        other.ingest(self.raw, self.rows)
        agenda = other.agenda(DAY)
        self.assertEqual(list(agenda), ["F"])
        a, b = agenda["F"]
        self.assertIn("190/1", a[1])
        self.assertIn("tomorrow", b[1])
        self.assertIn("190/2", b[1])

    def test_conflict_rolls_back(self):
        with self.assertRaises(ValueError):
            self.store.ingest(self.raw, [("C", *self.rows[0][1:]), ("A", *self.rows[1][1:])])
        with self.assertRaises(ValueError):
            self.store.task("C")

    def test_early_completion(self):
        self.store.record("early", "B", DAY, "completed", "Already done")
        self.assertEqual([k for k, _ in self.store.agenda(NEXT)["F"]], ["A"])

    def test_intent_then_confirmation(self):
        self.store.record("x", "B", DAY, "planned", "Tomorrow")
        self.assertIn("today", self.store.agenda(NEXT)["F"][1][1])
        self.store.record("y", "B", NEXT, "completed", "Done", actual=NEXT.isoformat())
        self.assertEqual(self.store.latest("B")["status"], "completed")

    def test_missed_and_review_hold(self):
        self.store.record("x", "A", DAY, "missed")
        self.store.record("x", "B", DAY, "review", "Question for agronomist")
        self.assertEqual(self.store.agenda(NEXT), {})
        self.assertIsNone(self.store.latest("A"))
        self.assertEqual(self.store.latest("A", True)["status"], "missed")

    def test_postponed(self):
        self.store.record("x", "A", DAY, "postponed", "Later", "Rain", revised="2026-12-24")
        self.assertEqual([k for k, _ in self.store.agenda(NEXT)["F"]], ["B"])
        self.assertIn("today", self.store.agenda(date(2026,12,24))["F"][-1][1])

    def test_failed_write_and_replay(self):
        db = self.store.db
        db.execute("CREATE TRIGGER fail BEFORE INSERT ON replies BEGIN SELECT RAISE(ABORT,'failed'); END")
        args = ("event", "A", DAY, "partial", "Half")
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.record(*args)
        self.assertIsNone(self.store.latest("A"))
        db.execute("DROP TRIGGER fail")
        self.store.record(*args)
        self.store.record(*args)
        self.assertEqual(db.execute("SELECT count(*) FROM replies").fetchone()[0], 1)

    def test_output_and_history(self):
        self.store.record("x", "A", DAY, "not_done", "=1+2", "Rain")
        self.store.record("y", "A", NEXT, "completed", "Done")
        result = load_workbook(io.BytesIO(self.store.export(self.source)))
        self.assertEqual(result["Sheet"]["B1"].value, "=1+1")
        self.assertEqual(result["Agrythm progress"]["I2"].value, "completed")
        self.assertEqual(result["Agrythm responses"]["J2"].data_type, "s")
        self.assertEqual(result["Agrythm responses"].max_row, 3)
        self.assertEqual(self.store.db.execute("SELECT original FROM sources").fetchone()[0], self.raw)
