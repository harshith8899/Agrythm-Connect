"""ACK-132 local rehearsal. No dialler, external writes or implicit spreadsheet mapping."""
from __future__ import annotations

import hashlib
import io
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook, load_workbook

STATES = {"completed", "partial", "postponed", "not_done", "planned", "review", "missed"}


class FollowUps:
    """Private SQLite store for an approved snapshot and explicitly mapped activities."""

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sources (
                digest TEXT PRIMARY KEY, original BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS tasks (
                activity TEXT PRIMARY KEY, farmer TEXT NOT NULL, plot TEXT NOT NULL,
                due TEXT NOT NULL, instruction TEXT NOT NULL, source TEXT REFERENCES sources,
                tab TEXT NOT NULL, line INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS replies (
                seq INTEGER PRIMARY KEY, event TEXT NOT NULL, activity TEXT REFERENCES tasks,
                recorded TEXT NOT NULL, status TEXT NOT NULL, feedback TEXT NOT NULL,
                reason TEXT NOT NULL, actual TEXT, revised TEXT, next_step TEXT NOT NULL,
                UNIQUE(event,activity));
        """)

    def ingest(self, original, rows):
        """rows: stable ID, farmer ID, plot ID, ISO date, approved text, tab, row.
        Only pass verified records. Reject conflicting imports as a unit.
        """
        digest = hashlib.sha256(original).hexdigest()
        book = load_workbook(io.BytesIO(original), read_only=True)
        try:
            with self.db:
                self.db.execute("INSERT OR IGNORE INTO sources VALUES (?,?)", (digest, original))
                seen = set()
                limits = {}
                for key, farmer, plot, due, instruction, tab, line in rows:
                    fields = (key, farmer, plot, due, instruction, tab)
                    if any(not isinstance(v, str) or not v.strip() or v != v.strip() for v in fields[:-1]) or not isinstance(tab,str):
                        raise ValueError("Missing or ambiguous activity details")
                    if tab in book.sheetnames and tab not in limits:
                        ws = book[tab]
                        if ws.max_row is None:
                            ws.calculate_dimension(force=True)
                        limits[tab] = ws.max_row
                    if key in seen or tab not in book.sheetnames or not 1 <= line <= limits[tab]:
                        raise ValueError("Duplicate ID or invalid source reference")
                    seen.add(key)
                    values = (key, farmer, plot, date.fromisoformat(due).isoformat(),
                              instruction, digest, tab, line)
                    self.db.execute("INSERT OR IGNORE INTO tasks VALUES (?,?,?,?,?,?,?,?)", values)
                    if tuple(self.task(key)) != values:
                        raise ValueError("Activity changed. Review before replacing the approved version.")
        finally:
            book.close()
        return digest

    def task(self, key):
        row = self.db.execute("SELECT * FROM tasks WHERE activity=?", (key,)).fetchone()
        if row is None:
            raise ValueError("Unknown activity")
        return row

    def latest(self, key, include_misses=False):
        condition = "" if include_misses else " AND status != 'missed'"
        return self.db.execute("SELECT * FROM replies WHERE activity=?" + condition +
                               " ORDER BY seq DESC LIMIT 1", (key,)).fetchone()

    def record(self, event, key, day, status, feedback="", reason="", actual=None, revised=None):
        """One event ID per attempt. A retry of the same write cannot append another answer."""
        self.task(key)
        if status not in STATES or not event.strip():
            raise ValueError("Check status and event ID")
        if actual and (status != "completed" or date.fromisoformat(actual) > day):
            raise ValueError("Only confirmed work can have a past or current completion date")
        if revised and (status not in {"partial", "postponed", "not_done", "planned"}
                        or date.fromisoformat(revised) < day):
            raise ValueError("Check revised date")
        if status == "postponed" and not revised:
            raise ValueError("Ask for the revised date or hold for review")
        if status != "missed" and not feedback.strip():
            raise ValueError("Capture the farmer's answer")
        action = {"review": "Agronomist review", "completed": "Closed",
                  "missed": "Unresolved - check retry policy"}.get(status, "Verify completion")
        values = (event, key, day.isoformat(), status, feedback, reason, actual, revised, action)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            old = self.db.execute("SELECT * FROM replies WHERE event=? AND activity=?",
                                  (event, key)).fetchone()
            if old:
                if tuple(old)[1:] != values:
                    raise ValueError("Conflicting replay")
                return
            prior = self.latest(key, True)
            if prior and (prior["recorded"] > day.isoformat() or prior["status"] in {"completed","review"}):
                raise ValueError("Stale or closed activity. Review manually.")
            self.db.execute("INSERT INTO replies VALUES (NULL,?,?,?,?,?,?,?,?,?)", values)

    def agenda(self, day):
        """One preview per farmer. Never initiate a retry or place a call here."""
        groups = {}
        for t in self.db.execute("SELECT * FROM tasks ORDER BY farmer,due,plot,activity"):
            key = t["activity"]
            last = self.latest(key, True)
            if last and (last["status"] in {"completed", "review", "missed"}
                         or last["recorded"] >= day.isoformat()):
                continue
            due = date.fromisoformat((last and last["revised"]) or t["due"])
            offset = (due - day).days
            if offset > 1 or (offset == 1 and last and last["status"] in {"planned","postponed"}):
                continue
            when = {-1: "yesterday", 0: "today", 1: "tomorrow"}.get(offset, "on " + due.isoformat())
            question = ("Will you be able to do this tomorrow?" if offset == 1 else
                        "Have you completed it, partly done it, or is it still pending?")
            prompt = f"Plot {t['plot']}, activity for {when}: {t['instruction']}. {question}"
            groups.setdefault(t["farmer"], []).append((due, key, prompt))
        return {f: [(k, p) for _, k, p in sorted(items)] for f, items in groups.items()}

    def export(self, digest):
        """Return new bytes. Preserve source cells and append separate response tabs."""
        row = self.db.execute("SELECT original FROM sources WHERE digest=?", (digest,)).fetchone()
        if not row:
            raise ValueError("Unknown workbook")
        from .append_results import append_results
        book = Workbook()
        book.remove(book.active)
        summary = book.create_sheet("Agrythm progress")
        log = book.create_sheet("Agrythm responses")
        for sheet in (summary, log):
            sheet.append(["Source", "Row", "Activity ID", "Farmer ID", "Plot", "Due", "Activity",
                          "Recorded", "Status", "Answer", "Reason", "Actual", "Revised", "Next action"])
            sheet.freeze_panes = "D2"
        for t in self.db.execute("SELECT * FROM tasks WHERE source=? ORDER BY tab,line", (digest,)):
            base = [t[k] for k in ("tab","line","activity","farmer","plot","due","instruction")]
            history = list(self.db.execute("SELECT * FROM replies WHERE activity=? ORDER BY seq",
                                           (t["activity"],)))
            for sheet, entries in ((log, history), (summary, history[-1:] or [None])):
                for entry in entries:
                    sheet.append(base + (list(entry)[3:] if entry else [None, "Awaiting response"]))
                    for cell in sheet[sheet.max_row]:
                        if isinstance(cell.value, str):
                            cell.data_type = "s"
        for sheet in (summary, log):
            sheet.auto_filter.ref = sheet.dimensions
            for column in sheet.columns:
                sheet.column_dimensions[column[0].column_letter].width = min(
                    55, max(len(str(c.value or "")) for c in column) + 3)
        output = io.BytesIO()
        book.save(output)
        return append_results(row[0], output.getvalue())


def demo():
    """Run against synthetic records only, in a fresh memory database."""
    day = date(2026, 12, 21)
    book = Workbook()
    book.active.title = "Example"
    book.active.column_dimensions["A"].width = 26
    book.active.column_dimensions["B"].width = 18
    book.active.append(["Demo activity", "Date"])
    rows = []
    for i, label in enumerate(["Field inspection", "Irrigation check", "Weed inspection"]):
        due = (day + timedelta(days=i-1)).isoformat()
        book.active.append([label, due])
        rows.append((f"A{i}", "Demo farmer", "190/1", due, label, "Example", i+2))
    buffer = io.BytesIO()
    book.save(buffer)
    store = FollowUps(":memory:")
    source = store.ingest(buffer.getvalue(), rows)
    print("21 December", store.agenda(day), sep="\n")
    store.record("call1", "A0", day, "completed", "Finished yesterday", actual="2026-12-20")
    store.record("call1", "A1", day, "planned", "This evening")
    store.record("call1", "A2", day, "planned", "Tomorrow morning")
    print("22 December", store.agenda(day + timedelta(days=1)), sep="\n")
    with Path("ACK132-demo.xlsx").open("xb") as out:
        out.write(store.export(source))
    print("Saved ACK132-demo.xlsx")
    store.db.close()


if __name__ == "__main__":
    demo()
