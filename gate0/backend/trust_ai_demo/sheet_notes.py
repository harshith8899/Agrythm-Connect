"""The agronomist's field visits, read from the live Google Sheet (user, 19 Dec 2026).

The agronomist keeps one workbook: INDEX, and a tab per plot (sheet_import.py reads the same one). At the bottom of a plot's tab
each visit is two rows: "Field observation" and "<farmer>'s note", with the date in column B. The text itself is in the cell's
note, which the chat apps' own Google connectors do not show, so it is read here: the sheet is downloaded as .xlsx, notes included.
Since 19 Dec 2026 the same rows also hold the product table (Application Method, Brand, Technical, Dosage, then quantities and
prices). Those cells are never part of a visit, and prices are never read at all (user, 23 Dec 2026).

The agronomist's tabs are only read. What the farmers answered goes to one tab of our own (upsert; weathercall/follow_sheet.py), so
the sheet is shared as Editor with a Google service account of ours; with Viewer, reading still works. Nothing is made public.
  GOOGLE_SHEETS_KEY   the service account's key (the whole JSON text; secret: Render or gate0/.env, never git, never logged)
  FIELD_SHEET         the sheet's link or id
What is written in the sheet is data for a person to check: nothing here records a visit or starts a call.
"""
from __future__ import annotations

import base64
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime

from sheet_import import _txt, open_book, read_workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TOKEN_URL = "https://oauth2.googleapis.com/token"          # fixed: never the address inside the key
SCOPE = "https://www.googleapis.com/auth/drive.readonly https://www.googleapis.com/auth/spreadsheets"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
MAX_BYTES = 12 * 1024 * 1024
_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


class SheetError(Exception):
    """A text safe to show: never the key."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class GoogleSheet:
    def __init__(self, env: dict, opener=urllib.request.urlopen, now=time.time):
        self._open, self._now = opener, now
        link = str(env.get("FIELD_SHEET") or "").strip()
        m = re.search(r"/d/([A-Za-z0-9_-]{20,})", link)
        self.sheet_id = m.group(1) if m else (link if re.fullmatch(r"[A-Za-z0-9_-]{20,}", link) else "")
        text = str(env.get("GOOGLE_SHEETS_KEY") or "").strip()
        try:
            key = json.loads(text or "{}", strict=False)     # a key pasted with real line breaks is fine too
        except ValueError:
            key = None
        self._key = key if isinstance(key, dict) else {}
        self.problem = self._what_is_wrong(link, text, key)
        self.email = str(self._key.get("client_email") or "")
        self._token, self._until = "", 0.0

    def _what_is_wrong(self, link: str, text: str, key) -> str:
        """For the person who set it up: which of the two values, and what to do. Never quotes either."""
        if not text and not link:
            return "GOOGLE_SHEETS_KEY and FIELD_SHEET are not set on the server."
        if not text:
            return "GOOGLE_SHEETS_KEY is empty on the server."
        if not isinstance(key, dict):
            return "GOOGLE_SHEETS_KEY is not the whole text of the JSON file. Paste all of it, from the first { to the last }."
        if key.get("installed") or key.get("web"):
            return "GOOGLE_SHEETS_KEY is an OAuth client file. It must be the JSON key of a service account (Keys, Add key, JSON)."
        if not key.get("client_email") or not key.get("private_key"):
            return "GOOGLE_SHEETS_KEY has no service account in it. Use the JSON key of a service account (Keys, Add key, JSON)."
        if not link:
            return "FIELD_SHEET is empty on the server."
        return "" if self.sheet_id else "FIELD_SHEET is not a Google Sheet link. It looks like https://docs.google.com/spreadsheets/d/..."

    @property
    def ready(self) -> bool:
        return bool(self.sheet_id and self.email and self._key.get("private_key"))

    def __repr__(self) -> str:                               # never shows the key
        return f"GoogleSheet(ready={self.ready})"

    def _signed(self) -> str:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        now = int(self._now())
        claims = {"iss": self.email, "scope": SCOPE, "aud": TOKEN_URL, "iat": now, "exp": now + 3600}
        text = ".".join(_b64(json.dumps(x, separators=(",", ":")).encode()) for x in ({"alg": "RS256", "typ": "JWT"}, claims))
        private = serialization.load_pem_private_key(str(self._key["private_key"]).encode(), password=None)
        return f"{text}.{_b64(private.sign(text.encode(), padding.PKCS1v15(), hashes.SHA256()))}"

    def _access(self) -> str:
        if self._token and self._now() < self._until:
            return self._token
        try:
            body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": self._signed()})
            req = urllib.request.Request(TOKEN_URL, data=body.encode(), headers={"Content-Type": "application/x-www-form-urlencoded"})
            with self._open(req, timeout=15) as r:
                got = json.loads(r.read())
            self._token, self._until = str(got["access_token"]), self._now() + int(got.get("expires_in") or 3600) - 120
        except Exception as exc:                             # the type only: the text could quote the key
            raise SheetError(f"Google did not accept the service account's key ({type(exc).__name__}). Check GOOGLE_SHEETS_KEY.") from None
        return self._token

    def download(self) -> bytes:
        if not self.ready:
            raise SheetError(f"The Google Sheet is not connected yet: {self.problem}")
        url = f"https://www.googleapis.com/drive/v3/files/{self.sheet_id}/export?{urllib.parse.urlencode({'mimeType': XLSX})}"
        try:
            with self._open(urllib.request.Request(url, headers={"Authorization": f"Bearer {self._access()}"}), timeout=40) as r:
                data = r.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                raise SheetError(f"The Google Sheet cannot be opened. Share it as Editor with {self.email}, and check that the Google "
                                 "Drive API is switched on for that account's project.") from None
            raise SheetError(f"Google answered {exc.code} for the sheet. Try again in a minute.") from None
        except SheetError:
            raise
        except Exception as exc:
            raise SheetError(f"The Google Sheet could not be read ({type(exc).__name__}). Try again in a minute.") from None
        if len(data) > MAX_BYTES:
            raise SheetError("The Google Sheet is too big to read.")
        return data


    # -- one tab of our own is written -----------------------------------------------------------------------------------
    def _api(self, path: str, body: dict | None = None, method: str = "") -> dict:
        req = urllib.request.Request(f"{SHEETS}/{self.sheet_id}{path}", data=None if body is None else json.dumps(body).encode(),
                                     method=method or ("GET" if body is None else "POST"),
                                     headers={"Authorization": f"Bearer {self._access()}", "Content-Type": "application/json"})
        try:
            with self._open(req, timeout=20) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                raise SheetError(f"Google does not allow writing. Share the sheet as Editor with {self.email}, and switch on the "
                                 "Google Sheets API for that account's project.") from None
            raise SheetError(f"Google answered {exc.code} when the answers were written.") from None
        except Exception as exc:
            raise SheetError(f"The Google Sheet could not be written ({type(exc).__name__}).") from None

    def upsert(self, tab: str, header: list, lines: list) -> None:
        """Each line replaces the one with the same first cell, or is added at the end. The tab is made when it is not there; no
        other tab is touched. RAW: what a farmer said is never taken for a formula."""
        at = lambda a1: urllib.parse.quote(f"'{tab}'!{a1}", safe="")      # noqa: E731
        end = chr(64 + len(header))
        tabs = [s["properties"]["title"] for s in self._api("?fields=sheets.properties.title").get("sheets") or []]
        if tab not in tabs:
            self._api(":batchUpdate", {"requests": [{"addSheet": {"properties": {"title": tab, "gridProperties": {
                "rowCount": 1000, "columnCount": max(20, len(header)), "frozenRowCount": 1}}}}]})
        keys = [str((r or [""])[0]) for r in self._api(f"/values/{at('A1:A')}").get("values") or []]
        if not keys:
            self._api(f"/values/{at(f'A1:{end}1')}?valueInputOption=RAW", {"values": [header]}, "PUT")
        where = {k: n for n, k in enumerate(keys, 1) if k}
        old = [{"range": f"'{tab}'!A{where[x[0]]}:{end}{where[x[0]]}", "values": [x]} for x in lines if x[0] in where]
        new = [x for x in lines if x[0] not in where]
        if old:
            self._api("/values:batchUpdate", {"valueInputOption": "RAW", "data": old})
        if new:
            self._api(f"/values/{at(f'A1:{end}1')}:append?valueInputOption=RAW&insertDataOption=INSERT_ROWS", {"values": new})


def _day(v) -> date | None:
    """A date as Excel keeps it, or typed: 19-Dec-2026, 19 December 2026, 19/12/2026 (day first), 2026-12-19."""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = _txt(v)
    try:
        if m := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t):
            return date(*map(int, m.groups()))
        if m := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", t):
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[\s-]+([A-Za-z]{3,9})\.?[\s,-]+(\d{4})", t)
        return date(int(m.group(3)), _MONTHS[m.group(2)[:3].lower()], int(m.group(1))) if m else None
    except (ValueError, KeyError):
        return None


def _kind(label: str) -> str:
    low = label.lower()
    return "observations" if re.search(r"observation|field visit", low) else "message" if re.search(r"note\b|message|script", low) else ""


# the only columns that are read; how many to buy is for the FPO, and amounts are nobody's business here (Chetan, 21 Dec 2026)
_COLUMNS = {"method": r"application method", "product": r"brand\b", "technical": r"technical", "trade": r"trade ?name", "dose": r"dos(age|e)\b", "day": r"rec\w*\.? application date"}


def product_tables(ws) -> list[dict]:
    """The product tables of a plot's tab, from the top: {title, first, last, rows: [{row, method, product, technical, dose, day}]}."""
    out, table = [], None
    for cells in ws.iter_rows(max_row=min(ws.max_row, 400)):
        text = {c.column: _txt(c.value).lower() for c in cells if _txt(c.value) not in ("", "0")}     # 0: a formula on an empty cell
        cols = {k: n for k, want in _COLUMNS.items() for n, t in text.items() if re.match(want, t)}
        if {"method", "dose"} <= set(cols) and {"technical", "trade"} & set(cols):
            table = {"title": _txt(cells[0].value), "first": cells[0].row, "last": cells[0].row, "cols": cols, "rows": [],
                     "until": next((n for n in range(min(cols.values()), max(text) + 2) if n not in text), max(text))}
            out.append(table)
        elif table:
            if not any(min(table["cols"].values()) <= n < table["until"] for n in text):
                table = None                                 # the table ends at its first empty row
                continue
            table["last"] = cells[0].row
            got = {k: cells[n - 1].value if n in text else None for k, n in table["cols"].items()}
            if any(_txt(got.get(k)) for k in ("technical", "trade", "product", "dose", "method")):
                table["rows"].append({"row": cells[0].row, **got})
    return out


def _new_lines(have: str, text: str) -> str:
    """The same note is often in two places of a tab: only the lines not there yet are added."""
    seen = {" ".join(x.split()).lower() for x in have.splitlines()}
    return "\n".join(x for x in text.splitlines() if not x.strip() or " ".join(x.split()).lower() not in seen).strip()


def visits_in(data: bytes) -> list[dict]:
    """Every dated visit of every plot tab, newest first: {date, tab, sl_no, name, village, plot, observations, message}."""
    by_tab: dict[str, dict] = {}
    for p in read_workbook(data):
        if p["sheet"]:
            by_tab.setdefault(p["sheet"], p)
    wb = open_book(data)
    out: dict[tuple, dict] = {}
    for title, p in by_tab.items():
        in_table = {n for t in product_tables(wb[title]) for n in range(t["first"], t["last"] + 1)}
        for row in wb[title].iter_rows():
            label = _txt(row[0].value) if row else ""
            kind = _kind(label)
            day = _day(row[1].value) if kind and len(row) > 1 else None
            if not day:
                continue                                     # "Verification note" and the like: no date, no visit
            typed = []                                       # words typed beside the date, never a product table's cells
            for c in row[2:] if row[0].row not in in_table else ():
                if not isinstance(c.value, str) or not c.value.strip():
                    break
                typed.append(c)
            parts = [_txt(c.value) for c in typed] + [c.comment.text.strip() for c in (*row[:2], *typed) if c.comment and c.comment.text]
            text = _PHONE.sub("(number left out)", "\n".join(parts)).strip()
            if not text:
                continue
            v = out.setdefault((title, day), {"date": day.isoformat(), "tab": title.strip(), "sl_no": p["sl_no"], "name": p["name"],
                                              "village": p["village"], "plot": p["plot"], "sheet_phone": p["phone"],
                                              "observations": "", "message": ""})
            v[kind] = f"{v[kind]}\n{_new_lines(v[kind], text)}".strip()
    return sorted(out.values(), key=lambda v: (v["date"], -v["sl_no"]), reverse=True)
