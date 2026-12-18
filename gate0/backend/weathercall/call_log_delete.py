"""Deleting call logs (user, 18 Dec 2026).

What is deleted for good: what was said (transcript, summary, the farmer's own words, the agent's checks on them) and the
log's line in Call Logs. What stays, unseen: that the call was made, its day, length and result. Without it the same farmer
could be rung twice on one day (Gate 0: never), and the money spent would look smaller than it is.

A call still waiting or on the phone is not deleted: cancel it first. When a deleted call rings again (a new attempt), its
log is shown again. A farmer's request to stop calls is never hidden by this: it still waits for a person."""
from __future__ import annotations

import re

BUSY = ("In Call", "In Queue", "Retrying", "Callback Scheduled")
KEPT = ("call_id", "event_ids", "farmer_id", "call_date", "created_at", "status", "duration_seconds", "retry_count", "is_test",
        "is_today", "direction", "has_inbound_callback", "messages_sent", "message_sent", "call_mode", "attempts_used", "max_attempts")
_SCHEMA = "CREATE TABLE IF NOT EXISTS dash_deleted_calls(call_id TEXT PRIMARY KEY, attempt_id TEXT, at TEXT, by_user TEXT);"


class DeletedCalls:
    def __init__(self, service):
        self.service, self.db, self.lock = service, service.db, service.lock
        with self.lock:
            self.db.executescript(_SCHEMA)
            self.db.commit()

    def _saved(self) -> dict[str, str]:
        with self.lock:
            return dict(self.db.execute("SELECT call_id, attempt_id FROM dash_deleted_calls").fetchall())

    def split(self, rows: list[dict]) -> tuple[list[dict], list[dict]]:
        """(the logs to show, the deleted ones with only what the cost and the day's count need)."""
        saved = self._saved()
        if not saved:
            return rows, []
        shown, gone = [], []
        for r in rows:
            if r["call_id"] not in saved:
                shown.append(r)
            elif r.get("status") in BUSY or (r.get("attempt_id") or "") != (saved[r["call_id"]] or ""):
                self._forget(_ids(r))                        # it rings again, or rang again: a new log
                shown.append(r)
            else:
                tries = [{k: a.get(k) for k in ("attempt_number", "status", "duration_seconds", "incoming", "direction")}
                         for a in r.get("attempts_log") or []]
                gone.append({**{k: r[k] for k in KEPT if k in r}, "attempts_log": tries, "deleted": True})
        return shown, gone

    def cases(self, cases: list[dict], rows) -> list[dict]:
        """The follow-up cases without those of deleted logs. rows() gives the call logs; asked only when one was deleted."""
        if not self._saved():
            return cases
        self.split(rows())
        saved = self._saved()
        return [c for c in cases if c.get("case_id") not in saved or c.get("stop_request")]

    def delete(self, ids: list[str], rows: list[dict], by: str = "") -> dict:
        """Deletes these logs. Returns {"deleted": [...], "kept": [{"call_id", "why"}]}; nothing raises for one bad id."""
        done, kept = [], []
        for cid in dict.fromkeys(str(i or "").strip() for i in ids):
            row = next((r for r in rows if r["call_id"] == cid or cid in (r.get("event_ids") or [])), None)
            if row is None:
                kept.append({"call_id": cid, "why": "not found, or deleted already"})
            elif row.get("status") in BUSY:
                kept.append({"call_id": cid, "why": "this call is still waiting or on the phone: cancel it first"})
            elif row["call_id"] not in done:
                self._wipe(row)
                stamp = self.service._now().isoformat(timespec="seconds")
                with self.lock:
                    for i in _ids(row):
                        self.db.execute("INSERT OR REPLACE INTO dash_deleted_calls(call_id, attempt_id, at, by_user) VALUES(?,?,?,?)",
                                        (i, row.get("attempt_id") or "", stamp, by[:80]))
                    self.db.commit()
                done.append(row["call_id"])
        return {"deleted": done, "kept": kept}

    def deleted_ids(self) -> list[str]:
        return sorted(self._saved())

    def _forget(self, ids: list[str]) -> None:
        with self.lock:
            for i in ids:
                self.db.execute("DELETE FROM dash_deleted_calls WHERE call_id=?", (i,))
            self.db.commit()

    def _wipe(self, row: dict) -> None:
        """Removes what was said on the call. The row itself stays (see the top of this file)."""
        cid = row["call_id"]
        test = re.match(r"TEST(\d+)-", cid)
        with self.lock:
            if row.get("event_ids"):
                for eid in row["event_ids"]:
                    self.db.execute("UPDATE visit_calls SET transcript='', summary='', farmer_issue='', weather='' WHERE event_id=?", (eid,))
                    self.db.execute("DELETE FROM advisory_decisions WHERE event_id=?", (eid,))
                    self.db.execute("DELETE FROM advisory_escalations WHERE event_id=?", (eid,))
            elif test:
                self.db.execute("UPDATE dash_tests SET transcript='', call_summary='' WHERE id=?", (int(test.group(1)),))
            elif cid.startswith("IN-"):
                self.db.execute("UPDATE dash_incoming SET note='' WHERE attempt_id=?", (cid[3:],))
            else:
                key = (row["farmer_id"], row["call_date"])
                self.db.execute("UPDATE dash_results SET transcript='', call_summary='' WHERE farmer_id=? AND call_date=?", key)
                self.db.execute("UPDATE dash_callbacks SET call_summary='' WHERE farmer_id=? AND source_date=?", key)
            self.db.commit()


def _ids(row: dict) -> list[str]:
    return list(dict.fromkeys([row["call_id"], *(row.get("event_ids") or [])]))
