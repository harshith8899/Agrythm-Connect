"""Record synthetic callback results in a private review snapshot; never dial or write to Drive."""
from datetime import date
from .activity_followup import STATES

CHECKS = {"unknown", "yes", "no"}
FIELDS = ("event_id", "activity_id", "recorded", "status", "answer", "reason",
          "actual", "revised", "bill", "receipt", "next_action")


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS activity_simulations (
        seq INTEGER PRIMARY KEY, snapshot TEXT NOT NULL, event_id TEXT NOT NULL,
        activity_id TEXT NOT NULL, recorded TEXT NOT NULL, status TEXT NOT NULL,
        answer TEXT NOT NULL, reason TEXT NOT NULL, actual TEXT, revised TEXT,
        bill TEXT NOT NULL, receipt TEXT NOT NULL, next_action TEXT NOT NULL,
        UNIQUE(snapshot,event_id,activity_id))""")


def history(db, snapshot):
    return [dict(zip(FIELDS, row)) for row in db.execute(
        "SELECT " + ",".join(FIELDS) + " FROM activity_simulations WHERE snapshot=? ORDER BY seq",
        (snapshot,))]


def _date(value, required=False):
    if value is None and not required:
        return None
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("Provide an ISO date (YYYY-MM-DD)")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("Provide an ISO date (YYYY-MM-DD)")
    return parsed


def record(db, report, body):
    if not isinstance(body, dict) or body.get("mode") != "simulation":
        raise ValueError("Only synthetic callback results are accepted")
    if body.get("snapshot") != report["snapshot"]:
        raise ValueError("Reopen the saved review before recording a response")
    def field(key, limit=2000, default=""):
        value = body.get(key, default)
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError("Invalid " + key)
        return value.strip()
    event, activity = field("event_id", 128), field("activity_id", 128)
    item = next((a for a in report["activities"] if a["id"] == activity), None)
    if not event or not item or not item["index"]:
        raise ValueError("Select a dated activity with a unique INDEX link")
    day = _date(body.get("recorded"), required=True)
    status, answer, reason = field("status", 32), field("answer"), field("reason")
    actual, revised = _date(body.get("actual") or None), _date(body.get("revised") or None)
    bill, receipt = field("bill", 16, "unknown"), field("receipt", 16, "unknown")
    if status not in STATES or bill not in CHECKS or receipt not in CHECKS:
        raise ValueError("Invalid response status, bill or receipt")
    if status == "missed":
        if any((answer, reason, actual, revised)) or bill != "unknown" or receipt != "unknown":
            raise ValueError("A missed call cannot confirm any farmer information")
    elif not answer:
        raise ValueError("Record the synthetic farmer answer")
    if status == "completed" and (actual is None or actual > day):
        raise ValueError("Completion requires an actual application date on or before the response date")
    if actual and (status != "completed" or actual > day):
        raise ValueError("Only confirmed completion can have an actual application date")
    if revised and (status not in {"partial", "postponed", "not_done", "planned"} or revised < day):
        raise ValueError("Check the revised application date")
    if status == "postponed" and not revised:
        raise ValueError("Provide a revised application date or mark for review")
    action = {"completed": "Closed", "review": "Agronomist review",
              "missed": "Unresolved - check retry policy"}.get(status, "Verify completion")
    values = (event, activity, day.isoformat(), status, answer, reason,
              actual.isoformat() if actual else None, revised.isoformat() if revised else None,
              bill, receipt, action)
    snapshot = report["snapshot"]
    # The caller owns this transaction; serialize reads and writes before comparing replays.
    db.execute("BEGIN IMMEDIATE")
    prior = db.execute("SELECT " + ",".join(FIELDS) +
        " FROM activity_simulations WHERE snapshot=? AND event_id=? AND activity_id=?",
        (snapshot, event, activity)).fetchone()
    if prior:
        if tuple(prior) != values:
            raise ValueError("Conflicting event replay")
        return
    last = db.execute("""SELECT recorded,status FROM activity_simulations
        WHERE snapshot=? AND activity_id=? ORDER BY seq DESC LIMIT 1""",
        (snapshot, activity)).fetchone()
    if last and (last[0] > day.isoformat() or last[1] in ("completed", "review")):
        raise ValueError("Stale or closed activity; use a separate review")
    db.execute("INSERT INTO activity_simulations(snapshot," + ",".join(FIELDS) +
        ") VALUES (" + ",".join("?" for _ in range(len(FIELDS)+1)) + ")", (snapshot, *values))
