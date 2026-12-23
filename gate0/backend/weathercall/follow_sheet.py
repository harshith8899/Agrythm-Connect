"""What each farmer said, back in the agronomist's Google Sheet (CEO, 23 Dec 2026): when he will do it, and whether he did.

One line per advisory in a tab of our own, "Agrythm calls". The agronomist's own tabs are never written to: beside his product
tables there are other charts, and a column added there could land on them. A line is found again by its call number, so the tab
may be sorted and columns may be added to the right. Real calls only; no phone number and no price is ever written.

A line is marked 'due' when its call ends (visits._sheet_due) and written on the next tick. While the sheet is not connected or
Google does not answer, it stays due: nothing is lost and no call waits for it."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from .visits import WAITING

TAB = "Agrythm calls"
HEADER = ["Call no.", "Farmer", "Village", "Plot", "Advice given on", "Understood", "Will do it on", "Done?", "Done on",
          "Problem or reason", "Next call", "Last update"]
AGAIN = timedelta(minutes=10)            # after an error
MOST = 200                               # lines per tick


def _json(text) -> dict:
    try:
        got = json.loads(text) if text else {}
        return got if isinstance(got, dict) else {}
    except ValueError:
        return {}


def _when(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y %H:%M")
    except (TypeError, ValueError):
        return ""


def line(visits, event_id: str) -> list[str] | None:
    """The line of one advisory, from its call and the follow-up calls about it. None: nothing to write."""
    cols = ("event_id", "farmer_id", "farmer_name", "status", "understood", "farmer_issue", "spray", "packet", "updated_at", "about",
            "next_try_at", "one_way", "next_action")
    get = "SELECT " + ", ".join(cols) + " FROM visit_calls WHERE COALESCE(simulated, 0)=0 AND "
    with visits.lock:
        r = visits.db.execute(get + "event_id=?", (event_id,)).fetchone()
        if not r:
            return None
        adv = dict(zip(cols, r))
        lead = _json(adv["about"]).get("lead") or event_id           # told in the call of another plot: asked about in that one too
        checks = [dict(zip(cols, x)) for x in visits.db.execute(
            get + "(event_id=? OR event_id=? OR event_id=?) ORDER BY received_at, event_id",
            tuple(f"SC-{lead}{n}" for n in ("", "-2", "-3"))).fetchall()]
    packet, told = _json(adv["packet"]), _json(adv["spray"])
    said = [_json(c["spray"]) for c in checks]
    planned = next((s["planned_spray_at"] for s in reversed([told, *said]) if s.get("planned_spray_at")), "")
    done = next((s["done"] for s in reversed(said) if s.get("done")), "")
    last = next((s for s in reversed(said) if s.get("done")), {})
    waiting = next((c for c in reversed(checks) if c["status"] in (WAITING, "retrying")), None)
    rung = [c for c in checks if c["status"] not in (WAITING, "retrying", "cancelled", "calling")]
    state = {"yes": "Yes", "no": "Not yet"}.get(done) or (
        "" if waiting or not rung else "Not reached" if rung[-1]["status"] != "completed" else "Not clear")
    problem = [adv["farmer_issue"], *(c["farmer_issue"] for c in checks), last.get("deviation"), last.get("spray_notes"),
               (last.get("barrier") or "").replace("_", " ") if done == "no" else ""]
    heard = adv["status"] == "completed"
    return [event_id, packet.get("name") or adv["farmer_name"] or "", packet.get("place") or "", packet.get("plot") or "",
            _when(adv["updated_at"]) if heard else "Not reached",
            ("Not asked (one-way)" if adv["one_way"] else {"yes": "Yes", "after_repeat": "Yes, after repeating", "no": "No"}.get(adv["understood"] or "", ""))
            if heard else "",
            planned, state, last.get("spray_time") or "", "; ".join(dict.fromkeys(str(p).strip() for p in problem if p and str(p).strip()))[:500],
            _when(waiting["next_try_at"]) if waiting else "", _when(max(x["updated_at"] or "" for x in (adv, *checks)))]


def push(visits) -> int:
    """Writes the lines that are due. Never raises; returns how many were written."""
    sheet, now = visits.sheet, visits._now()
    if sheet is None or not sheet.ready or now < getattr(visits, "_sheet_not_before", now):
        return 0
    with visits.lock:
        due = [r[0] for r in visits.db.execute("SELECT event_id FROM visit_calls WHERE sheet='due' AND status NOT IN "
                                               "('calling','waiting','retrying','received') ORDER BY updated_at LIMIT ?", (MOST,)).fetchall()]
    if not due:
        return 0
    try:
        lines = [x for x in (line(visits, e) for e in due) if x]
        if lines:
            sheet.upsert(TAB, HEADER, lines)
    except Exception as exc:                                         # a SheetError says what to do, and never shows the key
        visits._sheet_not_before = now + AGAIN
        why = str(exc) if type(exc).__name__ == "SheetError" else type(exc).__name__
        if why != getattr(visits, "_sheet_error", ""):               # once, not every 10 minutes
            visits._sheet_error = why
            visits._service._alert("sheet_not_updated", "", f"The answers of the calls are not in the Google Sheet yet: {why}")
        return 0
    visits._sheet_error = ""
    with visits.lock:
        for e in due:
            visits.db.execute("UPDATE visit_calls SET sheet='sent' WHERE event_id=? AND sheet='due'", (e,))
        visits.db.commit()
    return len(lines)
