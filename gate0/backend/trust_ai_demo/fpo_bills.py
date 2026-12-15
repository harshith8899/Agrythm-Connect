"""FPO input bills, printed-bill OCR verification, agronomist review, simulated calls, and 6-hour WhatsApp reminder queue (ACK-121)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
MAX_IMAGE_BYTES = 5 * 1024 * 1024
ALLOWED_MIMES = {"image/png", "image/jpeg", "image/webp"}
SIX_HOURS = timedelta(hours=6)
TWELVE_HOURS = timedelta(hours=12)

_UNIT_MAP = {
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g",
    "kg": "kg", "kgs": "kg", "kilogram": "kg", "kilograms": "kg",
    "mg": "mg", "milligram": "mg", "milligrams": "mg",
    "ml": "ml", "millilitre": "ml", "millilitres": "ml", "milliliter": "ml", "milliliters": "ml",
    "l": "l", "lt": "l", "ltr": "l", "litre": "l", "litres": "l", "liter": "l", "liters": "l",
    "packet": "packet", "packets": "packet", "pkt": "packet", "pkts": "packet",
    "bottle": "bottle", "bottles": "bottle", "btl": "bottle",
    "bag": "bag", "bags": "bag", "unit": "unit", "units": "unit",
}

FPO_SCHEMA = """
CREATE TABLE IF NOT EXISTS fpo_bills(
  bill_id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE,
  farmer_id TEXT NOT NULL,
  farmer_name TEXT NOT NULL,
  advisory_id TEXT NOT NULL,
  advisory_version INT NOT NULL,
  fpo_operator TEXT DEFAULT '',
  assigned_agronomist TEXT DEFAULT '',
  fulfilment_mode TEXT NOT NULL CHECK (fulfilment_mode IN ('pickup', 'delivery')),
  delivery_date TEXT DEFAULT '',
  bill_date TEXT DEFAULT '',
  image_mime TEXT NOT NULL,
  image_data_url TEXT NOT NULL,
  image_sha256 TEXT NOT NULL,
  raw_ocr_text TEXT DEFAULT '',
  ocr_available INT NOT NULL DEFAULT 0,
  extracted_json TEXT NOT NULL,
  approved_items_json TEXT NOT NULL,
  total_cost REAL,
  status TEXT NOT NULL CHECK (status IN ('Needs Agronomist Review', 'Products Ready', 'Rejected')),
  review_reasons TEXT NOT NULL,
  version_changed INT NOT NULL DEFAULT 0,
  approved_by TEXT DEFAULT '',
  approved_at TEXT DEFAULT '',
  approval_reason TEXT DEFAULT '',
  review_history TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fpo_bills_farmer ON fpo_bills(farmer_id);
CREATE INDEX IF NOT EXISTS idx_fpo_bills_agro ON fpo_bills(assigned_agronomist, status);

CREATE TABLE IF NOT EXISTS fpo_bill_calls(
  call_id TEXT PRIMARY KEY,
  bill_id TEXT NOT NULL UNIQUE,
  farmer_id TEXT NOT NULL,
  trigger_source TEXT NOT NULL,
  script TEXT NOT NULL,
  transcript TEXT NOT NULL,
  outcome TEXT NOT NULL,
  informed INT NOT NULL DEFAULT 1,
  acknowledged INT NOT NULL DEFAULT 1,
  ack_note TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agronomist_notifications(
  notif_id TEXT PRIMARY KEY,
  bill_id TEXT NOT NULL UNIQUE,
  farmer_id TEXT NOT NULL,
  assigned_agronomist TEXT NOT NULL,
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'unread' CHECK (status IN ('unread', 'read', 'resolved')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS whatsapp_reminder_queue(
  reminder_id TEXT PRIMARY KEY,
  bill_id TEXT NOT NULL UNIQUE,
  farmer_id TEXT NOT NULL,
  recipient_agronomist TEXT NOT NULL,
  recipient_role TEXT NOT NULL DEFAULT 'agronomist',
  due_at TEXT NOT NULL,
  queued_at TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued', 'cancelled', 'skipped', 'sent')),
  status_note TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fpo_notifications(
  notif_id TEXT PRIMARY KEY,
  farmer_id TEXT NOT NULL,
  fpo_operator TEXT NOT NULL,
  advisory_id TEXT NOT NULL,
  advisory_version INTEGER NOT NULL,
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'unread' CHECK (status IN ('unread', 'read', 'resolved')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fpo_notif_op ON fpo_notifications(fpo_operator, status);

CREATE TABLE IF NOT EXISTS bill_delivery_followups(
  followup_id TEXT PRIMARY KEY,
  bill_id TEXT NOT NULL UNIQUE,
  farmer_id TEXT NOT NULL,
  advisory_id TEXT NOT NULL,
  attempt_count INT NOT NULL DEFAULT 0,
  status TEXT NOT NULL CHECK (status IN ('scheduled', 'rescheduled', 'completed')),
  due_at TEXT NOT NULL,
  last_called_at TEXT DEFAULT '',
  last_call_id TEXT DEFAULT '',
  delivery_confirmed INT NOT NULL DEFAULT 0,
  advisory_delivered INT NOT NULL DEFAULT 0,
  last_summary TEXT DEFAULT '',
  history TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_delivery_followups_due ON bill_delivery_followups(status, due_at);
"""


def ensure_fpo_schema(conn) -> None:
    conn.executescript(FPO_SCHEMA)
    is_pg = hasattr(conn, "_run")
    if not is_pg:
        # Migrate older SQLite fpo_bills tables that lacked 'Rejected' in the status CHECK constraint
        row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='fpo_bills'").fetchone()
        if row and row[0] and "'Rejected'" not in row[0]:
            conn.executescript("""
                DROP TABLE IF EXISTS fpo_bills_mig;
                CREATE TABLE fpo_bills_mig(
                  bill_id TEXT PRIMARY KEY,
                  idempotency_key TEXT UNIQUE,
                  farmer_id TEXT NOT NULL,
                  farmer_name TEXT NOT NULL,
                  advisory_id TEXT NOT NULL,
                  advisory_version INT NOT NULL,
                  fpo_operator TEXT DEFAULT '',
                  assigned_agronomist TEXT DEFAULT '',
                  fulfilment_mode TEXT NOT NULL CHECK (fulfilment_mode IN ('pickup', 'delivery')),
                  delivery_date TEXT DEFAULT '',
                  bill_date TEXT DEFAULT '',
                  image_mime TEXT NOT NULL,
                  image_data_url TEXT NOT NULL,
                  image_sha256 TEXT NOT NULL,
                  raw_ocr_text TEXT DEFAULT '',
                  ocr_available INT NOT NULL DEFAULT 0,
                  extracted_json TEXT NOT NULL,
                  approved_items_json TEXT NOT NULL,
                  total_cost REAL,
                  status TEXT NOT NULL CHECK (status IN ('Needs Agronomist Review', 'Products Ready', 'Rejected')),
                  review_reasons TEXT NOT NULL,
                  version_changed INT NOT NULL DEFAULT 0,
                  approved_by TEXT DEFAULT '',
                  approved_at TEXT DEFAULT '',
                  approval_reason TEXT DEFAULT '',
                  review_history TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                );
                INSERT INTO fpo_bills_mig SELECT * FROM fpo_bills;
                DROP TABLE fpo_bills;
                ALTER TABLE fpo_bills_mig RENAME TO fpo_bills;
                CREATE INDEX IF NOT EXISTS idx_fpo_bills_farmer ON fpo_bills(farmer_id);
                CREATE INDEX IF NOT EXISTS idx_fpo_bills_agro ON fpo_bills(assigned_agronomist, status);
            """)
        call_cols = {r[1] for r in conn.execute("PRAGMA table_info(fpo_bill_calls)").fetchall()}
    else:
        call_cols = {
            r[0]
            for r in conn._run(
                "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s",
                ("fpo_bill_calls",),
            ).fetchall()
        }
    if "informed" not in call_cols:
        conn.execute("ALTER TABLE fpo_bill_calls ADD COLUMN informed INT NOT NULL DEFAULT 1")
    if "acknowledged" not in call_cols:
        conn.execute("ALTER TABLE fpo_bill_calls ADD COLUMN acknowledged INT NOT NULL DEFAULT 1")
    if "ack_note" not in call_cols:
        conn.execute("ALTER TABLE fpo_bill_calls ADD COLUMN ack_note TEXT DEFAULT ''")
    conn.commit()


def normalize_unit(unit: str) -> str:
    clean = re.sub(r"[^a-z]", "", str(unit or "").strip().lower())
    return _UNIT_MAP.get(clean, clean)


def _to_base_qty(qty: float, unit: str) -> tuple[float, str]:
    u = normalize_unit(unit)
    if u == "kg":
        return float(qty) * 1000.0, "g"
    if u == "mg":
        return float(qty) / 1000.0, "g"
    if u == "l":
        return float(qty) * 1000.0, "ml"
    return float(qty), u


def quantities_match(q1: float, u1: str, q2: float, u2: str) -> bool:
    v1, b1 = _to_base_qty(q1, u1)
    v2, b2 = _to_base_qty(q2, u2)
    return bool(b1) and b1 == b2 and abs(v1 - v2) <= 1e-4


def norm_product(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%+\s]", " ", str(name or "").lower())).strip()


def validate_and_decode_image(image_data: str, filename: str = "", content_type: str = "") -> tuple[str, bytes, str]:
    """Validate base64 data URL or raw base64 image against type (PNG/JPEG/WEBP) and max size (5 MB)."""
    raw_in = str(image_data or "").strip()
    if not raw_in:
        raise ValueError("Bill image is required")
    declared_mime = str(content_type or "").strip().lower()
    b64_part = raw_in
    if raw_in.startswith("data:"):
        m = re.match(r"^data:([^;,]+);base64,(.+)$", raw_in, re.S | re.I)
        if not m:
            raise ValueError("Invalid image data URL")
        declared_mime = m.group(1).strip().lower()
        b64_part = m.group(2).strip()
    try:
        img_bytes = base64.b64decode(b64_part, validate=True)
    except Exception:
        raise ValueError("Bill image must be valid base64 image data") from None
    if not img_bytes:
        raise ValueError("Bill image file is empty")
    if len(img_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("Bill image exceeds maximum size of 5 MB")

    # Verify magic bytes so spoofed non-images cannot sneak through
    if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        detected = "image/png"
    elif img_bytes.startswith(b"\xff\xd8\xff"):
        detected = "image/jpeg"
    elif len(img_bytes) >= 12 and img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        detected = "image/webp"
    else:
        raise ValueError("Unsupported image format: upload a PNG, JPEG, or WEBP photo")

    if declared_mime in ("image/jpg",):
        declared_mime = "image/jpeg"
    if declared_mime and declared_mime not in ALLOWED_MIMES:
        raise ValueError("Unsupported image MIME type: use PNG, JPEG, or WEBP")

    data_url = f"data:{detected};base64,{base64.b64encode(img_bytes).decode('ascii')}"
    return detected, img_bytes, data_url


def find_tesseract_cmd(env: dict | None = None) -> str:
    e = env if env is not None else os.environ
    explicit = str(e.get("TESSERACT_CMD") or "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit
    return shutil.which("tesseract") or ""


def run_tesseract_ocr(image_bytes: bytes, mime: str, env: dict | None = None) -> tuple[bool, str, str]:
    """Run Tesseract OCR on image bytes when installed; gracefully report unavailability otherwise."""
    cmd = find_tesseract_cmd(env)
    if cmd:
        ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(mime, ".png")
        tmp_path = ""
        try:
            with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
                tf.write(image_bytes)
                tmp_path = tf.name
            proc = subprocess.run(
                [cmd, tmp_path, "stdout", "--psm", "6"],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode == 0:
                return True, proc.stdout or "", ""
            return False, "", (proc.stderr or f"tesseract exit {proc.returncode}").strip()[:200]
        except Exception as exc:
            return False, "", f"Tesseract OCR failed ({type(exc).__name__})"
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore
        import io
        text = pytesseract.image_to_string(Image.open(io.BytesIO(image_bytes)))
        return True, text or "", ""
    except Exception:
        return False, "", "OCR is not configured in this environment (set GEMINI_API_KEY or install Tesseract OCR)"


def _normalize_gemini_bill_payload(payload: dict) -> tuple[dict, str]:
    """Normalize structured JSON returned by Gemini Vision into the internal extracted bill schema."""
    farmer_ref = str(payload.get("farmer_ref") or "").strip()
    fid_raw = str(payload.get("farmer_id") or farmer_ref or "").strip()
    fid_match = re.search(r"\b(TA-F\d+)\b", fid_raw, re.I)
    farmer_id = fid_match.group(1).upper() if fid_match else ""
    bill_date = str(payload.get("bill_date") or "").strip()[:20]
    handwritten = bool(payload.get("handwritten_or_unclear"))

    clean_items: list[dict] = []
    for it in (payload.get("items") or []):
        if not isinstance(it, dict):
            continue
        prod = str(it.get("product") or "").strip()
        try:
            qty = float(it.get("quantity"))
        except (TypeError, ValueError):
            qty = 0.0
        unit = normalize_unit(str(it.get("unit") or ""))
        amt_raw = it.get("amount")
        try:
            amount = float(amt_raw) if amt_raw not in (None, "") else None
        except (TypeError, ValueError):
            amount = None
        if prod and qty > 0 and unit:
            clean_items.append({"product": prod, "quantity": qty, "unit": unit, "amount": amount})

    tot_raw = payload.get("total_cost")
    try:
        total_cost = float(tot_raw) if tot_raw not in (None, "") else None
    except (TypeError, ValueError):
        total_cost = None

    raw_text = str(payload.get("raw_text") or "").strip()
    if not raw_text:
        lines = []
        if farmer_ref or farmer_id:
            lines.append(f"Farmer: {farmer_ref or farmer_id}")
        if bill_date:
            lines.append(f"Bill Date: {bill_date}")
        for it in clean_items:
            amt_txt = f" | Amount: Rs {it['amount']:.2f}" if it["amount"] is not None else ""
            lines.append(f"Item: {it['product']} | Qty: {it['quantity']:g} {it['unit']}{amt_txt}")
        if total_cost is not None:
            lines.append(f"Total: Rs {total_cost:.2f}")
        raw_text = "\n".join(lines)

    extracted = {
        "farmer_ref": farmer_ref,
        "farmer_id": farmer_id,
        "bill_date": bill_date,
        "items": clean_items,
        "total_cost": total_cost,
        "handwritten_or_unclear": handwritten,
    }
    return extracted, raw_text


def _normalize_photo_type(photo_type: str = "") -> str:
    pt = str(photo_type or "bill").strip().lower()
    if pt in ("", "bill"):
        return "bill"
    if pt in ("products", "product"):
        return "products"
    raise ValueError("photo_type must be 'bill' or 'products'")


def run_gemini_ocr(
    image_bytes: bytes,
    mime: str,
    env: dict | None = None,
    opener=urllib.request.urlopen,
    *,
    photo_type: str = "bill",
) -> tuple[bool, str, dict | None, str]:
    """Extract bill or physical-products fields cleanly via Gemini Vision REST API (standard-library urllib)."""
    e = env if env is not None else os.environ
    api_key = str(e.get("GEMINI_API_KEY") or e.get("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        return False, "", None, "GEMINI_API_KEY is not configured"
    pref_model = str(e.get("GEMINI_OCR_MODEL") or "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    models_to_try = []
    for m in (
        pref_model,
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-flash-lite-latest",
        "gemini-flash-latest",
    ):
        if m and m not in models_to_try:
            models_to_try.append(m)
    ptype = _normalize_photo_type(photo_type)
    if ptype == "products":
        prompt = (
            "Inspect this photo of agricultural FPO products (bottles, packets, pouches, or bags) and return JSON only matching this exact schema:\n"
            "{\n"
            '  "handwritten_or_unclear": boolean,\n'
            '  "raw_text": string,\n'
            '  "farmer_ref": string,\n'
            '  "farmer_id": string,\n'
            '  "bill_date": string,\n'
            '  "items": [{"product": string, "quantity": number, "unit": string, "amount": number | null}],\n'
            '  "total_cost": number | null\n'
            "}\n"
            "Rules:\n"
            "- Read visible product names and total net pack quantities/units from labels or packs (e.g. 2 bottles x 250 ml = quantity 500, unit ml; 1 packet x 500 g = quantity 500, unit g).\n"
            "- Set handwritten_or_unclear=true only if labels are blurry, obscured, or unreadable; do not guess values.\n"
            "- Leave farmer_ref, farmer_id, bill_date, and total_cost empty or null unless clearly visible."
        )
    else:
        prompt = (
            "Read this agricultural FPO store bill image and return JSON only matching this exact schema:\n"
            "{\n"
            '  "handwritten_or_unclear": boolean,\n'
            '  "raw_text": string,\n'
            '  "farmer_ref": string,\n'
            '  "farmer_id": string,\n'
            '  "bill_date": string,\n'
            '  "items": [{"product": string, "quantity": number, "unit": string, "amount": number | null}],\n'
            '  "total_cost": number | null\n'
            "}\n"
            "Rules:\n"
            "- Set handwritten_or_unclear=true if handwritten, blurry, cropped, or illegible; do not guess values.\n"
            "- Extract purchased quantities and units (g, kg, ml, l, packet, bottle, bag, unit), NOT spray dilution doses.\n"
            "- Normalize bill_date as YYYY-MM-DD when clearly printed."
        )
    body = json.dumps({
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": mime, "data": base64.b64encode(image_bytes).decode("ascii")}},
                {"text": prompt},
            ]
        }],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
        },
    }).encode("utf-8")

    resp = None
    last_err = ""
    for model in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        )
        try:
            with opener(req, timeout=25) as r:
                resp = json.loads(r.read().decode("utf-8") or "{}")
                break
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                err_obj = json.loads(exc.read().decode("utf-8") or "{}")
                detail = str(((err_obj.get("error") or {}).get("message")) or "").strip()[:120]
            except Exception:
                pass
            last_err = f"Gemini OCR failed (HTTP {exc.code}{': ' + detail if detail else ''})"
            if exc.code in (404, 429, 500, 502, 503, 504):
                continue
            return False, "", None, last_err
        except Exception as exc:
            return False, "", None, f"Gemini OCR failed ({type(exc).__name__})"

    if resp is None:
        return False, "", None, last_err or "Gemini OCR failed"

    candidates = resp.get("candidates") or []
    parts = (((candidates[0] if candidates else {}).get("content") or {}).get("parts") or [])
    text_out = "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()
    if text_out.startswith("```"):
        text_out = re.sub(r"^```(?:json)?\s*|\s*```$", "", text_out, flags=re.S).strip()
    if not text_out:
        return False, "", None, "Gemini OCR returned empty output"
    try:
        parsed = json.loads(text_out)
    except ValueError:
        return True, text_out, None, ""
    if not isinstance(parsed, dict):
        return True, text_out, None, ""
    extracted, raw_text = _normalize_gemini_bill_payload(parsed)
    return True, raw_text, extracted, ""


def parse_printed_bill_text(raw_text: str) -> dict:
    """Parse printed demo FPO bill lines into farmer reference, bill date, product rows, and total cost."""
    text = str(raw_text or "").strip()
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines() if ln.strip()]
    low = text.lower()
    handwritten = bool(re.search(r"\b(?:handwritten|illegible|blurry|unreadable)\b", low))

    farmer_ref = ""
    farmer_id = ""
    bill_date = ""
    total_cost: float | None = None
    items: list[dict] = []

    for ln in lines:
        if not farmer_id:
            m_fid = re.search(r"\b(TA-F\d+)\b", ln, re.I)
            if m_fid:
                farmer_id = m_fid.group(1).upper()
        m_farmer = re.match(r"^(?:farmer(?:\s+name|\s+ref)?|name)\s*[:\-]\s*(.+)$", ln, re.I)
        if m_farmer and not farmer_ref:
            farmer_ref = re.sub(r"\(\s*TA-F\d+\s*\)", "", m_farmer.group(1), flags=re.I).strip()
        m_date = re.match(r"^(?:bill\s+date|date)\s*[:\-]\s*([0-9]{4}-[0-9]{2}-[0-9]{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", ln, re.I)
        if m_date and not bill_date:
            bill_date = m_date.group(1).strip()
        m_tot = re.match(r"^(?:final\s+payable\s+total|payable\s+total|grand\s+total|total(?:\s+cost|\s+amount)?)\s*[:\-]?\s*(?:rs\.?|inr|₹)?\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)", ln, re.I)
        if m_tot:
            total_cost = float(m_tot.group(1).replace(",", ""))
            continue
        # Product rows: "Item: Mancozeb 75% WP | Qty: 500 g | Amount: Rs 320.00"
        m_pipe = re.match(
            r"^(?:item|product)?\s*[:\-]?\s*([^|]+?)\s*\|\s*(?:qty|quantity)\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*([A-Za-z]+)(?:\s*\|\s*(?:amt|amount|price|cost)?\s*[:\-]?\s*(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d{1,2})?))?",
            ln,
            re.I,
        )
        if m_pipe:
            prod = m_pipe.group(1).strip()
            qty = float(m_pipe.group(2))
            unit = normalize_unit(m_pipe.group(3))
            amt = float(m_pipe.group(4)) if m_pipe.group(4) else None
            if prod and not re.match(r"^(?:farmer|bill\s+date|total|agrythm)", prod, re.I):
                items.append({"product": prod, "quantity": qty, "unit": unit, **({"amount": amt} if amt is not None else {})})
                continue
        # Alternate printed row: "1. Mancozeb 75% WP - 500 g - Rs 320.00"
        m_dash = re.match(
            r"^(?:\d+[\.\)]\s*)?([A-Za-z][A-Za-z0-9%+\-\s]{2,50}?)\s*(?:—|--|-)\s*(\d+(?:\.\d+)?)\s*([A-Za-z]+)(?:\s*(?:—|--|-)\s*(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d{1,2})?))?$",
            ln,
            re.I,
        )
        if m_dash:
            prod = m_dash.group(1).strip()
            qty = float(m_dash.group(2))
            unit = normalize_unit(m_dash.group(3))
            amt = float(m_dash.group(4)) if m_dash.group(4) else None
            items.append({"product": prod, "quantity": qty, "unit": unit, **({"amount": amt} if amt is not None else {})})

    return {
        "farmer_ref": farmer_ref,
        "farmer_id": farmer_id,
        "bill_date": bill_date,
        "items": items,
        "total_cost": total_cost,
        "handwritten_or_unclear": handwritten,
    }


def normalize_advisory_purchase_items(advisory: dict | None) -> tuple[list[dict], list[str]]:
    """Return (items_with_explicit_purchase_qty, missing_reasons). Spray doses NEVER count as purchase qty."""
    if not advisory or not advisory.get("items"):
        return [], ["Farmer has no approved advisory items"]
    out: list[dict] = []
    missing: list[str] = []
    for raw in advisory["items"]:
        if not isinstance(raw, dict):
            continue
        prod = str(raw.get("product") or "").strip()
        if not prod:
            continue
        dose_text = str(raw.get("dose") or "").strip().lower()
        # Non-chemical procedural steps like "Repeat spray" / dose "-" don't require purchasing a chemical pack
        if dose_text in ("-", "same dose", "none", "n/a") or prod.lower() in ("repeat spray", "remove affected clumps"):
            continue
        raw_qty = raw.get("purchase_quantity")
        raw_unit = str(raw.get("purchase_unit") or "").strip()
        try:
            qty_val = float(raw_qty) if raw_qty not in (None, "") else None
        except (TypeError, ValueError):
            qty_val = None
        unit_norm = normalize_unit(raw_unit)
        if qty_val is None or qty_val <= 0 or not unit_norm:
            missing.append(
                f"Advisory item '{prod}' has no explicit approved purchase quantity (spray dose is not a purchase quantity)"
            )
        else:
            out.append({"product": prod, "quantity": qty_val, "unit": unit_norm})
    if not out and not missing:
        missing.append("Approved advisory lists no purchasable input items")
    return out, missing


def verify_bill_against_advisory(
    *,
    farmer: dict,
    advisory: dict | None,
    ocr_available: bool,
    ocr_error: str,
    extracted: dict,
    photo_type: str = "bill",
) -> tuple[bool, list[str], list[dict]]:
    """Verify OCR/vision output against farmer identity (for bills), approved advisory version, and purchase quantities."""
    ptype = _normalize_photo_type(photo_type)
    is_products_photo = ptype == "products"
    reasons: list[str] = []
    if not ocr_available:
        reasons.append(ocr_error or "OCR is unavailable; agronomist review required")
        return False, reasons, []
    if extracted.get("handwritten_or_unclear"):
        reasons.append("Product labels appear blurry or unclear" if is_products_photo else "Bill appears handwritten or unclear")
    if not advisory or advisory.get("status") != "approved":
        reasons.append("Farmer does not have an approved advisory matching this bill")

    # Farmer identity match on extracted text (required for store bills; optional on raw products photo)
    ext_fid = str(extracted.get("farmer_id") or "").strip().upper()
    ext_name = norm_product(extracted.get("farmer_ref") or "")
    exp_fid = str(farmer.get("farmer_id") or "").strip().upper()
    exp_name = norm_product(farmer.get("name") or "")
    if not ext_fid and not ext_name:
        if not is_products_photo:
            reasons.append("Farmer name or reference is missing on the bill")
    else:
        fid_ok = bool(ext_fid and ext_fid == exp_fid)
        name_ok = bool(ext_name and (ext_name == exp_name or exp_name in ext_name or ext_name in exp_name))
        if ext_fid and not fid_ok:
            reasons.append(f"Bill farmer reference {ext_fid} does not match {exp_fid}")
        elif not ext_fid and not name_ok:
            reasons.append(f"Bill farmer name '{extracted.get('farmer_ref')}' does not match '{farmer.get('name')}'")

    ext_items = extracted.get("items") or []
    if not ext_items:
        reasons.append(
            "No product labels with quantity and unit could be read from the products photo"
            if is_products_photo else
            "No product rows with quantity and unit could be extracted from the bill"
        )
    total_cost = extracted.get("total_cost")
    if not is_products_photo and (total_cost is None or float(total_cost) <= 0):
        reasons.append("Final payable total is missing on the bill")

    expected_items, missing_qty = normalize_advisory_purchase_items(advisory)
    reasons.extend(missing_qty)

    if expected_items and ext_items:
        ext_by_name = {norm_product(it["product"]): it for it in ext_items}
        matched_ext_keys: set[str] = set()
        for exp in expected_items:
            exp_key = norm_product(exp["product"])
            hit = ext_by_name.get(exp_key)
            if not hit:
                # Partial/substring fallback within reason
                for k, v in ext_by_name.items():
                    if k and (exp_key in k or k in exp_key):
                        hit = v
                        exp_key = k
                        break
            if not hit:
                reasons.append(f"Approved product '{exp['product']}' is missing from bill")
                continue
            matched_ext_keys.add(exp_key)
            if not quantities_match(hit["quantity"], hit["unit"], exp["quantity"], exp["unit"]):
                reasons.append(
                    f"Quantity mismatch for '{exp['product']}': bill shows {hit['quantity']:g} {hit['unit']}, advisory approves {exp['quantity']:g} {exp['unit']}"
                )
        for k, extra in ext_by_name.items():
            if k not in matched_ext_keys:
                reasons.append(f"Unexpected extra product on bill: '{extra['product']}'")

    ok = len(reasons) == 0
    return ok, reasons, (ext_items if ok else [])


def check_manual_items_match_advisory(items: list[dict], advisory: dict | None) -> list[str]:
    """Return list of mismatch descriptions between corrected/approved bill items and advisory purchase quantities."""
    diffs: list[str] = []
    expected_items, missing_qty = normalize_advisory_purchase_items(advisory)
    diffs.extend(missing_qty)
    if not items:
        diffs.append("At least one bill product row is required")
        return diffs
    by_name = {norm_product(it["product"]): it for it in items}
    if expected_items:
        matched: set[str] = set()
        for exp in expected_items:
            key = norm_product(exp["product"])
            hit = by_name.get(key) or next((v for k, v in by_name.items() if k and (key in k or k in key)), None)
            if not hit:
                diffs.append(f"Missing approved product '{exp['product']}'")
                continue
            matched.add(norm_product(hit["product"]))
            if not quantities_match(hit["quantity"], hit["unit"], exp["quantity"], exp["unit"]):
                diffs.append(
                    f"{exp['product']} adjusted to {hit['quantity']:g} {hit['unit']} (approved: {exp['quantity']:g} {exp['unit']})"
                )
        for k, extra in by_name.items():
            if k not in matched:
                diffs.append(f"Includes extra product '{extra['product']}' not in approved advisory")
    return diffs


def build_bill_call_script(
    *,
    farmer_name: str,
    items: list[dict],
    total_cost: float | None,
    fulfilment_mode: str,
    delivery_date: str = "",
) -> str:
    """Generate spoken simulated farmer call script covering products, quantities, total cost (when known), and exact fulfilment text."""
    parts = []
    for it in items:
        q = float(it["quantity"])
        q_txt = f"{int(q)}" if q.is_integer() else f"{q:g}"
        parts.append(f"{it['product']} ({q_txt} {it['unit']})")
    item_summary = ", ".join(parts)
    tot = float(total_cost) if total_cost not in (None, "") else 0.0
    cost_clause = (f" Total cost is Rs {int(tot)}." if tot.is_integer() else f" Total cost is Rs {tot:.2f}.") if tot > 0 else ""

    if fulfilment_mode == "pickup":
        tail = "Your products are ready for pickup at the FPO."
    elif delivery_date:
        tail = f"Your products will be delivered by {delivery_date}."
    else:
        tail = "Your products will be delivered soon."

    return (
        f"Namaste {farmer_name}, calling from team Agrythm about your approved FPO inputs: "
        f"{item_summary}.{cost_clause} {tail}"
    )


def build_bill_call_transcript(farmer_name: str, script: str, *, outcome: str = "Completed", ack_note: str = "") -> list[dict]:
    if outcome == "Unresolved":
        reply = f"(simulated) {farmer_name} did not answer the call."
    elif outcome == "Follow-up Required":
        reply = f"(simulated) {farmer_name} asked for a callback later."
    elif outcome == "Human Escalation":
        reply = f"(simulated) {farmer_name} reported a question/issue instead of confirming."
    else:
        reply = f"(simulated) {farmer_name} acknowledged the order and total cost."
    return [
        {"speaker": "Agent", "text": script},
        {"speaker": "Farmer", "text": ack_note or reply},
    ]


def _fmt_delay(minutes: int) -> str:
    if minutes <= 0:
        return "now"
    if minutes % 60 == 0 and minutes >= 60:
        h = minutes // 60
        return "1 hour" if h == 1 else f"{h} hours"
    return "1 minute" if minutes == 1 else f"{minutes} minutes"


def build_delivery_advisory_script(
    farmer_name: str,
    advisory: dict | None,
    items: list[dict] | None = None,
    *,
    delivered: bool,
    retry_minutes: int = 360,
) -> str:
    """Spoken script for delivery follow-up check: explains usage instructions when delivered, or schedules retry."""
    if not delivered:
        return (
            f"Namaste {farmer_name}, calling from team Agrythm to check whether your FPO inputs have been delivered. "
            f"Since the products have not been delivered yet, we will call again after {_fmt_delay(retry_minutes)} to check delivery and share your advisory instructions."
        )
    adv_items = list((advisory or {}).get("items") or items or [])
    steps = []
    for idx, it in enumerate(adv_items, 1):
        prod = str(it.get("product") or "").strip()
        if not prod:
            continue
        bits = [str(it.get(k) or "").strip() for k in ("dose", "method", "timing")]
        detail = "; ".join(b for b in bits if b and b != "-")
        steps.append(f"{idx}. {prod}: {detail}." if detail else f"{idx}. {prod}.")
    notes = str((advisory or {}).get("notes") or "").strip()
    usage_text = " ".join(steps) + (f" Notes: {notes}" if notes else "")
    return (
        f"Namaste {farmer_name}, calling from team Agrythm to check whether your FPO products have been delivered. "
        f"Thank you for confirming delivery. Here is how to use your products as advised: {usage_text}"
    )


class FpoBillStore:
    """Manages FPO bills, printed OCR check, agronomist review notifications, simulated calls, and 6-hour reminders."""

    def __init__(self, conn, lock, now_fn, record_outcome_fn, env: dict | None = None, ocr_fn=None, opener=urllib.request.urlopen):
        self.db = conn
        self.lock = lock
        self._now = now_fn
        self._record_outcome = record_outcome_fn
        self.env = env if env is not None else os.environ
        self.ocr_fn = ocr_fn
        self._open = opener
        self.followup_delay_min = self._parse_min(self.env.get("FPO_DELIVERY_FOLLOWUP_MIN"), 720)
        self.followup_retry_min = self._parse_min(self.env.get("FPO_DELIVERY_RETRY_MIN"), 360)
        with self.lock:
            ensure_fpo_schema(self.db)

    @staticmethod
    def _parse_min(val, default_min: int) -> int:
        try:
            n = int(float(str(val or "").strip()))
            return max(0, min(1440, n))
        except (TypeError, ValueError):
            return default_min

    def set_followup_delays(self, followup_min: int, retry_min: int) -> int:
        """Update FPO delivery follow-up & retry delays and reschedule pending follow-up rows."""
        self.followup_delay_min = max(0, min(1440, int(followup_min)))
        self.followup_retry_min = max(0, min(1440, int(retry_min)))
        updated = 0
        with self.lock:
            rows = self.db.execute(
                "SELECT f.bill_id, f.status, f.last_called_at, f.created_at "
                "FROM bill_delivery_followups f WHERE f.status IN ('scheduled', 'rescheduled')"
            ).fetchall()
            for bill_id, status, last_called_at, created_at in rows:
                base_str = last_called_at if (status == "rescheduled" and last_called_at) else created_at
                try:
                    base_dt = datetime.fromisoformat(base_str) if base_str else self._now()
                except (TypeError, ValueError):
                    base_dt = self._now()
                if base_dt.tzinfo is None:
                    base_dt = base_dt.replace(tzinfo=IST)
                mins = self.followup_delay_min if status == "scheduled" else self.followup_retry_min
                new_due = (base_dt + timedelta(minutes=mins)).isoformat(timespec="seconds")
                now_iso = self._stamp()
                summary = f"Delivery & usage call rescheduled ({_fmt_delay(mins)}) for {new_due}"
                self.db.execute(
                    "UPDATE bill_delivery_followups SET due_at=?, last_summary=?, updated_at=? WHERE bill_id=?",
                    (new_due, summary, now_iso, bill_id),
                )
                updated += 1
            self.db.commit()
        return updated

    def _stamp(self, dt: datetime | None = None) -> str:
        return (dt or self._now()).isoformat(timespec="seconds")

    def _hydrate_bill(self, row: tuple) -> dict:
        cols = (
            "bill_id", "idempotency_key", "farmer_id", "farmer_name", "advisory_id", "advisory_version",
            "fpo_operator", "assigned_agronomist", "fulfilment_mode", "delivery_date", "bill_date",
            "image_mime", "image_data_url", "image_sha256", "raw_ocr_text", "ocr_available",
            "extracted_json", "approved_items_json", "total_cost", "status", "review_reasons",
            "version_changed", "approved_by", "approved_at", "approval_reason", "review_history",
            "created_at", "updated_at",
        )
        b = dict(zip(cols, row))
        b["ocr_available"] = bool(b["ocr_available"])
        b["version_changed"] = bool(b["version_changed"])
        for jcol, dest, default in (
            ("extracted_json", "extracted", "{}"),
            ("approved_items_json", "approved_items", "[]"),
            ("review_reasons", "review_reasons", "[]"),
            ("review_history", "review_history", "[]"),
        ):
            raw = b.pop(jcol) if jcol != dest else b[jcol]
            try:
                b[dest] = json.loads(raw or default)
            except (ValueError, TypeError):
                b[dest] = {} if default == "{}" else []
        b["photo_type"] = str((b.get("extracted") or {}).get("photo_type") or "bill").strip().lower()
        with self.lock:
            c_row = self.db.execute(
                "SELECT call_id, trigger_source, script, transcript, outcome, informed, acknowledged, ack_note, created_at "
                "FROM fpo_bill_calls WHERE bill_id=?",
                (b["bill_id"],),
            ).fetchone()
            r_row = self.db.execute(
                "SELECT reminder_id, recipient_agronomist, due_at, queued_at, status, status_note, updated_at "
                "FROM whatsapp_reminder_queue WHERE bill_id=?",
                (b["bill_id"],),
            ).fetchone()
            d_row = self.db.execute(
                "SELECT followup_id, attempt_count, status, due_at, last_called_at, last_call_id, "
                "delivery_confirmed, advisory_delivered, last_summary, history, updated_at "
                "FROM bill_delivery_followups WHERE bill_id=?",
                (b["bill_id"],),
            ).fetchone()
        if c_row:
            try:
                tr = json.loads(c_row[3] or "[]")
            except (ValueError, TypeError):
                tr = []
            b["simulated_call"] = {
                "call_id": c_row[0], "trigger_source": c_row[1], "script": c_row[2],
                "transcript": tr, "outcome": c_row[4],
                "informed": bool(c_row[5]), "acknowledged": bool(c_row[6]), "ack_note": c_row[7] or "",
                "created_at": c_row[8],
            }
        else:
            b["simulated_call"] = None
        if r_row:
            b["whatsapp_reminder"] = {
                "reminder_id": r_row[0], "recipient_agronomist": r_row[1], "due_at": r_row[2],
                "queued_at": r_row[3], "status": r_row[4], "status_note": r_row[5], "updated_at": r_row[6],
            }
        else:
            b["whatsapp_reminder"] = None
        if d_row:
            try:
                d_hist = json.loads(d_row[9] or "[]")
            except (ValueError, TypeError):
                d_hist = []
            b["delivery_followup"] = {
                "followup_id": d_row[0],
                "attempt_count": int(d_row[1] or 0),
                "status": d_row[2],
                "due_at": d_row[3],
                "last_called_at": d_row[4] or "",
                "last_call_id": d_row[5] or "",
                "delivery_confirmed": bool(d_row[6]),
                "advisory_delivered": bool(d_row[7]),
                "last_summary": d_row[8] or "",
                "history": d_hist,
                "updated_at": d_row[10],
            }
        else:
            b["delivery_followup"] = None
        return b

    def get_bill(self, bill_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM fpo_bills WHERE bill_id=?", (bill_id,)).fetchone()
        return self._hydrate_bill(row) if row else None

    def list_bills(self, *, farmer_id: str = "", agronomist: str = "", fpo_operator: str = "") -> list[dict]:
        clauses, params = [], []
        if farmer_id:
            clauses.append("farmer_id=?")
            params.append(farmer_id)
        if agronomist:
            clauses.append("assigned_agronomist=?")
            params.append(agronomist)
        if fpo_operator:
            clauses.append("fpo_operator=?")
            params.append(fpo_operator)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.lock:
            rows = self.db.execute(
                f"SELECT * FROM fpo_bills{where} ORDER BY created_at DESC, bill_id DESC",
                tuple(params),
            ).fetchall()
        return [self._hydrate_bill(r) for r in rows]

    def _trigger_simulated_call(self, bill: dict, *, trigger_source: str, cycle_id: str = "", call_scenario: str = "") -> dict:
        """Create at most one simulated farmer call per bill (UNIQUE bill_id) and alert agronomist if unacknowledged."""
        items = bill.get("approved_items") or (bill.get("extracted") or {}).get("items") or []
        total = float(bill.get("total_cost") or 0.0)
        script = build_bill_call_script(
            farmer_name=bill["farmer_name"],
            items=items,
            total_cost=total,
            fulfilment_mode=bill["fulfilment_mode"],
            delivery_date=bill.get("delivery_date") or "",
        )
        sc = str(call_scenario or "").strip().lower()
        if sc == "no_answer":
            outcome, informed, acknowledged, ack_note = "Unresolved", False, False, "Farmer did not answer the call."
        elif sc == "callback":
            outcome, informed, acknowledged, ack_note = "Follow-up Required", False, False, "Farmer requested a callback (not acknowledged)."
        elif sc == "farmer_issue":
            outcome, informed, acknowledged, ack_note = "Human Escalation", True, False, "Farmer reported an issue instead of acknowledging."
        else:
            outcome, informed, acknowledged, ack_note = "Completed", True, True, "Farmer acknowledged product details."

        transcript = build_bill_call_transcript(bill["farmer_name"], script, outcome=outcome, ack_note=ack_note)
        now_dt = self._now()
        now = self._stamp(now_dt)
        call_id = "BCALL-" + uuid.uuid4().hex[:10].upper()
        with self.lock:
            existing = self.db.execute(
                "SELECT call_id, trigger_source, script, transcript, outcome, informed, acknowledged, ack_note, created_at "
                "FROM fpo_bill_calls WHERE bill_id=?",
                (bill["bill_id"],),
            ).fetchone()
            if not existing:
                self.db.execute(
                    "INSERT OR IGNORE INTO fpo_bill_calls(call_id, bill_id, farmer_id, trigger_source, script, transcript, outcome, informed, acknowledged, ack_note, created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        call_id, bill["bill_id"], bill["farmer_id"], trigger_source, script,
                        json.dumps(transcript, ensure_ascii=False), outcome,
                        1 if informed else 0, 1 if acknowledged else 0, ack_note, now,
                    ),
                )
                if acknowledged:
                    f_min = getattr(self, "followup_delay_min", 720)
                    due_followup = (now_dt + timedelta(minutes=f_min)).isoformat(timespec="seconds")
                    init_hist = [{"at": now, "status": "scheduled", "due_at": due_followup, "note": f"{_fmt_delay(f_min)} post-bill delivery check scheduled"}]
                    self.db.execute(
                        "INSERT OR IGNORE INTO bill_delivery_followups("
                        "followup_id, bill_id, farmer_id, advisory_id, attempt_count, status, due_at, "
                        "last_called_at, last_call_id, delivery_confirmed, advisory_delivered, last_summary, history, created_at, updated_at"
                        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            f"DLV-{bill['bill_id']}", bill["bill_id"], bill["farmer_id"], str(bill.get("advisory_id") or ""),
                            0, "scheduled", due_followup, "", "", 0, 0,
                            f"Delivery & usage call scheduled for {due_followup}",
                            json.dumps(init_hist, ensure_ascii=False), now, now,
                        ),
                    )
                else:
                    agro = str(bill.get("assigned_agronomist") or "").strip()
                    self.db.execute(
                        "INSERT OR REPLACE INTO agronomist_notifications(notif_id, bill_id, farmer_id, assigned_agronomist, title, message, status, created_at, updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (
                            f"NTF-UNACK-{bill['bill_id']}",
                            bill["bill_id"],
                            bill["farmer_id"],
                            agro,
                            f"Farmer did not acknowledge · {bill['farmer_name']} ({bill['bill_id']})",
                            f"Call {call_id} ({outcome}): {ack_note}",
                            "unread",
                            now,
                            now,
                        ),
                    )
                self.db.commit()
                self._record_outcome({
                    "event_id": bill["bill_id"],
                    "cycle_id": cycle_id,
                    "farmer_id": bill["farmer_id"],
                    "call_type": "fpo_bill_ready",
                    "status": "completed" if informed else "unanswered",
                    "outcome": outcome,
                    "acknowledged": "yes" if acknowledged else "no",
                    "farmer_issue": ack_note if not acknowledged else "",
                    "summary": script[:400],
                    "next_action": "Follow up with farmer" if not acknowledged else (
                        "Pickup at FPO" if bill["fulfilment_mode"] == "pickup" else (f"Delivery by {bill['delivery_date']}" if bill.get("delivery_date") else "Delivery soon")
                    ),
                    "call_id": call_id,
                    "at": now,
                })
                existing = self.db.execute(
                    "SELECT call_id, trigger_source, script, transcript, outcome, informed, acknowledged, ack_note, created_at "
                    "FROM fpo_bill_calls WHERE bill_id=?",
                    (bill["bill_id"],),
                ).fetchone()
        return {
            "call_id": existing[0], "trigger_source": existing[1], "script": existing[2],
            "transcript": json.loads(existing[3] or "[]"), "outcome": existing[4], "created_at": existing[5],
        }

    def save_bill(
        self,
        *,
        farmer: dict,
        advisory: dict | None,
        fulfilment_mode: str,
        delivery_date: str = "",
        image_data: str = "",
        filename: str = "",
        content_type: str = "",
        idempotency_key: str = "",
        ocr_text_override: str = "",
        photo_type: str = "bill",
        total_cost: float | None = None,
    ) -> tuple[dict, bool]:
        """Store FPO bill or products photo idempotently, run OCR/vision matching, and trigger call or agronomist review."""
        ptype = _normalize_photo_type(photo_type)
        fid = str(farmer.get("farmer_id") or "").strip()
        if not fid:
            raise ValueError("farmer_id is required")
        fpo_op = str(((farmer.get("team") or {}).get("fpo_operator")) or "").strip()
        agro = str(((farmer.get("team") or {}).get("agronomist")) or "").strip()
        if not advisory or advisory.get("status") != "approved":
            raise ValueError("Farmer needs an approved advisory before saving an FPO bill")
        mode = str(fulfilment_mode or "").strip().lower()
        if mode not in ("pickup", "delivery"):
            raise ValueError("fulfilment_mode must be pickup or delivery")
        deliv = str(delivery_date or "").strip()
        if mode == "pickup":
            deliv = ""
        elif deliv:
            datetime.strptime(deliv, "%Y-%m-%d")

        mime, img_bytes, data_url = validate_and_decode_image(image_data, filename=filename, content_type=content_type)
        sha = hashlib.sha256(img_bytes).hexdigest()
        rx_id = str(advisory.get("prescription_id") or "")
        rx_ver = int(advisory.get("version") or 1)
        idem = str(idempotency_key or "").strip()[:120] or f"auto:{fid}:{rx_id}:{rx_ver}:{ptype}:{mode}:{deliv}:{sha[:16]}"

        with self.lock:
            dup = self.db.execute("SELECT bill_id FROM fpo_bills WHERE idempotency_key=?", (idem,)).fetchone()
        if dup:
            return self.get_bill(dup[0]), True

        # Run OCR / Vision (test override / configured ocr_fn / Gemini Vision API / Tesseract fallback)
        structured_override: dict | None = None
        provider = str(self.env.get("FPO_OCR_PROVIDER") or "").strip().lower()
        has_gemini = bool(str(self.env.get("GEMINI_API_KEY") or self.env.get("GOOGLE_API_KEY") or "").strip())
        if ocr_text_override:
            ocr_ok, raw_text, ocr_err = True, str(ocr_text_override), ""
        elif callable(self.ocr_fn):
            ocr_ok, raw_text, ocr_err = self.ocr_fn(img_bytes, mime)
        elif provider != "tesseract" and has_gemini:
            ocr_ok, raw_text, structured_override, ocr_err = run_gemini_ocr(
                img_bytes, mime, self.env, opener=self._open, photo_type=ptype,
            )
            if not ocr_ok and find_tesseract_cmd(self.env):
                ocr_ok, raw_text, ocr_err = run_tesseract_ocr(img_bytes, mime, self.env)
                structured_override = None
        else:
            ocr_ok, raw_text, ocr_err = run_tesseract_ocr(img_bytes, mime, self.env)

        if not ocr_ok:
            extracted = {
                "farmer_ref": "", "farmer_id": "", "bill_date": "", "items": [], "total_cost": None, "handwritten_or_unclear": False,
            }
        elif structured_override is not None:
            extracted = structured_override
        else:
            extracted = parse_printed_bill_text(raw_text)
        if total_cost not in (None, ""):
            try:
                man_tot = float(total_cost)
                if man_tot > 0:
                    extracted["total_cost"] = man_tot
            except (TypeError, ValueError):
                pass
        extracted["photo_type"] = ptype
        verified, reasons, approved_items = verify_bill_against_advisory(
            farmer=farmer, advisory=advisory, ocr_available=ocr_ok, ocr_error=ocr_err, extracted=extracted, photo_type=ptype,
        )

        now_dt = self._now()
        now = self._stamp(now_dt)
        bill_id = "BILL-" + uuid.uuid4().hex[:10].upper()
        status = "Products Ready" if verified else "Needs Agronomist Review"
        history = [{"at": now, "actor": fpo_op or "FPO", "action": "submitted", "photo_type": ptype, "status": status, "reasons": reasons}]

        with self.lock:
            self.db.execute(
                "INSERT INTO fpo_bills("
                "bill_id, idempotency_key, farmer_id, farmer_name, advisory_id, advisory_version, "
                "fpo_operator, assigned_agronomist, fulfilment_mode, delivery_date, bill_date, "
                "image_mime, image_data_url, image_sha256, raw_ocr_text, ocr_available, "
                "extracted_json, approved_items_json, total_cost, status, review_reasons, "
                "version_changed, approved_by, approved_at, approval_reason, review_history, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    bill_id, idem, fid, farmer["name"], rx_id, rx_ver,
                    fpo_op, agro, mode, deliv, str(extracted.get("bill_date") or ""),
                    mime, data_url, sha, raw_text[:4000], 1 if ocr_ok else 0,
                    json.dumps(extracted, ensure_ascii=False),
                    json.dumps(approved_items, ensure_ascii=False),
                    extracted.get("total_cost"),
                    status,
                    json.dumps(reasons, ensure_ascii=False),
                    0, "", "", "",
                    json.dumps(history, ensure_ascii=False),
                    now, now,
                ),
            )
            if rx_id:
                self.db.execute(
                    "UPDATE fpo_notifications SET status='resolved', updated_at=? WHERE farmer_id=? AND advisory_id=? AND advisory_version<=? AND status!='resolved'",
                    (now, fid, rx_id, rx_ver),
                )
            if not verified:
                notif_id = f"NTF-{bill_id}"
                self.db.execute(
                    "INSERT OR REPLACE INTO agronomist_notifications(notif_id, bill_id, farmer_id, assigned_agronomist, title, message, status, created_at, updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        notif_id, bill_id, fid, agro,
                        f"Bill needs review · {farmer['name']}",
                        "; ".join(reasons[:3]) or "Manual agronomist verification required",
                        "unread", now, now,
                    ),
                )
            self.db.commit()

        bill = self.get_bill(bill_id)
        if verified:
            self._trigger_simulated_call(
                bill,
                trigger_source="auto_verified",
                cycle_id=str((farmer.get("crop_cycle") or {}).get("cycle_id") or ""),
                call_scenario=str(farmer.get("call_scenario") or ""),
            )
            bill = self.get_bill(bill_id)
            call_info = bill.get("simulated_call") or {}
            if call_info.get("acknowledged", True):
                notif_id = f"NTF-{bill_id}"
                msg_now = self._stamp()
                tot_note = f" (Rs {bill['total_cost']:g})" if bill.get("total_cost") not in (None, "", 0, 0.0) else ""
                with self.lock:
                    self.db.execute(
                        "INSERT OR REPLACE INTO agronomist_notifications(notif_id, bill_id, farmer_id, assigned_agronomist, title, message, status, created_at, updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (
                            notif_id, bill_id, fid, agro,
                            f"Call placed & acknowledged · {farmer['name']} ({bill_id})",
                            f"Product details informed via {call_info.get('call_id', '')} · Farmer acknowledged{tot_note}",
                            "unread", msg_now, msg_now,
                        ),
                    )
                    self.db.commit()
        return bill, False

    def approve_bill(
        self,
        bill_id: str,
        *,
        actor: str,
        role: str,
        farmer: dict,
        advisory: dict | None,
        items: list[dict] | None = None,
        total_cost: float | None = None,
        fulfilment_mode: str = "",
        delivery_date: str | None = None,
        reason: str = "",
        acknowledge_version_change: bool = False,
    ) -> dict:
        """Assigned agronomist approves a pending bill, optionally correcting details and recording mandatory mismatch reason."""
        bill = self.get_bill(bill_id)
        if not bill:
            raise KeyError(bill_id)
        if str(role or "").strip().lower() != "agronomist":
            raise PermissionError("Only the assigned agronomist can approve FPO bills")
        assigned = str(((farmer.get("team") or {}).get("agronomist")) or bill.get("assigned_agronomist") or "").strip()
        if not assigned or str(actor or "").strip() != assigned:
            raise PermissionError(f"Only the assigned agronomist ({assigned}) can approve this bill")

        if bill["status"] == "Products Ready":
            # Repeated approval must never create duplicate simulated calls
            return bill
        if bill["status"] == "Rejected":
            raise RuntimeError("This bill was rejected; wait for FPO to upload a corrected bill")

        # Version drift check against farmer's current advisory
        cur_ver = int((advisory or {}).get("version") or 0)
        cur_status = str((advisory or {}).get("status") or "")
        version_drifted = (not advisory) or (cur_status != "approved") or (cur_ver != int(bill["advisory_version"]))
        if version_drifted and not acknowledge_version_change:
            with self.lock:
                self.db.execute("UPDATE fpo_bills SET version_changed=1, updated_at=? WHERE bill_id=?", (self._stamp(), bill_id))
                self.db.commit()
            raise RuntimeError(
                f"Advisory changed while bill was pending (bill v{bill['advisory_version']}, current v{cur_ver or '?'} {cur_status or 'missing'}). "
                "Confirm and provide a review reason before approving."
            )

        clean_items: list[dict] = []
        raw_items = items if items is not None else (bill["approved_items"] or (bill.get("extracted") or {}).get("items") or [])
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            prod = str(it.get("product") or "").strip()
            try:
                qty = float(it.get("quantity"))
            except (TypeError, ValueError):
                qty = 0.0
            unit = normalize_unit(str(it.get("unit") or ""))
            if prod and qty > 0 and unit:
                clean_items.append({"product": prod, "quantity": qty, "unit": unit})
        if not clean_items:
            raise ValueError("Enter at least one valid product with quantity and unit before approving")

        raw_tot = total_cost if total_cost not in (None, "") else bill.get("total_cost")
        try:
            final_total: float | None = float(raw_tot) if raw_tot not in (None, "") else None
        except (TypeError, ValueError):
            final_total = None
        if final_total is not None and final_total <= 0:
            final_total = None
        if (bill.get("photo_type") or "bill") != "products" and final_total is None:
            raise ValueError("Enter a valid payable total cost before approving")

        mode = str(fulfilment_mode or bill["fulfilment_mode"] or "pickup").strip().lower()
        if mode not in ("pickup", "delivery"):
            raise ValueError("fulfilment_mode must be pickup or delivery")
        deliv = bill.get("delivery_date") or "" if delivery_date is None else str(delivery_date).strip()
        if mode == "pickup":
            deliv = ""
        elif deliv:
            datetime.strptime(deliv, "%Y-%m-%d")

        # Require reason whenever bill differs from approved advisory (or advisory version drifted)
        diffs = check_manual_items_match_advisory(clean_items, advisory)
        reason_clean = str(reason or "").strip()
        if (diffs or version_drifted or not bill["ocr_available"]) and (diffs or version_drifted) and not reason_clean:
            raise ValueError("Approval reason is required when approving a bill that differs from the approved advisory")
        final_reason = reason_clean or "Verified matching approved advisory"

        now = self._stamp()
        history = list(bill.get("review_history") or [])
        history.append({
            "at": now,
            "actor": assigned,
            "action": "approved",
            "status": "Products Ready",
            "reason": final_reason,
            "differences": diffs,
            "version_changed": version_drifted,
        })

        with self.lock:
            self.db.execute(
                "UPDATE fpo_bills SET approved_items_json=?, total_cost=?, fulfilment_mode=?, delivery_date=?, "
                "status='Products Ready', version_changed=?, approved_by=?, approved_at=?, approval_reason=?, "
                "review_history=?, updated_at=? WHERE bill_id=?",
                (
                    json.dumps(clean_items, ensure_ascii=False),
                    final_total,
                    mode,
                    deliv,
                    1 if version_drifted else bill["version_changed"],
                    assigned,
                    now,
                    final_reason,
                    json.dumps(history, ensure_ascii=False),
                    now,
                    bill_id,
                ),
            )
            self.db.execute(
                "UPDATE agronomist_notifications SET status='resolved', updated_at=? WHERE bill_id=?",
                (now, bill_id),
            )
            self._cancel_or_skip_whatsapp_reminder(bill_id, bill["farmer_id"], assigned, now, "bill approved")
            self.db.commit()

        updated = self.get_bill(bill_id)
        self._trigger_simulated_call(
            updated,
            trigger_source="agronomist_approved",
            cycle_id=str((farmer.get("crop_cycle") or {}).get("cycle_id") or ""),
            call_scenario=str(farmer.get("call_scenario") or ""),
        )
        return self.get_bill(bill_id)

    def _cancel_or_skip_whatsapp_reminder(self, bill_id: str, farmer_id: str, actor: str, now: str, event_label: str) -> None:
        rem = self.db.execute("SELECT reminder_id, status FROM whatsapp_reminder_queue WHERE bill_id=?", (bill_id,)).fetchone()
        if rem:
            if rem[1] == "queued":
                self.db.execute(
                    "UPDATE whatsapp_reminder_queue SET status='cancelled', status_note=?, updated_at=? WHERE bill_id=?",
                    (f"Cancelled · {event_label}", now, bill_id),
                )
        else:
            self.db.execute(
                "INSERT OR IGNORE INTO whatsapp_reminder_queue(reminder_id, bill_id, farmer_id, recipient_agronomist, recipient_role, due_at, queued_at, status, status_note, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (f"WA-REM-{bill_id}", bill_id, farmer_id, actor, "agronomist", now, now, "skipped", f"Skipped · {event_label} before 6-hour reminder", now),
            )

    def reject_bill(
        self,
        bill_id: str,
        *,
        actor: str,
        role: str,
        farmer: dict,
        reason: str = "",
    ) -> dict:
        """Assigned agronomist rejects a pending bill when products/quantities do not match; notifies FPO without calling farmer."""
        bill = self.get_bill(bill_id)
        if not bill:
            raise KeyError(bill_id)
        if str(role or "").strip().lower() != "agronomist":
            raise PermissionError("Only the assigned agronomist can reject FPO bills")
        assigned = str(((farmer.get("team") or {}).get("agronomist")) or bill.get("assigned_agronomist") or "").strip()
        if not assigned or str(actor or "").strip() != assigned:
            raise PermissionError(f"Only the assigned agronomist ({assigned}) can reject this bill")
        if bill["status"] == "Products Ready":
            raise RuntimeError("Cannot reject a bill after farmer call has been triggered (Products Ready)")
        if bill["status"] == "Rejected":
            return bill

        reason_clean = str(reason or "").strip()
        if not reason_clean:
            raise ValueError("Rejection reason is required when rejecting an FPO bill")

        now = self._stamp()
        history = list(bill.get("review_history") or [])
        history.append({
            "at": now,
            "actor": assigned,
            "action": "rejected",
            "status": "Rejected",
            "reason": reason_clean,
        })
        fpo_op = str(((farmer.get("team") or {}).get("fpo_operator")) or bill.get("fpo_operator") or "").strip()

        with self.lock:
            self.db.execute(
                "UPDATE fpo_bills SET status='Rejected', approved_by=?, approved_at=?, approval_reason=?, "
                "approved_items_json='[]', review_history=?, updated_at=? WHERE bill_id=?",
                (assigned, now, reason_clean, json.dumps(history, ensure_ascii=False), now, bill_id),
            )
            self.db.execute(
                "UPDATE agronomist_notifications SET status='resolved', updated_at=? WHERE bill_id=?",
                (now, bill_id),
            )
            self._cancel_or_skip_whatsapp_reminder(bill_id, bill["farmer_id"], assigned, now, "bill rejected")
            if fpo_op:
                self.db.execute(
                    "INSERT OR REPLACE INTO fpo_notifications("
                    "notif_id, farmer_id, fpo_operator, advisory_id, advisory_version, title, message, status, created_at, updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        f"FPO-REJ-{bill_id}",
                        bill["farmer_id"],
                        fpo_op,
                        bill["advisory_id"],
                        int(bill["advisory_version"] or 1),
                        f"Bill rejected · {bill['farmer_name']} ({bill_id})",
                        f"Reason: {reason_clean} — Upload a corrected bill",
                        "unread",
                        now,
                        now,
                    ),
                )
            self.db.commit()
        return self.get_bill(bill_id)

    def reassign_farmer(self, fid: str, new_agronomist: str) -> None:
        """Route pending bill reviews, unread notifications, and unsent WhatsApp reminders to the new agronomist."""
        agro = str(new_agronomist or "").strip()
        if not agro:
            return
        now = self._stamp()
        with self.lock:
            self.db.execute(
                "UPDATE fpo_bills SET assigned_agronomist=?, updated_at=? WHERE farmer_id=? AND status='Needs Agronomist Review'",
                (agro, now, fid),
            )
            self.db.execute(
                "UPDATE agronomist_notifications SET assigned_agronomist=?, updated_at=? WHERE farmer_id=? AND status!='resolved'",
                (agro, now, fid),
            )
            self.db.execute(
                "UPDATE whatsapp_reminder_queue SET recipient_agronomist=?, updated_at=? WHERE farmer_id=? AND status='queued'",
                (agro, now, fid),
            )
            self.db.commit()

    def mark_advisory_version_changed(self, fid: str, advisory_id: str, new_version: int) -> None:
        now = self._stamp()
        with self.lock:
            self.db.execute(
                "UPDATE fpo_bills SET version_changed=1, updated_at=? WHERE farmer_id=? AND advisory_id=? AND advisory_version!=? AND status='Needs Agronomist Review'",
                (now, fid, advisory_id, int(new_version)),
            )
            self.db.commit()

    def list_notifications(self, *, agronomist: str = "", include_resolved: bool = False) -> list[dict]:
        clauses, params = [], []
        if agronomist:
            clauses.append("assigned_agronomist=?")
            params.append(agronomist)
        if not include_resolved:
            clauses.append("status!='resolved'")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.lock:
            rows = self.db.execute(
                f"SELECT notif_id, bill_id, farmer_id, assigned_agronomist, title, message, status, created_at, updated_at "
                f"FROM agronomist_notifications{where} ORDER BY created_at DESC",
                tuple(params),
            ).fetchall()
        cols = ("notif_id", "bill_id", "farmer_id", "assigned_agronomist", "title", "message", "status", "created_at", "updated_at")
        return [dict(zip(cols, r)) for r in rows]

    def acknowledge_notification(self, notif_id: str, *, agronomist: str = "") -> dict:
        """Resolve an informational (already Products Ready) agronomist notification after viewing."""
        nid = str(notif_id or "").strip()
        with self.lock:
            row = self.db.execute(
                "SELECT n.notif_id, n.bill_id, n.assigned_agronomist, b.status "
                "FROM agronomist_notifications n JOIN fpo_bills b ON b.bill_id=n.bill_id WHERE n.notif_id=?",
                (nid,),
            ).fetchone()
            if not row:
                raise KeyError(nid)
            _, _, owner, b_status = row
            if agronomist and owner and agronomist != owner:
                raise PermissionError(f"Notification belongs to {owner}, not {agronomist}")
            if b_status != "Products Ready":
                return {"notif_id": nid, "resolved": False, "reason": "Pending bill review stays active until approved"}
            now = self._stamp()
            self.db.execute("UPDATE agronomist_notifications SET status='resolved', updated_at=? WHERE notif_id=?", (now, nid))
            self.db.commit()
        return {"notif_id": nid, "resolved": True}

    def notify_fpo_advisory_approved(self, *, farmer: dict, advisory: dict | None) -> dict | None:
        """Create an FPO notification when an advisory is approved for a farmer who has an FPO assigned."""
        fpo_op = str(((farmer.get("team") or {}).get("fpo_operator")) or "").strip()
        if not fpo_op or not advisory or str(advisory.get("status") or "") != "approved":
            return None
        fid = str(farmer.get("farmer_id") or "").strip()
        rx_id = str(advisory.get("prescription_id") or "").strip()
        rx_ver = int(advisory.get("version") or 1)
        if not fid or not rx_id:
            return None

        # Check if a bill for this advisory version is already uploaded
        with self.lock:
            existing_bill = self.db.execute(
                "SELECT bill_id FROM fpo_bills WHERE farmer_id=? AND advisory_id=? AND advisory_version=?",
                (fid, rx_id, rx_ver),
            ).fetchone()
        if existing_bill:
            return None

        parts = []
        for it in (advisory.get("items") or []):
            prod = str(it.get("product") or "").strip()
            if not prod:
                continue
            pq = it.get("purchase_quantity")
            pu = str(it.get("purchase_unit") or "").strip()
            if pq not in (None, "") and pu:
                parts.append(f"{prod} ({pq} {pu})")
            else:
                parts.append(prod)
        summary = ", ".join(parts) if parts else "Advisory approved"
        title = f"Advisory approved · {farmer.get('name') or fid} ({rx_id} v{rx_ver})"
        message = f"Upload FPO bill · Items: {summary}"
        now = self._stamp()
        notif_id = f"FPO-NTF-{fid}-{rx_id}-V{rx_ver}"
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO fpo_notifications("
                "notif_id, farmer_id, fpo_operator, advisory_id, advisory_version, title, message, status, created_at, updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                (notif_id, fid, fpo_op, rx_id, rx_ver, title, message, "unread", now, now),
            )
            self.db.commit()
        return {
            "notif_id": notif_id,
            "farmer_id": fid,
            "fpo_operator": fpo_op,
            "advisory_id": rx_id,
            "advisory_version": rx_ver,
            "title": title,
            "message": message,
            "status": "unread",
            "created_at": now,
        }

    def clear_fpo_notifications(self, farmer_id: str) -> None:
        now = self._stamp()
        with self.lock:
            self.db.execute(
                "UPDATE fpo_notifications SET status='resolved', updated_at=? WHERE farmer_id=? AND status!='resolved'",
                (now, farmer_id),
            )
            self.db.commit()

    def list_fpo_notifications(self, *, fpo_operator: str = "", include_resolved: bool = False) -> list[dict]:
        clauses, params = [], []
        if fpo_operator:
            clauses.append("fpo_operator=?")
            params.append(fpo_operator)
        if not include_resolved:
            clauses.append("status!='resolved'")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.lock:
            rows = self.db.execute(
                f"SELECT notif_id, farmer_id, fpo_operator, advisory_id, advisory_version, title, message, status, created_at, updated_at "
                f"FROM fpo_notifications{where} ORDER BY created_at DESC",
                tuple(params),
            ).fetchall()
        cols = ("notif_id", "farmer_id", "fpo_operator", "advisory_id", "advisory_version", "title", "message", "status", "created_at", "updated_at")
        return [dict(zip(cols, r)) for r in rows]

    def check_six_hour_reminders(self) -> list[dict]:
        """Queue at most one 6-hour reminder per pending bill once 6 hours elapse, using current assigned agronomist."""
        now_dt = self._now()
        now_iso = self._stamp(now_dt)
        queued_now: list[dict] = []
        with self.lock:
            pending = self.db.execute(
                "SELECT b.bill_id, b.farmer_id, b.assigned_agronomist, b.created_at, f.agronomist "
                "FROM fpo_bills b LEFT JOIN farmers f ON f.farmer_id=b.farmer_id "
                "WHERE b.status='Needs Agronomist Review'"
            ).fetchall()
            for bill_id, fid, bill_agro, created_at, live_agro in pending:
                try:
                    created_dt = datetime.fromisoformat(created_at)
                except ValueError:
                    continue
                if created_dt.tzinfo is None:
                    created_dt = created_dt.replace(tzinfo=IST)
                due_dt = created_dt + SIX_HOURS
                if now_dt < due_dt:
                    continue
                recipient = str(live_agro or bill_agro or "").strip()
                reminder_id = f"WA-REM-{bill_id}"
                cur = self.db.execute(
                    "INSERT OR IGNORE INTO whatsapp_reminder_queue("
                    "reminder_id, bill_id, farmer_id, recipient_agronomist, recipient_role, due_at, queued_at, status, status_note, updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        reminder_id, bill_id, fid, recipient, "agronomist",
                        due_dt.isoformat(timespec="seconds"), now_iso,
                        "queued", "WhatsApp reminder queued · awaiting sender setup", now_iso,
                    ),
                )
                if cur.rowcount == 1:
                    queued_now.append({
                        "reminder_id": reminder_id,
                        "bill_id": bill_id,
                        "farmer_id": fid,
                        "recipient_agronomist": recipient,
                        "status": "queued",
                        "status_note": "WhatsApp reminder queued · awaiting sender setup",
                    })
            self.db.commit()
        return queued_now

    def prepare_whatsapp_dispatch(self, bill_id: str) -> dict | None:
        """Integration seam for future live WhatsApp sender: re-resolves recipient and rechecks bill status before sending."""
        with self.lock:
            row = self.db.execute(
                "SELECT q.reminder_id, q.bill_id, q.farmer_id, q.status, b.status, f.agronomist "
                "FROM whatsapp_reminder_queue q JOIN fpo_bills b ON b.bill_id=q.bill_id LEFT JOIN farmers f ON f.farmer_id=q.farmer_id "
                "WHERE q.bill_id=?",
                (bill_id,),
            ).fetchone()
        if not row:
            return None
        reminder_id, _, fid, rem_status, bill_status, live_agro = row
        if rem_status != "queued" or bill_status != "Needs Agronomist Review":
            return {"send": False, "reminder_id": reminder_id, "reason": f"status={rem_status}, bill={bill_status}"}
        recipient = str(live_agro or "").strip()
        if not recipient:
            return {"send": False, "reminder_id": reminder_id, "reason": "no assigned agronomist"}
        return {"send": True, "reminder_id": reminder_id, "bill_id": bill_id, "farmer_id": fid, "recipient_agronomist": recipient}

    def run_delivery_followup(
        self,
        bill_id: str,
        *,
        farmer: dict,
        advisory: dict | None,
        delivered: bool | None = None,
        force: bool = False,
    ) -> dict | None:
        """Run a scheduled 12h delivery check (or 6h retry): explain advisory if delivered, else reschedule +6h."""
        now_dt = self._now()
        now_iso = self._stamp(now_dt)
        with self.lock:
            row = self.db.execute(
                "SELECT followup_id, attempt_count, status, due_at, history FROM bill_delivery_followups WHERE bill_id=?",
                (bill_id,),
            ).fetchone()
            if not row:
                return None
            fup_id, attempts, status, due_at, hist_raw = row
            if status == "completed":
                return None
            try:
                due_dt = datetime.fromisoformat(due_at)
            except ValueError:
                due_dt = now_dt
            if due_dt.tzinfo is None:
                due_dt = due_dt.replace(tzinfo=IST)
            if not force and now_dt < due_dt:
                return None

            if delivered is None:
                dsc = str(farmer.get("delivery_scenario") or "").strip().lower()
                if dsc == "not_delivered":
                    is_deliv = False
                elif dsc == "delayed_once":
                    is_deliv = int(attempts or 0) >= 1
                else:
                    is_deliv = True
            else:
                is_deliv = bool(delivered)

            new_attempts = int(attempts or 0) + 1
            call_id = "DCALL-" + uuid.uuid4().hex[:10].upper()
            bill = self.get_bill(bill_id) or {"approved_items": []}
            r_min = getattr(self, "followup_retry_min", 360)
            script = build_delivery_advisory_script(
                farmer_name=str(farmer.get("name") or bill_id),
                advisory=advisory,
                items=bill.get("approved_items") or [],
                delivered=is_deliv,
                retry_minutes=r_min,
            )
            try:
                hist = json.loads(hist_raw or "[]")
            except (ValueError, TypeError):
                hist = []

            if is_deliv:
                new_status = "completed"
                new_due = now_iso
                outcome = "Completed"
                summary = f"Delivery confirmed · Advisory instructions delivered ({call_id})"
                next_action = "Delivery confirmed and advisory usage explained"
            else:
                new_status = "rescheduled"
                new_due = (now_dt + timedelta(minutes=r_min)).isoformat(timespec="seconds")
                outcome = "Follow-up Required"
                summary = f"Products not delivered yet · Retry #{new_attempts + 1} scheduled in {_fmt_delay(r_min)} ({new_due})"
                next_action = f"Retry delivery check in {_fmt_delay(r_min)} ({new_due})"

            hist.append({
                "attempt": new_attempts,
                "at": now_iso,
                "call_id": call_id,
                "delivered": is_deliv,
                "advisory_delivered": is_deliv,
                "status": new_status,
                "next_due_at": new_due if not is_deliv else "",
                "summary": summary,
            })
            self.db.execute(
                "UPDATE bill_delivery_followups SET attempt_count=?, status=?, due_at=?, last_called_at=?, last_call_id=?, "
                "delivery_confirmed=?, advisory_delivered=?, last_summary=?, history=?, updated_at=? WHERE bill_id=?",
                (
                    new_attempts, new_status, new_due, now_iso, call_id,
                    1 if is_deliv else 0, 1 if is_deliv else 0, summary,
                    json.dumps(hist, ensure_ascii=False), now_iso, bill_id,
                ),
            )
            self.db.commit()

        cycle_id = str(((farmer.get("crop_cycle") or {}).get("cycle_id")) or "")
        self._record_outcome({
            "event_id": f"{bill_id}-DLV-{new_attempts}",
            "cycle_id": cycle_id,
            "farmer_id": str(farmer.get("farmer_id") or ""),
            "call_type": "fpo_delivery_advisory",
            "status": "completed",
            "outcome": outcome,
            "acknowledged": "yes" if is_deliv else "no",
            "farmer_issue": "" if is_deliv else "Products not delivered yet at follow-up check",
            "summary": script[:400],
            "next_action": next_action,
            "call_id": call_id,
            "at": now_iso,
        })
        return {
            "followup_id": fup_id,
            "bill_id": bill_id,
            "farmer_id": str(farmer.get("farmer_id") or ""),
            "attempt": new_attempts,
            "call_id": call_id,
            "delivered": is_deliv,
            "advisory_delivered": is_deliv,
            "status": new_status,
            "due_at": new_due,
            "script": script,
        }

    def check_delivery_followups(self, get_farmer_fn=None, delivery_resolver=None) -> list[dict]:
        """Run all due 12h / +6h delivery & advisory follow-up calls using controllable clock."""
        now_dt = self._now()
        with self.lock:
            rows = self.db.execute(
                "SELECT bill_id, farmer_id, due_at FROM bill_delivery_followups WHERE status IN ('scheduled', 'rescheduled')"
            ).fetchall()
        due_items: list[tuple[str, str]] = []
        for bill_id, fid, due_at in rows:
            try:
                due_dt = datetime.fromisoformat(due_at)
            except ValueError:
                continue
            if due_dt.tzinfo is None:
                due_dt = due_dt.replace(tzinfo=IST)
            if now_dt >= due_dt:
                due_items.append((bill_id, fid))

        ran: list[dict] = []
        for bill_id, fid in due_items:
            farmer = get_farmer_fn(fid) if callable(get_farmer_fn) else None
            if not farmer:
                bill = self.get_bill(bill_id) or {}
                farmer = {"farmer_id": fid, "name": bill.get("farmer_name") or fid, "crop_cycle": {}}
            advisory = farmer.get("prescription")
            deliv = delivery_resolver(bill_id, farmer) if callable(delivery_resolver) else None
            res = self.run_delivery_followup(bill_id, farmer=farmer, advisory=advisory, delivered=deliv, force=False)
            if res:
                ran.append(res)
        return ran
