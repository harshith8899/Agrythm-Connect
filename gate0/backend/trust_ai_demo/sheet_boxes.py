"""Fetch puts the agronomist's sheet in each farmer's own box, as a draft; Trigger calls what is in the boxes (user, 26 Dec 2026).

What was read for a farmer is kept in mock_settings ('sheet:<farmer_id>'): the advisory with its name ('4th Advisory, 26 December') and the
newest visit. The box is the truth: a correction made there is what is called, and Fetch never writes over one by itself."""
import json
from datetime import datetime, timedelta

from sheet_import import opens_once
from weathercall import product_script
from weathercall.call_packet import visit_max_age_days

AGAIN = "Already approved and sent. He would be called again."
OLD_DATE = "It was advised for "


def _label(title: str, day: str) -> str:
    on = datetime.strptime(day, "%Y-%m-%d") if day else None
    return ", ".join(x for x in (str(title or "").strip() or "Advisory", f"{on.day} {on:%B}" if on else "") if x)


class SheetBoxes:
    # -- what was read for a farmer --------------------------------------------------------------------------------------
    def _sheet_kept(self, fid: str) -> dict:
        row = self._one("SELECT v FROM mock_settings WHERE k=?", (f"sheet:{fid}",))
        return json.loads(row["v"]) if row else {}

    def _keep_sheet(self, fid: str, kept: dict) -> None:
        self._exec("INSERT INTO mock_settings(k, v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                   (f"sheet:{fid}", json.dumps(kept, ensure_ascii=False)))

    def _forget_sheet(self, fid: str) -> None:
        self._exec("DELETE FROM mock_settings WHERE k=?", (f"sheet:{fid}",))

    def _box_key(self, rx: dict | None) -> str:
        """The products and words of an advisory, to see whether two are the same. '' when there is nothing in it."""
        rx = rx or {}
        items, notes = rx.get("items") or [], str(rx.get("notes") or "").strip()
        return json.dumps([rx.get("kind") or "product", [self._step_key(i) for i in items], notes], ensure_ascii=False) if items or notes else ""

    def _advisory_state(self, adv: dict | None, rx: dict | None) -> str:
        """empty: no products in the sheet yet; waiting: the box has something else; approved; changed: corrected here; check: it has
        alerts; ready."""
        if not adv:
            return ""
        if not adv["steps"]:
            return "empty"
        if not adv.get("placed"):
            return "waiting"
        if (rx or {}).get("status") == "approved":
            return "approved"
        if self._box_key(rx) != adv.get("box"):              # corrected here: the alerts of the sheet are about other words
            return "changed"
        return "check" if self._sheet_alerts(adv) else "ready"

    def _list_label(self, adv: dict | None, row: dict | None) -> dict | None:
        """The advisory's name and state for the farmer list, from the rows it has read already."""
        if not adv:
            return None
        rx = row and {**row, "items": json.loads(row["items"] or "[]"), "kind": "custom" if row["kind"] == "custom" else "product"}
        return {"label": _label(adv["title"], adv["date"]), "state": self._advisory_state(adv, rx)}

    def _sheet_alerts(self, adv: dict) -> list[str]:
        late = adv.get("advised_for") and adv["advised_for"] < self._now().date().isoformat()
        older = [f"This is an older advisory. The newest in the sheet is the {adv['newest']['label']}."] if adv.get("newest") else []
        return [*older, *adv["alerts"], *([f"{OLD_DATE}{adv['advised_for']}, which has passed."] if late else [])]

    def _days_ago(self, day: str) -> int:
        return (self._now().date() - datetime.strptime(day, "%Y-%m-%d").date()).days

    def _visit_told(self, fid: str, day: str) -> bool:
        """Whether the visit of this day is recorded and sent, not only while calls were simulated and they are real now."""
        if not self._one("SELECT visit_id FROM visits WHERE farmer_id=? AND visited_on=? AND status='done'", (fid, day)):
            return False
        sent = [e for e in self._logged("mock_trust_ai_events", fid) if e.get("type") == "visit_completed" and str(e.get("occurred_at"))[:10] == day]
        now = self._calls_simulated()
        return not (sent and now is not None and all(e.get("simulated", now) is not now for e in sent))

    def _call_not_finished(self, fid: str, rx: dict) -> bool:
        """The approved version is still to be called: a new draft would take it away from that call."""
        since = (self._now() - timedelta(days=1)).isoformat(timespec="seconds")
        done = {o.get("event_id") for o in self._logged("mock_trust_ai_outcomes", fid)}
        return rx.get("status") == "approved" and any(
            e.get("type") == "prescription_approved" and e.get("prescription_version") == rx.get("version") and str(e.get("occurred_at")) > since
            and e.get("event_id") not in done for e in self._logged("mock_trust_ai_events", fid))

    def sheet_box(self, fid: str, rec: dict | None = None, *, choices: bool = True) -> dict | None:
        """What the page shows of the sheet for this farmer. choices: with the other visits that can be chosen."""
        kept = self._sheet_kept(fid)
        if not kept:
            return None
        rec = rec or self._record(fid)
        rx, adv, visit = rec["prescription"] or {}, kept.get("advisory"), kept.get("visit")
        out = {"read_at": kept.get("read_at", ""), "advisory": None, "visit": None}
        if adv:
            state = self._advisory_state(adv, rx)
            again = state == "approved" and self._told_in_the_other_mode(fid, rx)
            alerts = [] if state in ("empty", "waiting") else [AGAIN] if state == "approved" and not again else self._sheet_alerts(adv if state == "check" else {**adv, "alerts": []}) if state != "approved" else []
            out["advisory"] = {"label": _label(adv["title"], adv["date"]), "date": adv["date"], "state": state, "alerts": alerts, "again": again,
                               "choices": [{"id": self._sheet_id(x), "label": _label(x["title"], x["date"]), "products": len(x["steps"])} for x in kept.get("all") or []],
                               "chosen": self._sheet_id(adv), "notes": adv["notes"], "version": rx.get("version") or 0, "spoken": rx.get("spoken") or "",
                               "needs_script": bool(state in ("ready", "check", "changed", "approved") and rx.get("kind") != "custom" and rx.get("recommendation")
                                                    and rx.get("items") and not rx.get("spoken") and self.scripts_on())}
        if visit:
            shut = lambda d: "recorded" if self._visit_told(fid, d) else "late" if self._days_ago(d) > visit_max_age_days() else ""      # noqa: E731
            state = shut(visit["date"]) or ("waiting" if not visit.get("placed") else "ready" if rec["draft_observation"].strip() == visit["text"] else "changed")
            out["visit"] = {"date": visit["date"], "label": _label("", visit["date"]).split(", ")[1], "state": state,
                            "old": self._days_ago(visit["date"]) > 1 or bool(visit.get("newest")), "text": rec["draft_observation"],
                            "newest": _label("", visit["newest"]["date"]).split(", ")[1] if visit.get("newest") else ""}
            if choices:
                out["visit"]["choices"] = [{"date": d, "label": _label("", d).split(", ")[1], "shut": shut(d)} for d in (x["date"] for x in kept.get("visits") or [])]
        return out

    # -- Fetch -----------------------------------------------------------------------------------------------------------
    def _may_fetch(self, role: str, actor: str) -> str:
        r = str(role or "").strip().lower()
        if r not in ("", "admin", "agronomist"):
            raise PermissionError("Only Admin and agronomists can fetch from the agronomist's sheet")
        if r == "agronomist" and not str(actor or "").strip():
            raise PermissionError("choose the agronomist first")
        return r

    @opens_once
    def fetch_sheet(self, data: bytes | None = None, *, farmer_id: str = "", unsaved: dict | None = None, role: str = "", actor: str = "") -> dict:
        """'Fetch': the newest advisory and observations of the sheet, each put in its farmer's box as a draft. Nothing is approved and
        nobody is called. farmer_id: only this one; an agronomist: only his own farmers. unsaved: {'advisory': [...], 'visit': [...]},
        the farmers whose box has something typed on the page and not saved: it is not written over."""
        r = self._may_fetch(role, actor)
        if farmer_id:
            self._authorize(farmer_id, role=role, actor=actor, write_kind="advisory")
        mine = {f["farmer_id"] for f in self.summaries(role=role, actor=actor)}
        data = data or self.sheet.download()
        visits, advisories = self.sheet_visits(data, every=True), self.sheet_advisories(data, every=True)["advisories"]
        typed = {k: set(v) if isinstance(v := (unsaved or {}).get(k), list) else set() for k in ("advisory", "visit")}
        found: dict[str, dict] = {}
        for what, rows in (("advisory", advisories), ("visit", visits)):
            for x in rows:
                if x["farmer_id"] in mine and (not farmer_id or x["farmer_id"] == farmer_id):
                    one = found.setdefault(x["farmer_id"], {})
                    one.setdefault(what, x)                  # the newest is first
                    if what == "visit":
                        one.setdefault("visits", []).append({"date": x["date"], "text": str(x["observations"]).strip()[:2000]})
        for fid, got in found.items():
            with self.lock:
                kept = self._sheet_kept(fid)
                rec = self._record(fid)
                new = {"read_at": self._stamp(), "advisory": None, "visit": None}
                if a := got.get("advisory"):
                    new["all"] = [self._from_sheet(x) for x in (a, *a["older"])]
                    was = kept.get("advisory") or {}
                    # an older one was chosen, and the sheet has no newer one since: the choice stays
                    one = next((x for x in new["all"] if self._sheet_id(x) == self._sheet_id(was)), None) if (
                        was.get("newest") and was["newest"] == self._newest(new["all"])) else None
                    new["advisory"] = self._put_advisory(fid, rec, {**one, "newest": was["newest"]} if one else new["all"][0], was, fid in typed["advisory"])
                    if new["advisory"]["placed"]:
                        self._drop_old_script(fid)
                if every := got.get("visits"):
                    new["visits"], was = every, kept.get("visit") or {}
                    one = next((x for x in every if x["date"] == was.get("date")), None) if (
                        was.get("newest") and was["newest"] == every[0] and not self._visit_told(fid, was["date"])) else None
                    new["visit"] = self._put_visit(fid, rec, {**one, "newest": was["newest"]} if one else every[0], was, fid in typed["visit"])
                self._keep_sheet(fid, new)
        gone = [] if r == "agronomist" or farmer_id else [{"name": x["name"], "plot": x["plot"], "why": x["blocked"]} for x in advisories if not x["farmer_id"]]
        return {**self.sheet_boxes(role=role, actor=actor, only=list(found)), "not_here": gone, "found": len(found)}

    def _from_sheet(self, a: dict) -> dict:
        unsaid = [n for n in a["notes"] if any(n.startswith(f"{x} is not said") for x in a["not_said"])]
        return {"title": a["title"], "date": a["date"], "advised_for": a["advised_for"], "steps": a["steps"], "notes": [n for n in a["notes"] if n not in unsaid],
                "alerts": [x for x in a["alerts"] if x != AGAIN and not x.startswith(OLD_DATE)] + unsaid,
                "key": self._box_key({"items": a["steps"]}), "box": "", "placed": False}

    def _sheet_id(self, adv: dict) -> str:
        return f"{adv.get('title', '')}|{adv.get('date', '')}"

    def _newest(self, every: list[dict]) -> dict:
        return {"label": _label(every[0]["title"], every[0]["date"]), "key": every[0]["key"]}

    def _put_advisory(self, fid: str, rec: dict, a: dict, was: dict, typed: bool) -> dict:
        rx, adv = rec["prescription"] or {}, a
        if not a["steps"]:
            return adv
        box = self._box_key(rx)
        if box == adv["key"]:                                # the same is in the box already
            return {**adv, "box": box, "placed": True}
        if was.get("placed") and was.get("key") == adv["key"]:          # nothing new in the sheet; the box was corrected here, or cut to size
            return {**adv, "box": was["box"], "placed": True}
        same_as_read = bool(was.get("placed")) and box == was.get("box")
        older = rx.get("status") == "approved" and str(a["date"]) > str(rx.get("approved_on") or "")
        if typed or (box and not same_as_read and not older) or self._call_not_finished(fid, rx):
            return adv
        return self._place_advisory(fid, adv)

    def _drop_old_script(self, fid: str) -> None:
        """A script written before a product got its present name is written again: it could not be approved."""
        rec = self._record(fid)
        rx = rec["prescription"] or {}
        if (rx.get("status") == "draft" and rx.get("kind") != "custom" and rx.get("recommendation") and rx.get("spoken")
                and product_script.problem(self.product_names.named(rx["items"]), rx["notes"], rx["spoken"], rec["language"], self._now().date())):
            self.save_advisory(fid, rx["items"], rx["notes"], spoken="")

    def _place_advisory(self, fid: str, adv: dict) -> dict:
        return {**adv, "box": self._box_key(self.save_advisory(fid, adv["steps"], "", recommendation=True, spoken="")), "placed": True}

    def _put_visit(self, fid: str, rec: dict, v: dict, was: dict, typed: bool) -> dict:
        text, visit = v["text"], {**v, "placed": False}
        now = rec["draft_observation"].strip()
        if now == text or (was.get("placed") and (was.get("date"), was.get("text")) == (visit["date"], text)):
            return {**visit, "placed": True}
        if self._visit_told(fid, v["date"]):
            return visit
        last = self._visits(fid)
        if typed or (now and now != str(was.get("text") or "") and not (last and now == last[-1]["observations"].strip())):
            return visit
        return self._place_visit(fid, visit)

    def _place_visit(self, fid: str, visit: dict) -> dict:
        self._exec("INSERT INTO mock_advisory_meta(farmer_id, diagnosis, draft_observation, updated_at) VALUES(?,?,?,?) "
                   "ON CONFLICT(farmer_id) DO UPDATE SET draft_observation=excluded.draft_observation, updated_at=excluded.updated_at",
                   (fid, "", visit["text"], self._stamp()))
        return {**visit, "placed": True}

    def take_from_sheet(self, fid: str, what: str = "advisory", *, pick: str = "", role: str = "", actor: str = "") -> dict:
        """'Use the sheet's': what Fetch read and did not put in the box, because something else was there. pick: another advisory
        or visit (its date) of the sheet, an older one or the newest again (user, 26 Dec 2026)."""
        self._may_fetch(role, actor)
        self._authorize(fid, role=role, actor=actor, write_kind="advisory")
        with self.lock:
            kept = self._sheet_kept(fid)
            one = kept.get(what) if what in ("advisory", "visit") else None
            if what == "advisory" and pick:
                n, one = next(((n, x) for n, x in enumerate(kept.get("all") or []) if self._sheet_id(x) == pick), (0, None))
                if one and not one["steps"]:
                    raise ValueError(f"{_label(one['title'], one['date'])} has no products in the sheet yet.")
                one = one and {**one, **({"newest": self._newest(kept["all"])} if n else {})}
            if what == "visit" and pick:
                n, one = next(((n, x) for n, x in enumerate(kept.get("visits") or []) if x["date"] == pick), (0, None))
                if one and self._visit_told(fid, pick):
                    raise ValueError("This visit is already recorded and sent.")
                if one and self._days_ago(pick) > visit_max_age_days():
                    raise ValueError("This visit is too long ago to call about.")
                one = one and {**one, **({"newest": kept["visits"][0]} if n else {})}
            if not one or (what == "advisory" and not one["steps"]):
                raise ValueError("There is nothing from the sheet for this farmer. Press Fetch first.")
            kept[what] = self._place_advisory(fid, one) if what == "advisory" else self._place_visit(fid, one)
            self._keep_sheet(fid, kept)
        return self.sheet_box(fid)

    def sheet_boxes(self, *, role: str = "", actor: str = "", only: list | None = None) -> dict:
        """Every farmer with something from the sheet, and how his box stands now. Read from here, not from the sheet."""
        self._may_fetch(role, actor)
        kept = {r["k"].split(":", 1)[1] for r in self._rows("SELECT k FROM mock_settings WHERE k LIKE 'sheet:%'")}
        real = self._calls_simulated() is False
        out = []
        for f in self.summaries(role=role, actor=actor):
            if f["farmer_id"] not in kept or (only is not None and f["farmer_id"] not in only):
                continue
            out.append({"farmer_id": f["farmer_id"], "name": f["name"], "village": f["village"], "plot": f["plot"],
                        "blocked": "No phone number." if real and not f["has_phone"] else "", **self.sheet_box(f["farmer_id"], choices=False)})
        return {"farmers": out, "real": real}

    # -- Trigger ---------------------------------------------------------------------------------------------------------
    def trigger_boxes(self, visits: list, advisories: list, approved_by: str = "", *, role: str = "", actor: str = "",
                      alerts: dict | None = None, versions: dict | None = None) -> dict:
        """'Trigger': the observations in the chosen boxes are recorded and the advisories approved, as they are in the box now, and all
        are called at the same moment. A farmer with both is told both in one call. alerts: those the person saw when choosing to call
        anyway; versions: of the advisories that were shown. What is new since then stops that call, with the reason."""
        visits, advisories = ([str(x) for x in dict.fromkeys(w)] if isinstance(w, list) else [] for w in (visits, advisories))
        if not 0 < len(visits) + len(advisories) <= 200:
            raise ValueError("choose at least one farmer")
        at = (self._now() + timedelta(seconds=30 + 5 * (len(visits) + len(advisories)))).isoformat(timespec="seconds")
        rows = {f["farmer_id"]: f for f in self.sheet_boxes(role=role, actor=actor)["farmers"]}
        called, left_out = [], []
        for what, fid in [("observations", x) for x in visits] + [("advisory", x) for x in advisories]:
            row = rows.get(fid) or {}
            who = {"farmer_id": fid, "name": row.get("name") or fid, "plot": row.get("plot") or "", "what": what}
            try:
                why = row.get("blocked") or (self._call_visit(fid, row, at, role, actor) if what == "observations" else
                                             self._call_advisory(fid, row, at, approved_by, role, actor, (alerts or {}).get(fid), (versions or {}).get(fid)))
            except (ValueError, KeyError, PermissionError) as exc:
                why = str(exc)
            (left_out.append({**who, "why": why}) if why else called.append(who))
        rings_at = getattr(self.demo_mode, "rings_at", None)         # outside the calling hours: their next start (24 Dec 2026)
        waits = rings_at(datetime.fromisoformat(at)).isoformat(timespec="seconds") if called and rings_at else at
        return {"called": called, "left_out": left_out, "call_at": at if called else "", "real": self._calls_simulated() is False,
                "waits_until": waits if waits != at else ""}

    def _call_visit(self, fid: str, row: dict, at: str, role: str, actor: str) -> str:
        v = row.get("visit")
        why = ("There are no observations from the sheet for this farmer." if not v else
               {"recorded": "Already recorded and sent.", "late": "The visit is too long ago to call about.",
                "waiting": "The Visit box has something else than the sheet. Open the farmer."}.get(v["state"], ""))
        if not why and not v["text"].strip():
            why = "The Visit box is empty."
        if not why:
            self.complete_visit(fid, "", v["text"], role=role, actor=actor, visit_date=v["date"], call_at=at)
        return why

    def _call_advisory(self, fid: str, row: dict, at: str, by: str, role: str, actor: str, seen, version) -> str:
        a = row.get("advisory")
        seen = [str(x) for x in seen] if isinstance(seen, list) else []
        if not a:
            return "There is no advisory from the sheet for this farmer."
        if a["state"] == "empty":
            return f"{a['label']} has no products in the sheet yet."
        if a["state"] == "waiting":
            return "The box has something else than the sheet. Open the farmer."
        if version is not None and version != a["version"]:
            return "The advisory was changed after the list was shown. Look at it again."
        if new := [x for x in a["alerts"] if x not in seen]:
            return " ".join(new)
        rx = self._record(fid)["prescription"]
        if a["state"] == "approved" and not a["again"]:      # Connect calls once for each version
            self._check_script(self._record(fid))
            self._exec("UPDATE advisories SET status='draft', version=version+1 WHERE advisory_id=?", (rx["prescription_id"],))
        self.approve_advisory(fid, by, role=role, actor=actor, call_at=at, alerts=a["alerts"] or None)
        return ""
