"""Read the Watermelon 2026 XLSX export locally. No network access or dialling."""
import argparse
import hashlib
import io
import json
import re
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from openpyxl import load_workbook
from .activity_followup import FollowUps


def norm(value):
    return " ".join(str(value or "").lower().split())


def get_date(value):
    if isinstance(value, date):
        return value.isoformat()[:10]
    for pattern in ("%Y-%m-%d", "%d-%b-%Y", "%d-%b-%y"):
        try:
            return datetime.strptime(str(value).strip(), pattern).date().isoformat()
        except ValueError:
            pass
    return None


def scan(raw):
    book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    try:
        return inspect_book(book, raw)
    finally:
        book.close()


def inspect_book(book, raw):
    index = book["INDEX"]
    tabs = book.sheetnames
    links = defaultdict(list)
    with ZipFile(io.BytesIO(raw)) as archive:
        root = ET.fromstring(archive.read(index._worksheet_path.lstrip("/")))
        for h in root.findall(".//{*}hyperlink"):
            target = h.get("location", "").rsplit("!", 1)[0].strip("'").replace("''", "'")
            if target in tabs and target != "INDEX":
                links[h.get("ref")].append(target)
    source = index.iter_rows(values_only=True)
    labels = [norm(x) for x in next(source)]
    fields = [labels.index(k) for k in ("farmer name","survey no","hissa no","phone no.","language")]
    from openpyxl.utils import get_column_letter
    col = get_column_letter(fields[0]+1)
    records, by_tab, holds, items = [], defaultdict(list), [], []
    for n, row in enumerate(source, 2):
        name, survey, hissa, phone, language = [row[k] if k < len(row) else None for k in fields]
        if not name:
            continue
        targets = links[f"{col}{n}"]
        rec = dict(index=n, phone=bool(phone), language=bool(language), plot=bool(survey and hissa))
        records.append(rec)
        if len(targets) == 1:
            by_tab[targets[0]].append(rec)
        else:
            holds.append([0,n,"Missing or invalid INDEX link"])
    for number, tab in enumerate(tabs,1):
        if tab == "INDEX":
            continue
        linked = by_tab[tab]
        rec = linked[0] if len(linked)==1 else {}
        if not rec:
            holds.append([number,0,"No unique INDEX link"])
        method = due = None
        found = False
        groups = {}
        for line, row in enumerate(book[tab].iter_rows(values_only=True),1):
            names = [norm(v) for v in row]
            if "application method" in names:
                found = True
                method = names.index("application method")
                due = next((i for i,s in enumerate(names) if s in
                            ("recmd application date","recommended application date")),None)
                header = line
                if due is None:
                    holds.append([number,line,"No recommended application date column"])
                continue
            if method is None:
                continue
            if not any(names[:method+4]):
                method = None
                continue
            if due is None:
                continue
            mode = names[method] if method < len(names) else ""
            if not mode:
                if len(row)>due and row[due]:
                    holds.append([number,line,"Missing application method"])
                continue
            when = get_date(row[due])
            if not when or mode.startswith("#"):
                holds.append([number,line,"Missing or invalid date or method"])
                continue
            token = (header,when,mode)
            if token not in groups:
                key = hashlib.sha256(json.dumps([tab,*token]).encode()).hexdigest()[:20]
                groups[token] = dict(id=key, tab=number, index=rec.get("index"), date=when,
                                     method=mode, lines=[], needs=[k for k in ("phone","language","plot")
                                     if not rec.get(k)] + ["identity","consent","approval"])
            groups[token]["lines"].append(line)
        if not found:
            holds.append([number,0,"No supported advisory header"])
        items.extend(groups.values())
    return dict(snapshot=hashlib.sha256(raw).hexdigest(),index=records,
                plot_tabs=len(tabs)-1,activities=items,review=holds)


def stage(raw, approvals, store):
    """Require reviewed, external IDs for each plot. Never infer identity from a name."""
    result = scan(raw)
    if approvals["snapshot"] != result["snapshot"]:
        raise ValueError("Workbook changed. Repeat the review.")
    allowed = approvals["approved"]
    rows, used, plots = [], set(), {}
    book = load_workbook(io.BytesIO(raw), read_only=True)
    try:
        for a in result["activities"]:
            if a["id"] not in allowed:
                continue
            v = allowed[a["id"]]
            if not a["index"] or any(v.get(k) is not True for k in a["needs"]):
                raise ValueError("Unverified record")
            pair = (v["farmer_id"],v["plot_id"])
            if plots.setdefault(a["tab"],pair) != pair or any(
                k != a["tab"] and p == pair for k,p in plots.items()):
                raise ValueError("Conflicting plot assignment")
            rows.append((a["id"],*pair,a["date"],a["method"],
                         book.sheetnames[a["tab"]-1],a["lines"][0]))
            used.add(a["id"])
    finally:
        book.close()
    if not rows or used != set(allowed):
        raise ValueError("No approved rows or unknown activity ID")
    if store.db.execute("SELECT 1 FROM sources WHERE digest<>?",(result["snapshot"],)).fetchone():
        raise ValueError("Reconcile changed snapshots before importing")
    return store.ingest(raw, rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("xlsx", type=Path)
    p.add_argument("--approval",type=Path)
    p.add_argument("--db",default="ack132-preview.sqlite")
    args = p.parse_args()
    data = args.xlsx.read_bytes()
    if args.approval:
        db = FollowUps(args.db)
        try:
            print(stage(data,json.loads(args.approval.read_text(encoding="utf8")),db))
        finally:
            db.db.close()
    else:
        print(json.dumps(scan(data),indent=2))
