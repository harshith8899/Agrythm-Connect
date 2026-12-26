"""Farmers and plots from an agronomist's Excel workbook (user, 17 Dec 2026), until the real Trust AI gives them.

The workbook has an INDEX sheet (Sl No., Farmer Name, Survey No, Hissa No, Village, In Acre, Phone No., Language, Age) and one
sheet per plot, linked from the farmer's name in INDEX. Each plot sheet starts with the soil test (row 1 the nutrients, row 2
the values), then the crop (Watermelon), its variety, the planting date, and the field work (basal dose, drenching, drip,
fertigation, sprays) with dates.

Every row with details is imported, whatever its colour (user, 19 Dec 2026), or only the Sl No. typed. The name, phone number,
language and village are needed: a row without one is still imported, with what is missing flagged. A farmer with two plots is two rows with the same name and
phone, told apart by survey and hissa number: each plot becomes its own record, and Connect calls the farmer once for all of
them. Every farmer held has agreed to be called (user, 17 Dec 2026): there is no consent column. Nothing here is ever logged
or written anywhere but the farmer tables; the phone number leaves this module only in the preview, for the Admin who checks it.
"""
from __future__ import annotations

import difflib
import functools
import io
import re
import threading
import zipfile
from datetime import date, datetime

LANG = {"kannada": "kn", "telugu": "te", "hindi": "hi", "english": "en", "kn": "kn", "te": "te", "hi": "hi", "en": "en"}
HEADERS = {"sl": ("sl no", "sl", "s no", "sno"), "name": ("farmer name", "name", "farmer / plot", "farmer/plot", "farmer"), "survey": ("survey no", "survey"),
           "hissa": ("hissa no", "hissa"), "village": ("village",), "acres": ("in acre", "acres", "acre", "area"),
           "phone": ("phone no", "phone", "mobile", "phone number", "mobile number"), "language": ("language",),
           "district": ("district", "dist"), "state": ("state",)}
NEEDED = ("name", "phone", "language", "village")          # what every farmer must have (user, 19 Dec 2026)
STEPS = re.compile(r"(spray|drench|drip|basal|fertig)", re.I)
SOIL = ("Ph", "EC", "O.C", "N", "P", "K", "S", "Zn", "B", "Fe", "Mn", "Cu")


def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v).split())


def _phone(v) -> str:
    """A 10-digit Indian mobile, or "" (Excel keeps numbers as floats: 9876543210.0)."""
    d = re.sub(r"\D", "", _txt(v))
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    if len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return d if len(d) == 10 and d[0] in "6789" else ""


def _columns(ws) -> dict[str, int]:
    found = {}
    for c in ws[1]:
        h = _txt(c.value).lower().rstrip(".").strip()
        for key, names in HEADERS.items():
            if key not in found and h in names:
                found[key] = c.column
    missing = [k for k in ("name", "village", "phone") if k not in found]
    if missing:
        raise ValueError(f"the INDEX sheet has no {', '.join(missing)} column")
    return found


def _linked(wb, cell) -> str:
    """The sheet a farmer's name links to, or ""."""
    link = (cell.hyperlink.location if cell.hyperlink else "") or ""
    title = link.split("!")[0].strip("'") if link else ""
    return title if title in wb.sheetnames and title != "INDEX" else ""


PLOT = re.compile(r"\s*[-\u2013\u2014,(]?\s*\bplot\s*(?:no\.?\s*)?(\d+)\)?\s*$", re.I)


def _name_and_plot(text: str) -> tuple[str, str]:
    """'Ravi Kumar \u2014 Plot 2' (the INDEX since 26 Dec 2026): the name the farmer is greeted with, and which plot it is."""
    m = PLOT.search(text)
    return (text[:m.start()].strip(), str(int(m[1]))) if m and m.start() else (text, "")


def _sheet_for(wb, cell, name: str, used: set[str], plot: str = ""):
    """The plot's sheet: the one the name links to; else the one that has more than half of the name's words (a letter may differ)
    and not another plot's number. A shared surname is not enough, and of two that fit alike none is taken: a wrong sheet
    would tell one farmer the products of another."""
    title = _linked(wb, cell)
    if title:
        return wb[title]
    words = {w.lower() for w in re.findall(r"[A-Za-z]{3,}", name)}
    alike = lambda a, b: a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8      # noqa: E731
    fits = []
    for t in wb.sheetnames:
        if t == "INDEX" or t in used:
            continue
        numbers = {str(int(n)) for n in re.findall(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\b", t, re.I)}
        if plot and numbers and plot not in numbers:
            continue
        there = [w.lower() for w in re.findall(r"[A-Za-z]{3,}", t)]
        hit = frozenset(w for w in words if any(alike(w, x) for x in there))
        if 2 * len(hit) > len(words):
            fits.append((len(hit), sum(w in there for w in words), bool(plot and plot in numbers), t))
    if not fits:
        return None
    best = max(f[:3] for f in fits)
    same = [f[3] for f in fits if f[:3] == best]
    return wb[same[0]] if len(same) == 1 else None


def _plot_details(ws, today: date) -> dict:
    """What a plot sheet says: crop, variety, planting date, soil test and the field work done since planting."""
    rows = [[c.value for c in r] for r in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 400))]
    label = lambda r: _txt(r[0]) if r else ""
    out = {"crop": "", "variety": "", "planted": "", "soil": "", "spacing": "", "steps": []}
    head = [_txt(v) for v in (rows[0] if rows else [])]
    vals = rows[1] if len(rows) > 1 else []
    soil = [f"{h} {_txt(vals[i])}" for i, h in enumerate(head) if h in SOIL and i < len(vals) and isinstance(vals[i], (int, float))]
    out["soil"] = ("Soil test: " + ", ".join(soil)) if soil else ""
    for i, r in enumerate(rows):
        lab = label(r)
        low = lab.lower()
        if not out["crop"] and low in ("watermelon", "water melon", "muskmelon", "chilli", "tomato", "ginger", "paddy", "rice"):
            out["crop"] = lab.title()
        if low.startswith("variety"):
            out["variety"] = _txt(r[1]) if len(r) > 1 else ""
            for nxt in rows[i + 1:i + 3]:                       # the planting date sits on the row after the variety
                d = next((v for v in nxt if isinstance(v, datetime)), None)
                if d:
                    out["planted"] = d.date().isoformat()
                    break
        if low.startswith("spacing"):
            out["spacing"] = _txt(r[1]) if len(r) > 1 else ""
    planted = date.fromisoformat(out["planted"]) if out["planted"] else None
    for r in rows:
        lab = label(r)
        if not STEPS.search(lab) or len(lab) > 30:
            continue
        d = next((v for v in r[1:4] if isinstance(v, datetime)), None)
        if not d or (planted and d.date() < planted) or d.date() > today:
            continue                                            # template rows copied from another season, or still to come
        out["steps"].append({"date": d.date().isoformat(), "what": lab.strip()})
    out["steps"].sort(key=lambda s: s["date"])
    return out


_EMPTY_CELL = re.compile(rb"<c [^<>]*/>")


@functools.lru_cache(maxsize=1)
def _without_empty_cells(data: bytes) -> bytes:
    """The same workbook without the cells that hold nothing but a format. The agronomist's sheet has over 700,000 of them: reading
    them took minutes on the server (23 Dec 2026). Only the last workbook is kept."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as new:
        for part in old.infolist():
            if part.file_size > 60_000_000:
                raise ValueError("the workbook is too big to read")
            text = old.read(part)
            new.writestr(part.filename, _EMPTY_CELL.sub(b"", text) if part.filename.startswith("xl/worksheets/sheet") else text)
    return out.getvalue()


_open_now = threading.local()


def opens_once(work):
    """Every step of this work reads the same opened workbook. Opening it takes seconds on the server, and one Fetch opened it six
    times (24 Dec 2026). It is kept for this request only, never shared with another one, and let go at the end."""
    @functools.wraps(work)
    def once(*args, **kwargs):
        if getattr(_open_now, "books", None) is not None:       # inside such work already
            return work(*args, **kwargs)
        _open_now.books = []
        try:
            return work(*args, **kwargs)
        finally:
            _open_now.books = None
    return once


def open_book(data: bytes):
    """The workbook, values only. Notes and links on empty cells are kept: they are in parts of their own."""
    import openpyxl
    books = getattr(_open_now, "books", None)
    for known, book in books or ():
        if known == data:
            return book
    book = openpyxl.load_workbook(io.BytesIO(_without_empty_cells(data)), data_only=True)
    if books is not None:
        books.append((data, book))
    return book


def read_workbook(data: bytes, rows: list[int] | None = None, today: date | None = None) -> list[dict]:
    """Every plot of INDEX, or only the Sl No. given. Colours mean nothing here. Each with its problems (no phone, no sheet)."""
    try:
        wb = open_book(data)
    except Exception as exc:
        raise ValueError("this is not an Excel workbook (.xlsx)") from exc
    if "INDEX" not in wb.sheetnames:
        raise ValueError("the workbook has no INDEX sheet")
    ix = wb["INDEX"]
    col = _columns(ix)
    today = today or date.today()
    wanted = {int(r) for r in rows} if rows else None
    plots, used = [], {_linked(wb, ix.cell(r, col["name"])) for r in range(2, ix.max_row + 1)}
    for r in range(2, ix.max_row + 1):
        name = _txt(ix.cell(r, col["name"]).value)
        if not name and not any(_txt(ix.cell(r, c).value) for k, c in col.items() if k != "sl"):
            continue                                            # an empty row, or only a Sl No.
        sl = _txt(ix.cell(r, col["sl"]).value) if "sl" in col else str(r - 1)
        try:
            sl_no = int(float(sl))
        except ValueError:
            sl_no = r - 1
        if wanted is not None and sl_no not in wanted:
            continue
        name, plot_no = _name_and_plot(name)
        sheet = _sheet_for(wb, ix.cell(r, col["name"]), name, used, plot_no)
        if sheet is not None:
            used.add(sheet.title)
        lang_raw = _txt(ix.cell(r, col["language"]).value) if "language" in col else ""
        survey = re.sub(r"(?i)^survey\s*(no\.?)?\s*", "", _txt(ix.cell(r, col["survey"]).value)) if "survey" in col else ""
        acres = ix.cell(r, col["acres"]).value if "acres" in col else None
        p = {"row": r, "sl_no": sl_no, "name": name, "village": _txt(ix.cell(r, col["village"]).value),
             "phone": _phone(ix.cell(r, col["phone"]).value), "language": LANG.get(lang_raw.lower(), ""),
             "district": _txt(ix.cell(r, col["district"]).value) if "district" in col else "",
             "state": _txt(ix.cell(r, col["state"]).value) if "state" in col else "",
             "survey": survey, "hissa": _txt(ix.cell(r, col["hissa"]).value) if "hissa" in col else "",
             "acres": float(acres) if isinstance(acres, (int, float)) else None, "sheet": sheet.title if sheet else "",
             **(_plot_details(sheet, today) if sheet is not None else {"crop": "", "variety": "", "planted": "", "soil": "",
                                                                      "spacing": "", "steps": []})}
        problems = []
        p["missing"] = [k for k in NEEDED if not p[k]]
        if not p["phone"]:
            problems.append("the number in the sheet is not a valid mobile: not called" if _txt(ix.cell(r, col["phone"]).value)
                            else "no mobile number: imported, but not called")
        if not p["language"]:
            problems.append(f"language {lang_raw!r} not known: Kannada used" if lang_raw else "no language: Kannada used")
            p["language"] = "kn"
        if sheet is None:
            problems.append("no plot sheet found")
        p["problems"] = problems
        plots.append(p)
    # a farmer with more than one plot: the plot is told by survey and hissa (Chetan, MoM 15 Dec 2026)
    by_farmer: dict[str, int] = {}
    for p in plots:
        k = p["phone"] or p["name"].lower() or f"row {p['sl_no']}"
        by_farmer[k] = by_farmer.get(k, 0) + 1
    for p in plots:
        p["plots_of_farmer"] = by_farmer[p["phone"] or p["name"].lower() or f"row {p['sl_no']}"]
        p["plot"] = "/".join(x for x in (p["survey"], p["hissa"]) if x)
    return plots


def fill_in(plots: list[dict], typed) -> list[dict]:
    """The missing details a person typed in the preview before importing (user, 19 Dec 2026): {excel row: {name, phone,
    language, village}}. Only what the sheet does not have is taken; what the sheet says is never changed here. A wrong value
    stops the import, with the row in the message. The sheet's own name and phone are kept beside it: they tell the same
    plot again when the sheet is imported a second time."""
    if not isinstance(typed, dict):
        return plots
    for p in plots:
        got = typed.get(str(p["row"]))
        if not isinstance(got, dict):
            continue
        p["sheet_name"], p["sheet_phone"] = p["name"], p["phone"]
        for k in list(p["missing"]):
            v = _txt(got.get(k))[:60]
            if not v:
                continue
            good = {"phone": _phone(v), "language": LANG.get(v.lower(), ""),
                    "name": "" if re.search(r"\d", v) else v, "village": "" if re.search(r"\d{6}", v) else v}[k]
            if not good:
                what = {"phone": "the phone number must be a 10-digit mobile starting with 6, 7, 8 or 9",
                        "language": "choose Kannada, Telugu, Hindi or English", "name": "a name has no digits",
                        "village": "the village name is not right"}[k]
                raise ValueError(f"Sl No. {p['sl_no']}{' (' + p['name'] + ')' if p['name'] else ''}: {what}")
            p[k] = good
            p["missing"].remove(k)
    return plots


def preview_rows(plots: list[dict]) -> list[dict]:
    """What the page shows before importing, with the whole phone number so a wrong one is seen (user, 18 Dec 2026)."""
    return [{"row": p["row"], "sl_no": p["sl_no"], "name": p["name"], "village": p["village"], "district": p.get("district") or "",
             "state": p.get("state") or "", "plot": p["plot"], "language": p["language"],
             "phone": p["phone"], "crop": p["crop"] or "Watermelon", "variety": p["variety"], "planted": p["planted"],
             "acres": p["acres"], "steps": len(p["steps"]), "soil": bool(p["soil"]), "problems": p["problems"], "missing": p["missing"], "known": bool(p.get("known_id")),
             "plots_of_farmer": p["plots_of_farmer"]} for p in plots]


# ---- the same plot again, when the sheet is imported a second time (user, 19 Dec 2026) -----------------------------------------
# The Sl No. shifts whenever a row is put in, so it never tells who a farmer is. What lasts: the phone or name with the survey
# number, else with the plot's own tab, else with the planting date.
def _plain(t) -> str:
    return " ".join(str(t or "").lower().split())


def row_key(p: dict) -> str:
    """What is kept with the farmer: the sheet's own phone or name (never one typed in the preview), and which plot it is."""
    who = p.get("sheet_phone", p["phone"]) or _plain(p.get("sheet_name", p["name"]))
    return f"xl:{who}:{p['plot'] or ('tab ' + _plain(p['sheet']) if p.get('sheet') else p['sl_no'])}"


def match_rows(rows: list[dict], records: list[dict], guess: bool = True) -> list[str]:
    """For each row of INDEX the farmer_id imported from it before, or "" for a new one. Give every row of the sheet, also the ones
    not being imported: a plot is told by what its neighbours are not. records: {farmer_id, source_id, name, village, phone, plot,
    planted}. guess: plots that nothing tells apart go in the order of the sheet; False leaves them out, for a person to say."""
    recs = {}
    for r in records:
        who, _, rest = str(r.get("source_id") or "")[3:].rpartition(":")
        recs[r["farmer_id"]] = {**r, "who": who, "tab": rest[4:] if rest.startswith("tab ") else "", "sl": int(rest) if rest.isdigit() else None,
                                "key": r.get("source_id"), "phone": str(r.get("phone") or "")[-10:]}
    out, free = [""] * len(rows), dict(recs)

    def info(p):
        return (p.get("sheet_phone", p["phone"]), _plain(p.get("sheet_name", p["name"])), _plain(p["village"]), p["plot"], _plain(p.get("sheet")),
                p.get("planted") or "")
    rows_i = [info(p) for p in rows]

    def person(i, r) -> bool:
        phone, name, village, *_ = rows_i[i]
        if phone and phone in (r["who"], r["phone"]):
            return True
        if not name and not phone:                      # a row with neither: only like one that had neither
            return not r["who"] and bool(village) and village == _plain(r["village"])
        same = bool(name) and name in (r["who"], _plain(r["name"])) and (not village or not r["village"] or village == _plain(r["village"]))
        return same and not (phone and r["phone"] and phone != r["phone"])

    def other_plot(i, r) -> bool:
        """Sure to be another plot: the survey numbers differ, or both the tab and the planting date do."""
        *_, plot, tab, planted = rows_i[i]
        return bool((plot and r["plot"] and plot != r["plot"])
                    or (tab and r["tab"] and tab != r["tab"] and planted and r["planted"] and planted != r["planted"]))

    def take(test) -> None:
        """Gives a row its record when each is the other's only match, until nothing changes."""
        moved = True
        while moved:
            moved = False
            hits = {i: [f for f, r in free.items() if test(i, r)] for i in range(len(rows)) if not out[i]}
            wanted = [f for h in hits.values() for f in h]
            for i, h in hits.items():
                if len(h) == 1 and wanted.count(h[0]) == 1:
                    out[i] = h[0]
                    free.pop(h[0])
                    moved = True

    take(lambda i, r: bool(rows_i[i][3]) and rows_i[i][3] == r["plot"] and person(i, r))
    take(lambda i, r: not rows_i[i][3] and bool(rows_i[i][4]) and rows_i[i][4] == r["tab"]
         and (person(i, r) or bool(rows_i[i][2]) and rows_i[i][2] == _plain(r["village"])))             # a name written better
    take(lambda i, r: bool(rows_i[i][5]) and rows_i[i][5] == r["planted"] and person(i, r) and not other_plot(i, r))
    take(lambda i, r: person(i, r) and not other_plot(i, r))
    # a phone number changed in the sheet: the same name and village, and the same tab or planting date
    take(lambda i, r: bool(rows_i[i][1]) and rows_i[i][1] in (r["who"], _plain(r["name"])) and rows_i[i][2] == _plain(r["village"])
         and not other_plot(i, r) and (bool(rows_i[i][4]) and rows_i[i][4] == r["tab"] or bool(rows_i[i][5]) and rows_i[i][5] == r["planted"]))
    # the name or phone of a row that had neither is in the sheet now
    take(lambda i, r: not r["who"] and r["sl"] == rows[i]["sl_no"] and bool(rows_i[i][2]) and rows_i[i][2] == _plain(r["village"]))
    if guess:
        for i in sorted((i for i in range(len(rows)) if not out[i]), key=lambda i: rows[i]["sl_no"]):
            left = sorted((f for f, r in free.items() if person(i, r) and not other_plot(i, r)), key=lambda f: (recs[f]["sl"] or 0, f))
            if left:
                out[i] = left[0]
                free.pop(left[0])
    return out
