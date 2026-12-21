"""Private ACK-132 workbook review. Saving a snapshot creates no dialler jobs."""
import io
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from openpyxl import Workbook

from .activity_upload import inspect_upload
from .append_results import append_results

PREFIX = "/api/activities/"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def database_path(target):
    override = os.getenv("ACK132_REVIEW_DB")
    if override:
        return Path(override)
    if not target or str(target) == ":memory:" or ":" + "//" in str(target):
        return None
    return Path(str(target) + ".activities.sqlite")


def review_copy(raw, report):
    book = Workbook()
    sheet = book.active
    sheet.title = "Agrythm progress"
    sheet.append(["Sheet number", "Source rows", "INDEX row", "Activity ID", "Due",
                  "Method", "Status", "Checks required"])
    for item in report["activities"]:
        sheet.append([item["tab"], ", ".join(map(str, item["lines"])), item["index"],
                      item["id"], item["date"], item["method"], "Held for review",
                      ", ".join(item["needs"])])
        sheet.cell(sheet.max_row, 6).data_type = "s"
    for tab, line, reason in report["review"]:
        sheet.append([tab or "INDEX", line or None, None, None, None, None, "Review issue", reason])
    log = book.create_sheet("Agrythm responses")
    log.append(["Activity ID", "Recorded", "Status", "Answer", "Reason", "Actual", "Revised", "Next action"])
    for ws in book:
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for key, width in zip("ABCDEFGH", (24, 18, 16, 26, 18, 28, 21, 65)):
            ws.column_dimensions[key].width = width
    output = io.BytesIO()
    book.save(output)
    return append_results(raw, output.getvalue())


def review_request(handler, action, user, target, limit, file_type):
    if not user or not user[1]:
        return handler._send(403, {"error": "Administrator access required"})
    try:
        if action == "inspect":
            return handler._send(*inspect_upload(handler, "ops_manager", limit))
        if action not in ("save", "current", "download"):
            return handler._send(404, {"error": "Unknown review action"})
        path = database_path(target)
        if path is None:
            return handler._send(503, {"error": "Configure ACK132_REVIEW_DB on persistent private storage"})
        if action == "save":
            size = int(handler.headers.get("Content-Length", "0"))
            if not 0 < size <= limit:
                return handler._send(413, {"error": "Select an XLSX file up to 2 MiB"})
            raw = handler.rfile.read(size)
            from types import SimpleNamespace
            status, report = inspect_upload(SimpleNamespace(headers=handler.headers,
                                           rfile=io.BytesIO(raw)), "ops_manager", limit)
            if status != 200:
                return handler._send(status, report)
            if report["snapshot"] != handler.headers.get("X-Activity-Snapshot"):
                return handler._send(409, {"error": "Preview this workbook again before saving"})
            review_copy(raw, report)  # reject previous outputs before storing
        path.touch(mode=0o600, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS activity_review (
                slot INTEGER PRIMARY KEY CHECK(slot=1), digest TEXT NOT NULL,
                source BLOB NOT NULL, report TEXT NOT NULL, actor TEXT NOT NULL,
                created TEXT DEFAULT CURRENT_TIMESTAMP)""")
            if action == "save":
                db.execute("INSERT OR IGNORE INTO activity_review(slot,digest,source,report,actor) VALUES(1,?,?,?,?)",
                           (report["snapshot"], raw, json.dumps(report), user[0]))
            row = db.execute("SELECT digest,report,created FROM activity_review WHERE slot=1").fetchone()
            if not row:
                return handler._send(404, {"error": "No workbook saved yet"})
            if action == "save" and row[0] != report["snapshot"]:
                return handler._send(409, {"error": "A different workbook is saved. Review changes before replacement."})
            saved = json.loads(row[1])
            if action == "download":
                data = db.execute("SELECT source FROM activity_review WHERE slot=1").fetchone()[0]
                output = review_copy(data, saved)
            db.commit()
        if action == "download":
            return handler._send_file(file_type(output, "Agrythm-review.xlsx", MIME))
        return handler._send(200, dict(saved, saved_at=row[2]))
    except (sqlite3.Error, OSError):
        return handler._send(503, {"error": "Review storage unavailable"})
    except Exception:
        return handler._send(400, {"error": "Use the original XLSX workbook with an INDEX tab"})
