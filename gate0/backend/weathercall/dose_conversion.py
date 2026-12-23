"""Deterministic unit and proportional dose calculations for approved structured advisories.

Never infer a rate from a free-text advisory, product label, or farmer's suggested dose.
The caller supplies only the intended water/area quantity and the approved product name.
"""
from __future__ import annotations

from fractions import Fraction
import hashlib
import hmac
import json
import re

_NUM = r"[0-9]{1,9}(?:\.[0-9]{1,6})?"
_VOLUME = r"(?:millilit(?:re|er)s?|ml|lit(?:re|er)s?|l)"
_MASS = r"(?:kilograms?|kg|grams?|gm|g)"
_AREA = r"(?:acres?|ac)"
_RATE = re.compile(
    rf"(?P<amount>{_NUM})\s*(?P<unit>{_VOLUME}|{_MASS})\s*(?:/|per\s+)"
    rf"\s*(?:(?P<base>{_NUM})\s*)?(?P<basis>{_VOLUME}|{_AREA})(?:\s+of\s+water)?",
    re.I,
)

_UNITS = {}
for dimension, factor, names in (
    ("volume", 1, ("ml", "millilitre", "millilitres", "milliliter", "milliliters")),
    ("volume", 1000, ("l", "litre", "litres", "liter", "liters")),
    ("mass", 1, ("g", "gm", "gram", "grams")),
    ("mass", 1000, ("kg", "kilogram", "kilograms")),
    ("area", 1, ("acre", "acres", "ac")),
):
    for name in names:
        _UNITS[name] = (dimension, factor)


class ConversionHold(ValueError):
    """A conversion cannot be given safely on the available information."""


def _norm(value):
    return " ".join(str(value or "").casefold().split())


def _quantity(value):
    if isinstance(value, bool) or not re.fullmatch(_NUM, str(value)):
        raise ConversionHold("Please confirm one positive, exact quantity.")
    result = Fraction(str(value))
    if result <= 0:
        raise ConversionHold("Please confirm one positive, exact quantity.")
    return result


def _unit(value):
    try:
        return _UNITS[_norm(value)]
    except KeyError:
        raise ConversionHold("Please confirm the unit in litres, millilitres, grams, kilograms or acres.") from None


def _decimal(value):
    """No approximate doses. Hold when an exact decimal cannot be spoken practically."""
    for places in range(7):
        scaled = value * 10 ** places
        if scaled.denominator == 1:
            n = scaled.numerator
            if places == 0:
                return str(n)
            digits = str(n).zfill(places + 1)
            return digits[:-places] + "." + digits[-places:]
    raise ConversionHold("The exact quantity needs an agronomist to confirm a measurable amount.")


def _display(value, dimension):
    if dimension == "area":
        return _decimal(value), "acre"
    big, small = ("L", "mL") if dimension == "volume" else ("kg", "g")
    # Prefer whole litres/kilograms; otherwise provide an exact smaller-unit quantity.
    if value >= 1000:
        try:
            return _decimal(value / 1000), big
        except ConversionHold:
            pass
    return _decimal(value), small


def _rate(item):
    text = " ".join(str(item.get(k) or "").strip() for k in ("dose", "units")).strip()
    if not item.get("units") and item.get("unit"):
        text += " " + str(item["unit"]).strip()
    text = " ".join(text.split())
    match = _RATE.fullmatch(text)
    if not match:
        raise ConversionHold("The approved advice does not contain a single explicit rate per litre or acre.")
    d = match.groupdict()
    dimension, factor = _unit(d["unit"])
    basis, basis_factor = _unit(d["basis"])
    # "of water" is only meaningful for a carrier-volume denominator.
    if text.lower().endswith("of water") and basis != "volume":
        raise ConversionHold("The approved rate has an ambiguous basis.")
    return (_quantity(d["amount"]) * factor, dimension,
            _quantity(d["base"] or "1") * basis_factor, basis)


def calculate(rx, *, product, quantity, unit, confirmed=False, output_unit=None, plot_area_acres=None):
    """Calculate for one exact product within a trusted, approved prescription.

    rx and plot_area_acres must come from the server's verified source, never
    from the voice agent request. A bare dose (e.g. 2 L) is not a concentration.
    This function changes neither application method, frequency nor mix permission.
    """
    if (not isinstance(rx, dict) or rx.get("status") != "approved"
            or not all(_norm(rx.get(k)) for k in ("prescription_id", "farmer_id", "field_id", "approved_by"))):
        raise ConversionHold("The current plot's approved prescription is not available.")
    if confirmed is not True:
        raise ConversionHold("Please confirm the farmer, plot and the actual water or area quantity first.")
    if not _norm(product):
        raise ConversionHold("Please confirm which approved product the farmer means.")
    matches = [it for it in (rx.get("items") or []) if isinstance(it, dict)
               and _norm(it.get("product")) and _norm(product) == _norm(it["product"])]
    if len(matches) != 1:
        raise ConversionHold("The product is not uniquely identified in this approved prescription.")
    item = matches[0]
    item_field = _norm(item.get("field_id") or item.get("plot_id"))
    if item_field and item_field != _norm(rx.get("field_id")):
        raise ConversionHold("This product rate belongs to a different plot.")
    amount, dimension, denominator, basis = _rate(item)
    method = _norm(item.get("method") or item.get("application_method"))
    if basis == "volume" and not re.search(r"\b(?:foliar|spray|drench|water)\b", method):
        raise ConversionHold("The approved application method must confirm a water-based rate.")
    requested_dimension, requested_factor = _unit(unit)
    if requested_dimension != basis:
        raise ConversionHold("That quantity uses a different basis from the approved rate. Please ask the agronomist.")
    requested = _quantity(quantity) * requested_factor
    if basis == "area":
        if plot_area_acres is None or requested > _quantity(plot_area_acres):
            raise ConversionHold("The requested area must be within the verified plot area.")
    answer = amount * requested / denominator
    if output_unit is not None:
        out_dimension, out_factor = _unit(output_unit)
        if out_dimension != dimension:
            raise ConversionHold("Product mass and liquid volume cannot be converted without approved formulation data.")
        amount_text = _decimal(answer / out_factor)
        result_unit = {("volume", 1): "mL", ("volume", 1000): "L",
                       ("mass", 1): "g", ("mass", 1000): "kg"}[(out_dimension, out_factor)]
    else:
        amount_text, result_unit = _display(answer, dimension)
    base_text, base_unit = _display(requested, basis)
    product_name = str(item["product"]).strip()
    context = "of water" if basis == "volume" else "of the verified plot"
    return {"decision": "Approved", "product": product_name,
            "amount": amount_text, "unit": result_unit,
            "basis_quantity": base_text, "basis_unit": base_unit,
            "basis": "water" if basis == "volume" else "area",
            "method": str(item.get("method") or item.get("application_method") or ""),
            "say": f"For {base_text} {base_unit} {context}, the approved rate for {product_name} works out to {amount_text} {result_unit}.",
            "instruction": "Read the calculated product, amount and basis exactly. Do not change timing, application method or mixing instructions."}


def calculate_for_call(visits, body, token):
    """Agent tool using the weather-tool secret and an active advisory call reference.

    No provider call, write-back, or external advice. Disabled until explicitly
    enabled in the deployment; the server alone obtains the structured prescription.
    """
    if not getattr(visits, "dose_tool_enabled", False) or not getattr(visits, "tool_token", ""):
        return 503, {"error": "the dose calculator is not enabled"}
    if not isinstance(token, str) or not hmac.compare_digest(token.strip().encode(), visits.tool_token.encode()):
        return 401, {"error": "unauthorized"}
    if not isinstance(body, dict):
        return 400, {"error": "expected a JSON object"}
    allowed = {"call_ref", "product", "quantity", "unit", "confirmed", "output_unit"}
    if set(body) - allowed:
        return 400, {"error": "request must not supply an advisory or change the approved rate"}
    ref = body.get("call_ref")
    if not isinstance(ref, str) or not ref.strip() or len(ref) > 120:
        return 404, {"error": "call not found"}
    ev = visits._row(ref)
    if not ev or ev.get("event_type") != "prescription_approved":
        return 404, {"error": "active advisory call not found"}
    def hold(reason):
        return 200, {"decision": "Clarify", "reason": reason,
                     "say": "I understand your question. " + reason + " I can ask your agronomist to confirm."}
    try:
        with visits.lock:
            row = visits.db.execute("SELECT status, one_way, attempts FROM visit_calls WHERE event_id=?", (ref,)).fetchone()
        if not row or row[0] != "calling" or row[1] or not row[2]:
            return 404, {"error": "active two-way advisory call not found"}
        packet = visits._packet(ev)
        if (not packet or not packet.active or not packet.consent
                or getattr(packet, "advisory_kind", "") == "custom"
                or getattr(packet, "returned_farmer_id", ev["farmer_id"]) not in ("", ev["farmer_id"])
                or packet.farmer_id != ev["farmer_id"] or packet.cycle_id != ev["cycle_id"]
                or not ev["visit_id"] or packet.prescription_id != ev["visit_id"]
                or packet.prescription_status != "approved"):
            return hold("I cannot verify the current approved advisory for this call.")
        # Load the structured context; verify that it matches the same event and
        # packet. The caller cannot supply prescription data or a plot identifier.
        ctx = visits._audit_ctx(ev, packet)
        if (ctx.get("farmer_id") != ev["farmer_id"] or ctx.get("prescription_id") != ev["visit_id"]
                or ctx.get("prescription_status") != "approved"):
            return hold("I cannot verify the current approved advisory for this call.")
        # Area scaling is only available if the authoritative plot area is present.
        answer = calculate(_rx_context(ctx), product=body.get("product"), quantity=body.get("quantity"),
                           unit=body.get("unit"), confirmed=body.get("confirmed"),
                           output_unit=body.get("output_unit"), plot_area_acres=ctx.get("area_acres"))
        with visits.lock:
            # Do not return or authorize stale results after the call ends or retries.
            current = visits.db.execute(
                "SELECT status, one_way, attempts FROM visit_calls WHERE event_id=?", (ref,)).fetchone()
            if not current or tuple(current) != tuple(row):
                return 404, {"error": "active advisory call not found"}
            visits.db.execute(
                "INSERT INTO verified_dose_replies(event_id,attempt,context_digest,reply_digest) VALUES(?,?,?,?) "
                "ON CONFLICT(event_id,attempt,context_digest,reply_digest) DO NOTHING",
                (ref, row[2], _context_digest(ctx), _reply_digest(answer["say"])))
            visits.db.commit()
        return 200, answer
    except ConversionHold as exc:
        return hold(str(exc))
    except Exception:
        return hold("The approved rate is not available right now.")


def ensure_schema(db):
    """Store verified tool replies, not farmer details or a new recommendation."""
    db.execute("""CREATE TABLE IF NOT EXISTS verified_dose_replies (
        event_id TEXT NOT NULL, attempt INTEGER NOT NULL, context_digest TEXT NOT NULL,
        reply_digest TEXT NOT NULL,
        PRIMARY KEY(event_id, attempt, context_digest, reply_digest))""")


def _rx_context(ctx):
    return {"status": ctx.get("prescription_status"), "prescription_id": ctx.get("prescription_id"),
            "farmer_id": ctx.get("farmer_id"), "field_id": ctx.get("field_id"),
            "approved_by": ctx.get("prescription_approved_by"), "items": ctx.get("prescription_items")}


def _context_digest(ctx):
    return hashlib.sha256(json.dumps({"rx": _rx_context(ctx), "area": ctx.get("area_acres")},
                                     sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _reply_digest(text):
    # Whitespace and casing may change in a transcription; never ignore changed
    # punctuation, quantities, extra advice, or a translated/paraphrased reply.
    return hashlib.sha256(_norm(text).encode()).hexdigest()


def verified_reply(visits, event_id, ctx, text, attempt=None):
    """Recognize ONLY an exact tool-generated utterance from this call attempt.

    Other utterances still go through the original guardrail. Requiring the same
    current context digest also rejects a reply after a prescription change.
    """
    if not getattr(visits, "dose_tool_enabled", False) or ctx.get("plain_advice"):
        return False
    try:
        with visits.lock:
            row = visits.db.execute("SELECT attempts FROM visit_calls WHERE event_id=?", (event_id,)).fetchone()
            if not row or not row[0] or (attempt is not None and row[0] != attempt):
                return False
            return bool(visits.db.execute(
                "SELECT 1 FROM verified_dose_replies WHERE event_id=? AND attempt=? AND context_digest=? AND reply_digest=?",
                (event_id, row[0], _context_digest(ctx), _reply_digest(text))).fetchone())
    except Exception:
        return False
