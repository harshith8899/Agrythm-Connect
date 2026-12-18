"""Pre-onboarding: ask the farmers of a first meeting, on WhatsApp, for their soil test report (Sai, 9 Dec 2026).

A list of farmers (Excel, CSV or pasted numbers) becomes a batch. Every farmer gets a private message, because WhatsApp's
API has no group of 200 (8 people at most, who must join by a link). Reminders go on day 1, day 3, the day before the
deadline and on the deadline, and one more the day after, each only to farmers who have not sent a report. A photo or PDF
a farmer sends back, or values typed as text, is kept under that farmer and waits for a person's check; only Good finishes
it. Anything else gets a short answer asking for a photo or PDF. No calls.

Real messages only with PREONBOARDING_WHATSAPP=on and the Meta settings; otherwise the batch is simulated, for good: a
simulated batch never sends, even if WhatsApp is switched on later. Phone numbers are stored, and shown masked.

  PREONBOARDING_WHATSAPP   on: send for real (its own switch: GATE0_WHATSAPP would also switch on the messages after calls)
  META_WA_TOKEN, META_WA_PHONE_NUMBER_ID   as in adapters/meta_whatsapp.py
  META_WA_APP_SECRET       the Meta app's secret: incoming messages are signed with it
  META_WA_VERIFY_TOKEN     any word we choose; typed into Meta once when its webhook is set up
  GATE0_WHATSAPP_TEST_TO   testing: every message goes to this one number
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
import re
import threading
import uuid
import zipfile
from datetime import date, datetime, time, timedelta, timezone

from . import db
from .adapters.meta_whatsapp import MetaWhatsApp
from .adapters.msg91_whatsapp import WhatsAppHeld

IST = timezone(timedelta(hours=5, minutes=30))
OPEN, CLOSE = time(8, 0), time(21, 0)       # messages go out only between these (user, 11 Dec 2026)
MAX_FARMERS = 250                           # a new WhatsApp account may start about 250 chats a day
MAX_FILE = 10 * 1024 * 1024                 # one report
CHAT_HOURS = 24                             # WhatsApp: free text only this long after the farmer's last message
GRACE_DAYS = 3                              # the overdue message may still go this many days after the deadline
LANGUAGES = {"kn": "Kannada", "hi": "Hindi", "te": "Telugu", "en": "English"}
STOP_WORDS = {"stop", "unsubscribe", "बंद", "बंद करो", "रोकें", "ನಿಲ್ಲಿಸಿ", "ఆపు", "ఆపండి"}
REMINDERS = ("day_1", "day_3", "day_before", "last_day")

# The text of each WhatsApp template. Meta must hold exactly the same text, per language (docs/SOIL_TEST_WHATSAPP_SETUP.md).
# Hindi, Kannada and Telugu are drafts until a native speaker has read them.
TEMPLATES = {"start": "agrythm_soil_test_start", "reminder": "agrythm_soil_test_reminder", "overdue": "agrythm_soil_test_overdue"}
TEXTS = {
    "en": {
        "start": "Hello {{1}}, thank you for meeting Agrythm. The next step is a soil test of your field. Please get these tests done: {{2}}. "
                 "Send us a photo or PDF of the report here on WhatsApp by {{3}}. Reply STOP to get no more messages.",
        "reminder": "Hello {{1}}, a reminder about your soil test. Please send us a photo or PDF of the report here by {{2}}. "
                    "Reply STOP to get no more messages.",
        "overdue": "Hello {{1}}, we have not received your soil test report yet. It was due on {{2}}. Please send us a photo or PDF "
                   "here when you have it. Reply STOP to get no more messages.",
        "thanks": "Thank you, we have received your soil test report. Team Agrythm",
        "ask": "We have your message and our team will read it. When you have your soil test report, please send it here as a photo or PDF.",
        "clear": "We could not read the file you sent. Please send a clear photo of the whole soil test report, or a PDF.",
        "values": "Thank you, we have noted the values you sent. Please also send a photo or PDF of the soil test report.",
    },
    "hi": {
        "start": "नमस्ते {{1}}, Agrythm से मिलने के लिए धन्यवाद। अगला कदम आपके खेत की मिट्टी की जाँच है। कृपया ये जाँचें करवाएँ: {{2}}। "
                 "रिपोर्ट की फ़ोटो या PDF {{3}} तक यहीं WhatsApp पर भेजें। संदेश बंद करने के लिए STOP लिखें।",
        "reminder": "नमस्ते {{1}}, मिट्टी की जाँच की याद दिला रहे हैं। कृपया रिपोर्ट की फ़ोटो या PDF {{2}} तक यहीं भेजें। "
                    "संदेश बंद करने के लिए STOP लिखें।",
        "overdue": "नमस्ते {{1}}, आपकी मिट्टी की जाँच की रिपोर्ट हमें अभी नहीं मिली है। इसकी तारीख {{2}} थी। रिपोर्ट मिलते ही उसकी फ़ोटो या "
                   "PDF यहीं भेजें। संदेश बंद करने के लिए STOP लिखें।",
        "thanks": "धन्यवाद, आपकी मिट्टी की जाँच की रिपोर्ट हमें मिल गई है। टीम Agrythm",
        "ask": "आपका संदेश मिल गया है, हमारी टीम उसे पढ़ेगी। मिट्टी की जाँच की रिपोर्ट मिलने पर कृपया उसकी फ़ोटो या PDF यहीं भेजें।",
        "clear": "आपकी भेजी हुई फ़ाइल हम पढ़ नहीं पाए। कृपया मिट्टी की जाँच की पूरी रिपोर्ट की साफ़ फ़ोटो या PDF भेजें।",
        "values": "धन्यवाद, आपके भेजे हुए आँकड़े हमने लिख लिए हैं। कृपया मिट्टी की जाँच की रिपोर्ट की फ़ोटो या PDF भी भेजें।",
    },
    "kn": {
        "start": "ನಮಸ್ಕಾರ {{1}}, Agrythm ಭೇಟಿಗೆ ಧನ್ಯವಾದಗಳು. ಮುಂದಿನ ಹೆಜ್ಜೆ ನಿಮ್ಮ ಹೊಲದ ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ. ದಯವಿಟ್ಟು ಈ ಪರೀಕ್ಷೆಗಳನ್ನು ಮಾಡಿಸಿ: {{2}}. "
                 "ವರದಿಯ ಫೋಟೋ ಅಥವಾ PDF ಅನ್ನು {{3}} ರೊಳಗೆ ಇಲ್ಲೇ WhatsApp ನಲ್ಲಿ ಕಳುಹಿಸಿ. ಸಂದೇಶಗಳನ್ನು ನಿಲ್ಲಿಸಲು STOP ಎಂದು ಕಳುಹಿಸಿ.",
        "reminder": "ನಮಸ್ಕಾರ {{1}}, ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯ ನೆನಪೋಲೆ. ದಯವಿಟ್ಟು ವರದಿಯ ಫೋಟೋ ಅಥವಾ PDF ಅನ್ನು {{2}} ರೊಳಗೆ ಇಲ್ಲೇ ಕಳುಹಿಸಿ. "
                    "ಸಂದೇಶಗಳನ್ನು ನಿಲ್ಲಿಸಲು STOP ಎಂದು ಕಳುಹಿಸಿ.",
        "overdue": "ನಮಸ್ಕಾರ {{1}}, ನಿಮ್ಮ ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯ ವರದಿ ನಮಗೆ ಇನ್ನೂ ಬಂದಿಲ್ಲ. ಕೊನೆಯ ದಿನ {{2}} ಆಗಿತ್ತು. ವರದಿ ಸಿಕ್ಕ ಕೂಡಲೇ ಫೋಟೋ ಅಥವಾ PDF "
                   "ಅನ್ನು ಇಲ್ಲೇ ಕಳುಹಿಸಿ. ಸಂದೇಶಗಳನ್ನು ನಿಲ್ಲಿಸಲು STOP ಎಂದು ಕಳುಹಿಸಿ.",
        "thanks": "ಧನ್ಯವಾದಗಳು, ನಿಮ್ಮ ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯ ವರದಿ ನಮಗೆ ತಲುಪಿದೆ. Agrythm ತಂಡ",
        "ask": "ನಿಮ್ಮ ಸಂದೇಶ ಬಂದಿದೆ, ನಮ್ಮ ತಂಡ ಅದನ್ನು ಓದುತ್ತದೆ. ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯ ವರದಿ ಸಿಕ್ಕಾಗ ದಯವಿಟ್ಟು ಅದರ ಫೋಟೋ ಅಥವಾ PDF ಅನ್ನು ಇಲ್ಲೇ ಕಳುಹಿಸಿ.",
        "clear": "ನೀವು ಕಳುಹಿಸಿದ ಫೈಲ್ ಓದಲು ಆಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯ ಪೂರ್ಣ ವರದಿಯ ಸ್ಪಷ್ಟ ಫೋಟೋ ಅಥವಾ PDF ಕಳುಹಿಸಿ.",
        "values": "ಧನ್ಯವಾದಗಳು, ನೀವು ಕಳುಹಿಸಿದ ಅಂಕಿಗಳನ್ನು ಬರೆದುಕೊಂಡಿದ್ದೇವೆ. ದಯವಿಟ್ಟು ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯ ವರದಿಯ ಫೋಟೋ ಅಥವಾ PDF ಅನ್ನೂ ಕಳುಹಿಸಿ.",
    },
    "te": {
        "start": "నమస్తే {{1}}, Agrythm ను కలిసినందుకు ధన్యవాదాలు. తదుపరి దశ మీ పొలం మట్టి పరీక్ష. దయచేసి ఈ పరీక్షలు చేయించండి: {{2}}. "
                 "రిపోర్ట్ ఫోటో లేదా PDF ను {{3}} లోపు ఇక్కడే WhatsApp లో పంపండి. సందేశాలు ఆపడానికి STOP అని పంపండి.",
        "reminder": "నమస్తే {{1}}, మట్టి పరీక్ష గురించి గుర్తు చేస్తున్నాము. దయచేసి రిపోర్ట్ ఫోటో లేదా PDF ను {{2}} లోపు ఇక్కడే పంపండి. "
                    "సందేశాలు ఆపడానికి STOP అని పంపండి.",
        "overdue": "నమస్తే {{1}}, మీ మట్టి పరీక్ష రిపోర్ట్ మాకు ఇంకా అందలేదు. గడువు {{2}}. రిపోర్ట్ రాగానే ఫోటో లేదా PDF ను ఇక్కడే పంపండి. "
                   "సందేశాలు ఆపడానికి STOP అని పంపండి.",
        "thanks": "ధన్యవాదాలు, మీ మట్టి పరీక్ష రిపోర్ట్ మాకు అందింది. Agrythm బృందం",
        "ask": "మీ సందేశం అందింది, మా బృందం చదువుతుంది. మట్టి పరీక్ష రిపోర్ట్ వచ్చిన తర్వాత దయచేసి దాని ఫోటో లేదా PDF ను ఇక్కడే పంపండి.",
        "clear": "మీరు పంపిన ఫైల్ చదవలేకపోయాము. దయచేసి మట్టి పరీక్ష పూర్తి రిపోర్ట్ స్పష్టమైన ఫోటో లేదా PDF పంపండి.",
        "values": "ధన్యవాదాలు, మీరు పంపిన విలువలు నమోదు చేసుకున్నాము. దయచేసి మట్టి పరీక్ష రిపోర్ట్ ఫోటో లేదా PDF కూడా పంపండి.",
    },
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS soil_batches(
  batch_id TEXT PRIMARY KEY, name TEXT, tests TEXT, start_date TEXT, deadline TEXT, status TEXT, simulated INT,
  next_due TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS soil_members(
  member_id TEXT PRIMARY KEY, batch_id TEXT, name TEXT, phone TEXT, village TEXT, language TEXT, stopped INT, last_in TEXT);
CREATE TABLE IF NOT EXISTS soil_messages(
  message_id TEXT PRIMARY KEY, member_id TEXT, batch_id TEXT, direction TEXT, kind TEXT, body TEXT, status TEXT, note TEXT,
  provider_id TEXT, media_id TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS soil_reports(
  report_id TEXT PRIMARY KEY, member_id TEXT, batch_id TEXT, file_name TEXT, mime TEXT, size INT, data BLOB, state TEXT, at TEXT, found TEXT);
CREATE INDEX IF NOT EXISTS idx_soil_members_batch ON soil_members(batch_id);
CREATE INDEX IF NOT EXISTS idx_soil_members_phone ON soil_members(phone);
CREATE INDEX IF NOT EXISTS idx_soil_messages_batch ON soil_messages(batch_id);
CREATE INDEX IF NOT EXISTS idx_soil_reports_batch ON soil_reports(batch_id);
"""
_SENT = ("sent", "delivered", "read", "simulated", "held")
_RANK = {"sending": 0, "held": 0, "sent": 1, "delivered": 2, "read": 3}     # held: Meta checks it first (15 Dec 2026)
_MOBILE = re.compile(r"(?<!\d)(?:\+?91[\s-]*|0)?([6-9](?:[\s-]?\d){9})(?!\d)")
# Soil values typed as text: "pH 6.5, N - 240 kg". (what we call it, how farmers write it)
_VALUES = (("pH", r"p\.?\s?h|पीएच|ಪಿಎಚ್|పిహెచ్"), ("EC", r"ec|ई\.?सी"), ("Organic carbon", r"organic\s+carbon|oc|जैविक कार्बन|ಸಾವಯವ ಇಂಗಾಲ|సేంద్రియ కర్బనం"),
           ("N", r"nitrogen|n|नाइट्रोजन|ಸಾರಜನಕ|నత్రజని"), ("P", r"phosphorous|phosphorus|phosphate|p|फास्फोरस|फॉस्फोरस|ರಂಜಕ|భాస్వరం"),
           ("K", r"potassium|potash|k|पोटाश|पोटैशियम|ಪೊಟ್ಯಾಶ್|పొటాష్"), ("Zinc", r"zinc|zn|जिंक|ಸತು|జింక్"), ("Sulphur", r"sulphur|sulfur|s"),
           ("Iron", r"iron|fe"), ("Boron", r"boron|b"), ("Manganese", r"manganese|mn"), ("Copper", r"copper|cu"))
_HEADS = {"name": ("name", "farmer"), "phone": ("mobile", "phone", "whatsapp", "contact", "number"), "village": ("village", "place"),
          "language": ("language",), "consent": ("consent", "agreed")}


class File:
    """A route's answer that is a file rather than JSON."""

    def __init__(self, data: bytes, name: str, mime: str):
        self.data, self.name, self.mime = data, name, mime


def _on(v) -> bool:
    return str(v or "").strip().lower() in ("1", "on", "true", "yes")


def make_sender(env) -> MetaWhatsApp | None:
    if not _on(env.get("PREONBOARDING_WHATSAPP")) or not (env.get("META_WA_TOKEN") and env.get("META_WA_PHONE_NUMBER_ID")):
        return None
    return MetaWhatsApp(env["META_WA_TOKEN"].strip(), env["META_WA_PHONE_NUMBER_ID"], version=env.get("META_WA_API_VERSION", ""))


def fill(text: str, values: list[str]) -> str:
    for i, v in enumerate(values, 1):
        text = text.replace("{{%d}}" % i, v)
    return text


def day_text(d: date) -> str:
    return d.strftime("%d %b %Y")


def mobile(value) -> str:
    """The 10 digits of an Indian mobile number, or ''."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)                              # Excel keeps phone numbers as numbers
    m = _MOBILE.fullmatch(str(value if value is not None else "").strip())
    return re.sub(r"\D", "", m.group(1)) if m else ""


def sniff(data: bytes) -> tuple[str, str] | None:
    """(mime, extension) of a report file by its first bytes, or None: the sender's word is not trusted."""
    if data.startswith(b"%PDF-"):
        return "application/pdf", "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def soil_values(text: str) -> str:
    """"pH 6.5, N 240" when the text gives soil test values, else ''. One value alone must be a pH: "k 5" means nothing."""
    out = []
    for label, words in _VALUES:
        m = re.search(r"(?<!\w)(?:" + words + r")(?!\w)\s*(?:value|level|is|=|:|-|–|\(\w+\)|\s)*\s*(\d+(?:\.\d+)?)", text, re.I)
        if m and (label != "pH" or 2 <= float(m.group(1)) <= 12):
            out.append(f"{label} {float(m.group(1)):g}")
    return ", ".join(out) if len(out) > 1 or any(v.startswith("pH") for v in out) else ""


def schedule(start: date, deadline: date) -> dict[date, str]:
    """Which message goes on which day. When two fall on one day, the one nearer the deadline wins."""
    out = {start + timedelta(days=1): "day_1", start + timedelta(days=3): "day_3"}
    out = {d: k for d, k in out.items() if d < deadline}
    if deadline - timedelta(days=1) > start:
        out[deadline - timedelta(days=1)] = "day_before"
    out[deadline] = "last_day"
    out[deadline + timedelta(days=1)] = "overdue"
    return out


# ---- reading the list ------------------------------------------------------------------------------------------------
def _sheet_rows(data: bytes, file_name: str) -> list[list]:
    if file_name.lower().endswith((".xlsx", ".xlsm")):
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            rows = []
            for r in wb.worksheets[0].iter_rows(values_only=True):
                rows.append(list(r))
                if len(rows) > 2000:
                    break
            wb.close()
            return rows
        except Exception:
            raise ValueError("this Excel file could not be read: save it again as .xlsx") from None
    if file_name.lower().endswith(".csv"):
        return list(csv.reader(io.StringIO(data.decode("utf-8-sig", "replace"))))
    raise ValueError("please upload an Excel (.xlsx) or CSV file")


def read_list(data: bytes = b"", file_name: str = "", pasted: str = "", language: str = "kn",
              stopped: set[str] = frozenset()) -> tuple[list[dict], list[str]]:
    """(farmers, problems). A problem names the row, never the number."""
    found, problems = [], []
    if data:
        rows = _sheet_rows(data, file_name)
        cols, first = {}, 0
        for n, row in enumerate(rows[:10]):
            heads = [str(c or "").strip().lower() for c in row]
            got = {}
            for key, words in _HEADS.items():
                for i, h in enumerate(heads):
                    if i not in got.values() and any(w in h for w in words) and not (key == "name" and "village" in h):
                        got[key] = i
                        break
            if "phone" in got:
                cols, first = got, n + 1
                break
        if not cols:                                    # no heading: the column with mobile numbers, and the text beside it
            for i in range(max((len(r) for r in rows), default=0)):
                if any(i < len(r) and mobile(r[i]) for r in rows):
                    cols = {"phone": i}
                    names = [j for j in range(max(len(r) for r in rows)) if j != i]
                    if names:
                        cols["name"] = names[0]
                    break
        if not cols:
            raise ValueError("no column with mobile numbers was found")
        for n, row in enumerate(rows[first:], first + 1):
            cell = lambda k: str(row[cols[k]] if k in cols and cols[k] < len(row) and row[cols[k]] is not None else "").strip()  # noqa: E731
            if not any(c not in (None, "") for c in row):
                continue
            raw = row[cols["phone"]] if cols["phone"] < len(row) else None
            found.append((f"Row {n}", cell("name"), mobile(raw), cell("village"), cell("language"), cell("consent")))
    for n, line in enumerate(pasted.splitlines(), 1):
        if not line.strip():
            continue
        numbers = _MOBILE.findall(line)
        name = re.sub(r"[,;:\t|]+|\s-\s", " ", _MOBILE.sub("", line)).strip(" -") if len(numbers) == 1 else ""
        for num in numbers or [""]:
            found.append((f"Line {n}", name, re.sub(r"\D", "", num), "", "", ""))
    out, seen = [], set()
    for where, name, phone, village, lang, consent in found:
        name = re.sub(r"\s+", " ", re.sub(r"\d{6,}", "", name)).strip()[:60]
        who = f"{where}{' (' + name + ')' if name else ''}"
        if not phone:
            problems.append(f"{who}: no valid 10-digit mobile number")
        elif phone in seen:
            problems.append(f"{who}: the same number is already in the list")
        elif consent.lower() in ("no", "n", "0", "false"):
            problems.append(f"{who}: did not agree to messages")
        elif phone in stopped:
            problems.append(f"{who}: asked us earlier to stop messages")
        else:
            seen.add(phone)
            low = lang.lower()
            code = next((c for c, n in LANGUAGES.items() if low in (c, n.lower())), language)
            out.append({"name": name, "phone": phone, "village": village[:60], "language": code})
    return out, problems


class PreOnboarding:
    def __init__(self, target: str, env=None, sender=None, now=None, background: bool = True):
        e = env if env is not None else os.environ
        self.sender = sender if sender is not None else make_sender(e)
        self.secret, self.verify_token = ((e.get(k) or "").strip() for k in ("META_WA_APP_SECRET", "META_WA_VERIFY_TOKEN"))
        self.test_to = mobile(e.get("GATE0_WHATSAPP_TEST_TO") or "")
        self.open, self.close = OPEN, CLOSE              # changed on the Settings page (app_settings.py)
        self._now, self.background = now or (lambda: datetime.now(IST)), background
        self.lock, self._busy = threading.RLock(), threading.Lock()
        self.conn = db.connect(target, check_same_thread=False)     # one connection, shared under the lock
        with self.lock:
            self.conn.executescript(_SCHEMA)
            if "found" not in db.table_columns(self.conn, "soil_reports"):
                self.conn.execute("ALTER TABLE soil_reports ADD COLUMN found TEXT")
            self.conn.commit()

    # -- database ------------------------------------------------------------------------------------------------------
    def _rows(self, sql: str, params=()) -> list[dict]:
        with self.lock:
            cur = self.conn.execute(sql, params)
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    def _do(self, sql: str, params=()) -> int:
        with self.lock:
            n = self.conn.execute(sql, params).rowcount
            self.conn.commit()
            return n

    def _insert(self, table: str, row: dict) -> bool:
        """False when the key is already there: that is what stops a message from going twice."""
        return self._do(f"INSERT OR IGNORE INTO {table}({', '.join(row)}) VALUES({','.join('?' * len(row))})",
                        tuple(row.values())) == 1

    def _batch(self, batch_id: str) -> dict:
        rows = self._rows("SELECT * FROM soil_batches WHERE batch_id=?", (batch_id,))
        if not rows:
            raise KeyError(batch_id)
        return rows[0]

    def _member(self, member_id: str) -> dict:
        rows = self._rows("SELECT * FROM soil_members WHERE member_id=?", (member_id,))
        if not rows:
            raise KeyError(member_id)
        return rows[0]

    def _stamp(self) -> str:
        return self._now().isoformat(timespec="seconds")

    # -- a new batch -----------------------------------------------------------------------------------------------------
    def _read(self, body: dict) -> tuple[list[dict], list[str]]:
        import base64
        try:
            data = base64.b64decode(str(body.get("file") or ""), validate=True)
        except ValueError:
            raise ValueError("the file could not be read") from None
        lang = body.get("language") if body.get("language") in LANGUAGES else "kn"
        stopped = {r["phone"] for r in self._rows("SELECT phone FROM soil_members WHERE stopped=1")}
        return read_list(data, str(body.get("file_name") or ""), str(body.get("pasted") or "")[:50000], lang, stopped)

    def preview(self, body: dict) -> dict:
        farmers, problems = self._read(body)
        return {"farmers": [{"name": f["name"], "phone": "******" + f["phone"][-4:], "village": f["village"],
                             "language": LANGUAGES[f["language"]]} for f in farmers], "problems": problems,
                "too_many": len(farmers) > MAX_FARMERS}

    def create(self, body: dict) -> dict:
        name = re.sub(r"\s+", " ", str(body.get("name") or "")).strip()[:80]
        tests = re.sub(r"\s+", " ", str(body.get("tests") or "")).strip()[:300]     # Meta refuses line breaks here
        if not name or not tests:
            raise ValueError("the batch name and the tests are required")
        if body.get("agreed") is not True:
            raise ValueError("please confirm that these farmers agreed to get WhatsApp messages")
        today = self._now().date()
        try:
            deadline = date.fromisoformat(str(body.get("deadline") or ""))
        except ValueError:
            raise ValueError("choose the last date for the reports") from None
        if not today < deadline <= today + timedelta(days=60):
            raise ValueError("the last date must be between tomorrow and 60 days from now")
        farmers, _ = self._read(body)
        if not farmers:
            raise ValueError("no farmer with a valid mobile number in the list")
        if len(farmers) > MAX_FARMERS:
            raise ValueError(f"at most {MAX_FARMERS} farmers in one batch")
        bid = "SB-" + uuid.uuid4().hex[:8].upper()
        for f in farmers:
            self._insert("soil_members", {"member_id": "SM-" + uuid.uuid4().hex[:12].upper(), "batch_id": bid, **f, "stopped": 0,
                                          "last_in": ""})
        self._insert("soil_batches", {       # last, so the scheduler never sees a half-written batch
            "batch_id": bid, "name": name, "tests": tests, "start_date": today.isoformat(), "deadline": deadline.isoformat(),
            "status": "running", "simulated": 0 if self.sender else 1, "next_due": self._stamp(), "created_at": self._stamp()})
        self._later()
        return {"batch_id": bid, "farmers": len(farmers)}

    # -- sending ---------------------------------------------------------------------------------------------------------
    def _later(self) -> None:
        if self.background:
            threading.Thread(target=self.run_due, daemon=True).start()
        else:
            self.run_due()

    def start_tick(self) -> None:
        """For the dashboard's 30-second tick: never holds it up, since the calls run on the same tick."""
        if not self._busy.locked():
            threading.Thread(target=self.run_due, daemon=True).start()

    def run_due(self) -> None:
        if not self._busy.acquire(blocking=False):
            return
        try:
            for b in self._rows("SELECT * FROM soil_batches WHERE status='running' AND next_due<>'' AND next_due<=?", (self._stamp(),)):
                self._run_batch(b)
            for m in self._rows("SELECT * FROM soil_messages WHERE status='media' AND direction='in'"):
                self._fetch(m)                           # a report whose download failed or was cut short
        finally:
            self._busy.release()

    def fit_waiting(self) -> None:
        """The hours were changed: messages planned for an opening time move to the new one."""
        for b in self._rows("SELECT batch_id, next_due FROM soil_batches WHERE status='running' AND simulated=0 AND next_due>?",
                            (self._stamp(),)):
            at = datetime.combine(datetime.fromisoformat(b["next_due"]).date(), self.open, IST).isoformat(timespec="seconds")
            self._do("UPDATE soil_batches SET next_due=? WHERE batch_id=?", (at, b["batch_id"]))

    def _run_batch(self, b: dict) -> None:
        now = self._now()
        today, plan = now.date(), schedule(date.fromisoformat(b["start_date"]), date.fromisoformat(b["deadline"]))

        def at_open(d: date) -> str:
            return datetime.combine(d, self.open, IST).isoformat(timespec="seconds")
        if not b["simulated"] and not self.open <= now.time() < self.close:
            due = at_open(today if now.time() < self.open else today + timedelta(days=1))
            self._do("UPDATE soil_batches SET next_due=? WHERE batch_id=?", (due, b["batch_id"]))
            return
        kind = plan.get(today, "")
        if date.fromisoformat(b["deadline"]) < today <= date.fromisoformat(b["deadline"]) + timedelta(days=GRACE_DAYS):
            kind = "overdue"                             # may go a little late; an ordinary reminder that was missed is dropped
        self._send_to(b, "start")
        if kind:
            self._send_to(b, kind)
        later = sorted(d for d in plan if d > today)
        self._do("UPDATE soil_batches SET next_due=? WHERE batch_id=?", (at_open(later[0]) if later else "", b["batch_id"]))

    def _send_to(self, b: dict, kind: str) -> int:
        """Sends this message to every farmer of the batch it is meant for and who has not had it. Returns how many went."""
        today, sent = self._now().date().isoformat(), 0
        for m in self._members(b["batch_id"]):
            started = m["start_status"] in _SENT
            if m["stopped"] or m["has_report"] or (kind != "start" and (not started or m["started_on"] == today)):
                continue
            if self._rows("SELECT status FROM soil_batches WHERE batch_id=? AND status<>'running'", (b["batch_id"],)):
                break                                    # stopped by a person while the messages were going out
            base = "start" if kind == "start" else "overdue" if kind == "overdue" else "reminder"
            when = day_text(date.fromisoformat(b["deadline"]))
            values = [m["name"] or "Farmer"] + ([b["tests"]] if base == "start" else []) + [when]
            sent += self._send(b, m, kind, fill(TEXTS[m["language"]][base], values), base, values)
        return sent

    def _send(self, b: dict, m: dict, kind: str, text: str, template: str = "", values: list[str] = ()) -> bool:
        mid = f"{m['member_id']}:{kind}"
        if not self._insert("soil_messages", {"message_id": mid, "member_id": m["member_id"], "batch_id": b["batch_id"],
                                              "direction": "out", "kind": kind, "body": text, "status": "sending", "note": "",
                                              "provider_id": "", "media_id": "", "at": self._stamp()}):
            return False
        status, note, pid = "simulated", "", ""
        if not b["simulated"]:
            try:
                if not self.sender:
                    raise ValueError("WhatsApp is switched off")
                to = self.test_to or m["phone"]
                pid = (self.sender.send_template(to, TEMPLATES[template], m["language"], list(values)) if template
                       else self.sender.send_text(to, text))
                status = "sent"
            except WhatsAppHeld as held:                # Meta took it but holds it: its report tells whether it went
                status, note, pid = "held", held.safe_text[:150], held.provider_id
            except Exception as exc:
                status, note = "failed", str(getattr(exc, "safe_text", "") or type(exc).__name__)[:150]
        self._do("UPDATE soil_messages SET status=?, note=?, provider_id=? WHERE message_id=?", (status, note, pid, mid))
        return status in _SENT

    def remind(self, batch_id: str) -> dict:
        """A person presses Remind now: today's reminder to everyone still missing (once a day)."""
        b = self._batch(batch_id)
        if b["status"] != "running":
            raise ValueError("this batch is stopped")
        today = self._now().date().isoformat()
        kind = "overdue" if today > b["deadline"] else f"by_hand_{today}"
        if not any(m["start_status"] in _SENT and m["started_on"] != today and not m["stopped"] and not m["has_report"]
                   for m in self._members(batch_id)):
            raise ValueError("everyone still missing was already written to today")
        if self.background:                              # 200 messages take longer than a web page waits
            threading.Thread(target=self._send_to, args=(b, kind), daemon=True).start()
        else:
            self._send_to(b, kind)
        return {"batch_id": batch_id}

    def retry(self, batch_id: str) -> dict:
        """Tries again for every farmer whose first message failed."""
        b = self._batch(batch_id)
        cut = (self._now() - timedelta(minutes=10)).isoformat(timespec="seconds")     # still 'sending' then: the server stopped
        self._do("DELETE FROM soil_messages WHERE batch_id=? AND kind='start' AND (status='failed' OR (status='sending' AND at<?))",
                 (batch_id, cut))
        self._do("UPDATE soil_batches SET next_due=? WHERE batch_id=?", (self._stamp(), batch_id))
        self._later()
        return {"batch_id": b["batch_id"]}

    def stop(self, batch_id: str) -> dict:
        self._batch(batch_id)
        self._do("UPDATE soil_batches SET status='stopped', next_due='' WHERE batch_id=?", (batch_id,))
        return {"batch_id": batch_id, "status": "stopped"}

    def reply(self, member_id: str, text: str) -> dict:
        m, text = self._member(member_id), str(text or "").strip()[:1000]
        if not text:
            raise ValueError("type a message")
        if not self._chat_open(m):
            raise ValueError("WhatsApp allows a typed message only within 24 hours of the farmer's last message")
        if not self._send(self._batch(m["batch_id"]), m, f"typed:{uuid.uuid4().hex[:8]}", text):
            raise ValueError("the message could not be sent")
        return {"member_id": member_id}

    def _chat_open(self, m: dict) -> bool:
        return bool(m["last_in"]) and self._now() - datetime.fromisoformat(m["last_in"]) < timedelta(hours=CHAT_HOURS)

    # -- what farmers send (Meta's webhook) --------------------------------------------------------------------------------
    def verify(self, q: dict) -> str | None:
        """Meta's one-time check of our address: the challenge to send back, or None."""
        one = lambda k: (q.get(k) or [""])[0]           # noqa: E731
        ok = one("hub.mode") == "subscribe" and self.verify_token and hmac.compare_digest(
            one("hub.verify_token").encode(), self.verify_token.encode())
        return one("hub.challenge")[:100] if ok and one("hub.challenge").isalnum() else None

    def webhook(self, raw: bytes, signature: str) -> int:
        if not self.secret or not self.sender:
            return 503
        want = "sha256=" + hmac.new(self.secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(want.encode(), (signature or "").strip().encode()):
            return 401
        try:
            changes = [c.get("value") or {} for e in json.loads(raw).get("entry") or [] for c in e.get("changes") or []]
        except (ValueError, AttributeError):
            return 400
        for v in changes:
            if str((v.get("metadata") or {}).get("phone_number_id") or "") != self.sender.phone_number_id:
                continue
            for s in v.get("statuses") or []:
                self._status(s)
            for msg in v.get("messages") or []:
                self._incoming(msg)
        return 200

    def _status(self, s: dict) -> None:
        new = str(s.get("status") or "")
        hook = getattr(self, "on_other_status", None)        # a report about a farmer message of Agrythm Connect's
        if hook:
            try:
                if hook(s):
                    return
            except Exception:
                pass
        for m in self._rows("SELECT message_id, status FROM soil_messages WHERE provider_id=? AND provider_id<>''", (str(s.get("id") or ""),)):
            if new == "failed":
                err = (s.get("errors") or [{}])[0]
                note = re.sub(r"\d{10,}", "", f"(code {err.get('code')}) {err.get('title') or ''}")[:150]
                self._do("UPDATE soil_messages SET status='failed', note=? WHERE message_id=?", (note, m["message_id"]))
            elif _RANK.get(new, -1) > _RANK.get(m["status"], 9):
                self._do("UPDATE soil_messages SET status=? WHERE message_id=?", (new, m["message_id"]))

    def _incoming(self, msg: dict) -> None:
        phone, kind = mobile(msg.get("from")), str(msg.get("type") or "")
        found = self._rows("SELECT m.* FROM soil_members m JOIN soil_batches b ON b.batch_id=m.batch_id WHERE m.phone=? AND b.simulated=0 "
                           "ORDER BY b.created_at DESC", (phone,)) if phone else []
        self._take(found[0] if found else None, msg, phone, kind)

    def _take(self, m: dict | None, msg: dict, phone: str, kind: str) -> None:
        """One message of a farmer: what it is, and what happens with it."""
        found, m = bool(m), m or {"member_id": "", "batch_id": ""}
        part = msg.get(kind) if isinstance(msg.get(kind), dict) else {}
        media = str(part.get("id") or "") if kind in ("image", "document") else ""
        text = str(part.get("body") or part.get("text") or part.get("caption") or "")[:1000] or ("" if media else f"[{kind}]")
        row = {"message_id": "IN:" + str(msg.get("id") or uuid.uuid4().hex)[:200], "member_id": m["member_id"],
               "batch_id": m["batch_id"], "direction": "in", "kind": kind[:20], "body": text if found else "",
               "status": "media" if media and found else "received", "note": "" if found else f"unknown number ending {phone[-4:]}",
               "provider_id": "", "media_id": media, "at": self._stamp()}
        if not self._insert("soil_messages", row) or not found:
            return                                       # Meta sent it before, or we do not know this number
        if kind in ("reaction", "system"):
            return                                       # a thumbs up is not a message
        self._do("UPDATE soil_members SET last_in=? WHERE member_id=?", (self._stamp(), m["member_id"]))
        m = {**m, "last_in": self._stamp()}
        if text.strip().strip(".!").lower() in STOP_WORDS:
            self._do("UPDATE soil_members SET stopped=1 WHERE phone=?", (phone,))
        elif media:
            self._later()                                # the download; tried again on every tick until it works
        elif m["stopped"]:
            return                                       # he asked us to stop: kept for a person to read, no answer
        elif soil_values(text):                          # the results typed as text: kept, waits for a check like a photo
            rid = "SR-" + hashlib.sha256(row["message_id"].encode()).hexdigest()[:16].upper()
            self._insert("soil_reports", {"report_id": rid, "member_id": m["member_id"], "batch_id": m["batch_id"], "file_name": f"{rid}.txt",
                                          "mime": "text/plain", "size": len(text), "data": text.encode(), "state": "new",
                                          "at": self._stamp(), "found": soil_values(text)})
            self._answer(m, "values")
        elif not self._rows("SELECT 1 AS x FROM soil_reports WHERE member_id=? AND state<>'rejected'", (m["member_id"],)):
            self._answer(m, "ask" if kind in ("text", "button") else "clear")

    def _answer(self, m: dict, what: str) -> None:
        """A short answer, at most once a day of each kind, and never from a stopped batch."""
        b = self._batch(m["batch_id"])
        if b["status"] != "running" or not self._chat_open(m):
            return
        args = (b, m, f"{what}_{self._now().date().isoformat()}", TEXTS[m["language"]][what])
        if self.background:                              # Meta waits for our answer to its webhook: no sending in it
            threading.Thread(target=self._send, args=args, daemon=True).start()
        else:
            self._send(*args)

    def simulate(self, member_id: str, text: str) -> dict:
        """In a simulated batch only: what would happen if this farmer wrote this."""
        m, text = self._member(member_id), str(text or "").strip()[:1000]
        if not self._batch(m["batch_id"])["simulated"]:
            raise ValueError("this batch is real: only the farmer can write here")
        if not text:
            raise ValueError("type a message")
        self._take(m, {"id": uuid.uuid4().hex, "type": "text", "text": {"body": text}}, m["phone"], "text")
        return {"member_id": member_id}

    def _fetch(self, msg: dict) -> None:
        try:
            data = self.sender.fetch_media(msg["media_id"], MAX_FILE) if self.sender else None
            if data is None:
                return
            self._save(self._member(msg["member_id"]), data)
            status, note = "received", "report saved"
        except ValueError as exc:
            status, note = "received", str(exc)[:150]     # not a photo or PDF, or too big: never tried again
            self._answer(self._member(msg["member_id"]), "clear")
        except Exception as exc:
            old = datetime.fromisoformat(msg["at"]) < self._now() - timedelta(hours=6)
            status, note = "received" if old else "media", f"download failed ({getattr(exc, 'safe_text', type(exc).__name__)})"[:150]
        self._do("UPDATE soil_messages SET status=?, note=? WHERE message_id=?", (status, note, msg["message_id"]))

    # -- reports -----------------------------------------------------------------------------------------------------------
    def _save(self, m: dict, data: bytes) -> str:
        kind = sniff(data)
        if not kind:
            raise ValueError("not a photo (JPG, PNG) or PDF")
        if len(data) > MAX_FILE:
            raise ValueError("the file is bigger than 10 MB")
        # the same file sent twice is one report
        rid = "SR-" + hashlib.sha256(m["member_id"].encode() + data).hexdigest()[:16].upper()
        new = self._insert("soil_reports", {"report_id": rid, "member_id": m["member_id"], "batch_id": m["batch_id"],
                                            "file_name": f"{rid}.{kind[1]}", "mime": kind[0], "size": len(data), "data": data,
                                            "state": "new", "at": self._stamp(), "found": ""})
        if new and not m["stopped"]:
            self._answer(m, "thanks")
        return rid

    def add_report(self, member_id: str, file_b64: str) -> dict:
        """A report a person adds by hand: brought on paper, or sent to somebody's own phone."""
        import base64
        try:
            data = base64.b64decode(str(file_b64 or ""), validate=True)
        except ValueError:
            raise ValueError("the file could not be read") from None
        return {"report_id": self._save(self._member(member_id), data)}

    def check(self, report_id: str, good: bool) -> dict:
        """A person's check. Good: finished. Not usable: the farmer counts as missing again, and is asked for a better one at
        once if he wrote to us in the last 24 hours (WhatsApp's rule), else by the next reminder."""
        if not self._do("UPDATE soil_reports SET state=? WHERE report_id=?", ("checked" if good else "rejected", report_id)):
            raise KeyError(report_id)
        if not good:
            r = self._rows("SELECT member_id, mime FROM soil_reports WHERE report_id=?", (report_id,))[0]
            m = self._member(r["member_id"])
            if not m["stopped"] and not self._rows("SELECT 1 AS x FROM soil_reports WHERE member_id=? AND state<>'rejected'", (m["member_id"],)):
                self._answer(m, "ask" if r["mime"] == "text/plain" else "clear")
        return {"report_id": report_id}

    def report(self, report_id: str) -> File:
        rows = self._rows("SELECT file_name, mime, data FROM soil_reports WHERE report_id=?", (report_id,))
        if not rows:
            raise KeyError(report_id)
        return File(bytes(rows[0]["data"]), rows[0]["file_name"], rows[0]["mime"])

    # -- what the page shows -------------------------------------------------------------------------------------------------
    def _members(self, batch_id: str) -> list[dict]:
        out = {m["member_id"]: {**m, "start_status": "", "started_on": "", "has_report": False, "reports": [], "last": None}
               for m in self._rows("SELECT * FROM soil_members WHERE batch_id=? ORDER BY name, member_id", (batch_id,))}
        for x in self._rows("SELECT member_id, direction, kind, body, status, note, at FROM soil_messages WHERE batch_id=? ORDER BY at", (batch_id,)):
            m = out.get(x["member_id"])
            if m:
                if x["kind"] == "start" and x["direction"] == "out":
                    m["start_status"], m["started_on"], m["start_note"] = x["status"], x["at"][:10], x["note"]
                m["last"] = {k: x[k] for k in ("direction", "kind", "status", "note", "at")}
                if x["direction"] == "in":
                    m["said"] = (x["body"] or x["kind"])[:80] + (f" ({x['note']})" if x["note"] else "")
        for r in self._rows("SELECT report_id, member_id, mime, size, state, at, found FROM soil_reports WHERE batch_id=? ORDER BY at", (batch_id,)):
            m = out.get(r["member_id"])
            if m:
                m["reports"].append(r)
                m["has_report"] = m["has_report"] or r["state"] != "rejected"
        for m in out.values():
            states = {r["state"] for r in m["reports"]}
            m["status"] = ("Checked" if "checked" in states else "Waiting for check" if "new" in states else
                           "Stopped" if m["stopped"] else "Replied" if m["last_in"] else
                           "Not delivered" if m["start_status"] == "failed" else
                           "Message sent" if m["start_status"] in _SENT else "Not started")
        return list(out.values())

    def batch(self, batch_id: str) -> dict:
        b, members = self._batch(batch_id), self._members(batch_id)
        counts: dict[str, int] = {}
        for m in members:
            counts[m["status"]] = counts.get(m["status"], 0) + 1
        plan = schedule(date.fromisoformat(b["start_date"]), date.fromisoformat(b["deadline"]))
        return {**b, "counts": counts, "total": len(members), "plan": [{"date": d.isoformat(), "kind": k} for d, k in sorted(plan.items())],
                "members": [{"member_id": m["member_id"], "name": m["name"], "phone": "******" + m["phone"][-4:], "village": m["village"],
                             "language": LANGUAGES[m["language"]], "status": m["status"], "note": m.get("start_note") or "",
                             "last": m["last"], "said": m.get("said", ""), "reports": m["reports"], "chat_open": self._chat_open(m)} for m in members]}

    def overview(self) -> dict:
        ids = [r["batch_id"] for r in self._rows("SELECT batch_id FROM soil_batches ORDER BY created_at DESC")]
        batches = []
        for i in ids:
            b = self.batch(i)
            b.pop("members")
            batches.append(b)
        unknown = self._rows("SELECT COUNT(*) AS n FROM soil_messages WHERE direction='in' AND member_id=''")[0]["n"]
        return {"batches": batches, "live": bool(self.sender), "receiving": bool(self.sender and self.secret), "unknown": unknown,
                "languages": LANGUAGES, "texts": {c: t["start"] for c, t in TEXTS.items()}}

    def messages(self, member_id: str) -> list[dict]:
        self._member(member_id)
        return self._rows("SELECT direction, kind, body, status, note, at FROM soil_messages WHERE member_id=? ORDER BY at", (member_id,))

    def download(self, batch_id: str) -> File:
        """Everything of one batch: a list in Excel and the report files, named after the farmers."""
        import openpyxl
        b = self._batch(batch_id)
        safe = lambda s: re.sub(r"[^\w-]+", "_", s, flags=re.A).strip("_") or "farmer"     # noqa: E731
        plain = lambda s: ("'" + s) if s[:1] in "=+-@" else s                             # noqa: E731  (never a formula)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Farmer", "Village", "Phone (last 4)", "Language", "Status", "Values typed by the farmer", "Report files", "Received on", "Batch ID", "Farmer ID"])
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for m in self._members(batch_id):
                files = []
                for n, r in enumerate((r for r in m["reports"] if r["state"] != "rejected"), 1):
                    f = self.report(r["report_id"])
                    files.append(f"{safe(m['name'])}_{m['member_id'][-6:]}_{n}.{f.name.rsplit('.', 1)[-1]}")
                    z.writestr("reports/" + files[-1], f.data)
                ws.append([plain(m["name"]), plain(m["village"]), m["phone"][-4:], LANGUAGES[m["language"]], m["status"],
                           "; ".join(r["found"] for r in m["reports"] if r["found"] and r["state"] != "rejected"), ", ".join(files),
                           m["reports"][0]["at"][:10] if m["reports"] else "", batch_id, m["member_id"]])
            sheet = io.BytesIO()
            wb.save(sheet)
            z.writestr("farmers.xlsx", sheet.getvalue())
        return File(buf.getvalue(), f"soil_tests_{safe(b['name'])}.zip", "application/zip")

    # -- the page's addresses (under /api/pre-onboarding, signed-in users only: see server.py) -----------------------------------
    def get(self, parts: list[str]):
        if not parts:
            return 200, self.overview()
        if parts[0] == "reports" and len(parts) == 2:
            return 200, self.report(parts[1])
        if parts[0] == "members" and len(parts) == 3 and parts[2] == "messages":
            return 200, self.messages(parts[1])
        if len(parts) == 1:
            return 200, self.batch(parts[0])
        if len(parts) == 2 and parts[1] == "download":
            return 200, self.download(parts[0])
        return 404, {"error": "not found"}

    def post(self, parts: list[str], body: dict):
        if not parts:
            return 201, self.create(body)
        if parts == ["preview"]:
            return 200, self.preview(body)
        if parts[0] == "members" and len(parts) == 3 and parts[2] in ("report", "reply", "simulate"):
            return 201, (self.add_report(parts[1], body.get("file")) if parts[2] == "report" else
                         getattr(self, parts[2])(parts[1], body.get("text")))
        if parts[0] == "reports" and len(parts) == 3 and parts[2] == "check":
            return 200, self.check(parts[1], body.get("good") is True)
        if len(parts) == 2 and parts[1] in ("remind", "retry", "stop"):
            return 200, getattr(self, parts[1])(parts[0])
        return 404, {"error": "not found"}
