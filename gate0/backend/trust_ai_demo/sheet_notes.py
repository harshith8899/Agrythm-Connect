"""The agronomist's field visits, read from the live Google Sheet (user, 19 Dec 2026).

The agronomist keeps one workbook: INDEX, and a tab per plot (sheet_import.py reads the same one). At the bottom of a plot's tab
each visit is two rows: "Field observation" and "<farmer>'s note", with the date in column B. The text itself is in the cell's
note, which the chat apps' own Google connectors do not show, so it is read here: the sheet is downloaded as .xlsx, notes included.

Read only. The sheet is shared, as Viewer, with a Google service account of ours; nothing is made public.
  GOOGLE_SHEETS_KEY   the service account's key (the whole JSON text; secret: Render or gate0/.env, never git, never logged)
  FIELD_SHEET         the sheet's link or id
What is written in the sheet is data for a person to check: nothing here records a visit or starts a call.
"""
from __future__ import annotations

import base64
import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime

from sheet_import import _txt, read_workbook

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TOKEN_URL = "https://oauth2.googleapis.com/token"          # fixed: never the address inside the key
SCOPE = "https://www.googleapis.com/auth/drive.readonly"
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
        try:
            key = json.loads(env.get("GOOGLE_SHEETS_KEY") or "{}")
        except ValueError:
            key = {}
        self._key = key if isinstance(key, dict) else {}
        self.email = str(self._key.get("client_email") or "")
        self._token, self._until = "", 0.0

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
            raise SheetError("The agronomist's Google Sheet is not connected yet: GOOGLE_SHEETS_KEY and FIELD_SHEET are not set on the server.")
        url = f"https://www.googleapis.com/drive/v3/files/{self.sheet_id}/export?{urllib.parse.urlencode({'mimeType': XLSX})}"
        try:
            with self._open(urllib.request.Request(url, headers={"Authorization": f"Bearer {self._access()}"}), timeout=40) as r:
                data = r.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                raise SheetError(f"The Google Sheet cannot be opened. Share it as Viewer with {self.email}, and check that the Google "
                                 "Drive API is switched on for that account's project.") from None
            raise SheetError(f"Google answered {exc.code} for the sheet. Try again in a minute.") from None
        except SheetError:
            raise
        except Exception as exc:
            raise SheetError(f"The Google Sheet could not be read ({type(exc).__name__}). Try again in a minute.") from None
        if len(data) > MAX_BYTES:
            raise SheetError("The Google Sheet is too big to read.")
        return data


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
    return "observations" if re.search(r"observation|field visit", low) else "message" if re.search(r"note\b|message", low) else ""


def visits_in(data: bytes) -> list[dict]:
    """Every dated visit of every plot tab, newest first: {date, tab, sl_no, name, village, plot, observations, message}."""
    import openpyxl
    by_tab: dict[str, dict] = {}
    for p in read_workbook(data):
        if p["sheet"]:
            by_tab.setdefault(p["sheet"], p)
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    out: dict[tuple, dict] = {}
    for title, p in by_tab.items():
        for row in wb[title].iter_rows():
            label = _txt(row[0].value) if row else ""
            kind = _kind(label)
            day = _day(row[1].value) if kind and len(row) > 1 else None
            if not day:
                continue                                     # "Verification note" and the like: no date, no visit
            parts = [_txt(c.value) for c in row[2:] if _txt(c.value)] + [c.comment.text.strip() for c in row if c.comment and c.comment.text]
            text = _PHONE.sub("(number left out)", "\n".join(parts)).strip()
            if not text:
                continue
            v = out.setdefault((title, day), {"date": day.isoformat(), "tab": title.strip(), "sl_no": p["sl_no"], "name": p["name"],
                                              "village": p["village"], "plot": p["plot"], "sheet_phone": p["phone"],
                                              "observations": "", "message": ""})
            v[kind] = f"{v[kind]}\n{text}".strip()
    return sorted(out.values(), key=lambda v: (v["date"], -v["sl_no"]), reverse=True)
