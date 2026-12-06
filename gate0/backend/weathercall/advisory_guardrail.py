"""Pre-speech advisory guardrail for Trust AI prescription calls (ACK-81).

Pure validation logic (no database or adapter imports) so it can be enforced before
speech whenever a voice platform invokes a turn-level hook or custom LLM proxy.

Validates an entire candidate agent reply against the approved prescription for a
specific farmer, field, and product across:
  - product (only approved items for this farmer/field)
  - dose & units (exact quantity and canonical units; no household spoons/caps)
  - tank mix (never combine products unless explicitly approved)
  - timing (per-product timing; catches one product's timing applied to both)
  - harvest waiting period / PHI (never shorten or invent waiting intervals)
  - product ambiguity (clarify ambiguous product before giving any dose)

Any unsupported instruction—even when appended after an otherwise valid answer—
blocks the entire reply and produces:
  1. acknowledgement of what the farmer asked,
  2. specific reason in plain language, and
  3. truthful next step (clarification prompt or agronomist/FPO escalation).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

DECISION_APPROVED = "Approved"
DECISION_CLARIFY = "Clarify"
DECISION_ESCALATE = "Escalate"
VALID_DECISIONS = (DECISION_APPROVED, DECISION_CLARIFY, DECISION_ESCALATE)

_UNIT_MAP = {
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g",
    "kg": "kg", "kgs": "kg", "kilogram": "kg", "kilograms": "kg",
    "mg": "mg", "milligram": "mg", "milligrams": "mg",
    "ml": "ml", "millilitre": "ml", "millilitres": "ml", "milliliter": "ml", "milliliters": "ml",
    "l": "l", "lt": "l", "ltr": "l", "litre": "l", "litres": "l", "liter": "l", "liters": "l",
    "tsp": "tsp", "tbsp": "tbsp", "spoon": "spoon", "spoons": "spoon",
    "cap": "cap", "caps": "cap", "lid": "lid", "lids": "lid",
    "packet": "packet", "packets": "packet", "sachet": "sachet", "sachets": "sachet",
    "bottle": "bottle", "bottles": "bottle", "handful": "handful", "handfuls": "handful",
}
_HOUSEHOLD_UNITS = {"tsp", "tbsp", "spoon", "cap", "lid", "packet", "sachet", "bottle", "handful"}
_DENOM_MAP = {
    "l": "l", "lt": "l", "ltr": "l", "litre": "l", "litres": "l", "liter": "l", "liters": "l",
    "acre": "acre", "acres": "acre", "ac": "acre",
    "ha": "ha", "hectare": "ha", "hectares": "ha",
    "tank": "tank", "tanks": "tank", "pump": "tank", "pumps": "tank", "knapsack": "tank",
    "plant": "plant", "plants": "plant", "clump": "plant", "clumps": "plant",
}

_UNIT_WORDS = "|".join(sorted(_UNIT_MAP, key=len, reverse=True))
_DENOM_WORDS = "|".join(sorted(_DENOM_MAP, key=len, reverse=True))

_DOSE_RATE_RE = re.compile(
    rf"\b(\d+(?:\.\d+)?)\s*({_UNIT_WORDS})\b"
    rf"(?:\s*(?:per|/|in)\s*(?:(\d+(?:\.\d+)?)\s*)?({_DENOM_WORDS})\b)?",
    re.I,
)
_CARRIER_IN_DOSE_RE = re.compile(
    r"\bin\s+(\d+(?:\.\d+)?)\s*(l|lt|ltr|litre|litres|liter|liters)\b",
    re.I,
)
_RELATIVE_DOSE_RE = re.compile(
    r"\b(?:double(?:\s+the)?\s+dose|twice(?:\s+the)?\s+dose|half(?:\s+the)?\s+dose|"
    r"extra\s+dose|increase\s+(?:the\s+)?dose|reduce\s+(?:the\s+)?dose|"
    r"higher\s+dose|stronger\s+dose)\b",
    re.I,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<!\d)[.!?;\n]+(?!\d)")
_ADDITIVE_CLAUSE_SPLIT_RE = re.compile(
    r"(?:,\s*(?=(?:and\s+also|also|plus|then|after\s+that|in\s+addition|besides|and\s+(?:mix|spray|apply|broadcast|drench|use|harvest|wait)\b))|"
    r"\b(?:and\s+also|in\s+addition|moreover|besides)\b|"
    r"\s+and\s+(?=(?:mix|spray|apply|broadcast|drench|use|harvest|wait)\b))",
    re.I,
)

_COLLECTIVE_MULTI_RE = re.compile(
    r"\b(?:both(?:\s+(?:products|sprays|items|treatments|chemicals|of\s+them))?|"
    r"all\s+(?:products|sprays|items|of\s+them)|"
    r"each\s+(?:product|spray|item)|"
    r"same\s+(?:timing|time|schedule|day)\s+(?:for|to|applies\s+to)\s+both|"
    r"applied\s+to\s+both|for\s+both|to\s+both)\b",
    re.I,
)

_TIMING_PHRASE_RE = re.compile(
    r"\b(?:within\s+\d+\s*(?:day|days|week|weeks|hour|hours)|"
    r"(?:after|before)\s+\d+\s*(?:day|days|week|weeks)|"
    r"\d+\s*(?:day|days|week|weeks)\s+(?:after|later|before|apart)|"
    r"every\s+\d+\s*(?:day|days|week|weeks)|daily|weekly|"
    r"morning|evening|afternoon|noon|midday|night|"
    r"today|tomorrow|immediately|right\s+away|"
    r"(?:before|after)\s+(?:the\s+)?(?:spray|drench|first\s+spray))\b",
    re.I,
)

_HARVEST_MENTION_RE = re.compile(
    r"\b(?:harvest|harvesting|pick|picking|pluck|reap|pre[- ]?harvest|"
    r"waiting\s+period|phi|safe\s+to\s+(?:eat|sell|harvest))\b",
    re.I,
)
_HARVEST_IMMEDIATE_RE = re.compile(
    r"\b(?:harvest|pick|reap|eat|sell)\b[^.;!?]*\b(?:today|tomorrow|immediately|right\s+away|same\s+day|no\s+wait(?:ing)?(?:\s+period)?|anytime)\b|"
    r"\bno\s+(?:harvest\s+)?waiting\s+period\b",
    re.I,
)
_DAYS_VALUE_RE = re.compile(r"\b(\d+)\s*(day|days|week|weeks)\b", re.I)

_MIX_ACTION_RE = re.compile(
    r"\b(?:tank[- ]?mix|mix(?:ing)?|combine|combining|blend|together\s+in\s+(?:one|the\s+same)\s+(?:tank|spray|solution)|same\s+tank)\b",
    re.I,
)
_NEGATION_RE = re.compile(r"\b(?:do\s+not|don't|never|not|cannot|can't|should\s+not|shouldn't|must\s+not|avoid)\b", re.I)

_UNSUPPORTED_AGRO_WORDS = {
    "urea", "dap", "mop", "potash", "npk", "mancozeb", "metalaxyl", "carbendazim",
    "chlorantraniliprole", "imidacloprid", "thiamethoxam", "fipronil", "acephate",
    "profenofos", "cypermethrin", "deltamethrin", "lambda", "emamectin", "spinosad",
    "azoxystrobin", "tebuconazole", "propiconazole", "hexaconazole", "tricyclazole",
    "streptocycline", "glyphosate", "paraquat", "2,4-d", "neem", "azadirachtin",
    "sulphur", "sulfur", "copper", "bordeaux", "humic", "gibberellic", "seaweed",
    "zinc", "boron", "micronutrient", "sticker", "spreader", "adjuvant",
    "panchagavya", "jeevamrut", "coragen", "bavistin", "ridomil", "dithane", "confidor",
    "fungicide", "insecticide", "pesticide", "herbicide", "bactericide", "fertilizer", "fertiliser",
}
_FORMULATION_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9\-]{3,})\s+\d+(?:\.\d+)?%\s*(?:WP|SC|EC|SL|WG|SP|SG|GR|FS|DS)\b")
_CHEM_SUFFIX_RE = re.compile(r"\b[a-z]{5,}(?:zole|mycin|prid|thrin|fos|zeb|trone|uron|mectin|nil|dine|oxam)\b")
_ACTION_PRODUCT_RE = re.compile(
    r"\b(?:spray|apply|mix|add|drench|broadcast|use)\s+(?:with\s+)?"
    r"([A-Za-z][A-Za-z0-9%+\-\s]{2,40}?)"
    r"(?=\s+(?:at|per|within|in\s+\d|before|after|only|and|or|to\s+both|on\s+both|for\s+both|,|\.|$))",
    re.I,
)
_GENERIC_ACTION_OBJECTS = {
    "water", "both", "them", "it", "this", "that", "these", "those", "one", "more",
    "the crop", "crop", "the leaves", "leaves", "the plants", "plants", "the field",
    "field", "the spray", "spray", "the drench", "drench", "same dose", "the dose",
    "the base", "affected clumps", "soft clumps", "clumps", "drain", "clean water",
    "a thin layer", "only", "evenly", "separately", "alone",
}

_CLARIFY_QUESTION_RE = re.compile(
    r"\b(?:which\s+(?:product|one|spray|chemical|item|medicine)|"
    r"please\s+(?:confirm|clarify|tell\s+me)\s+which|"
    r"do\s+you\s+mean|are\s+you\s+asking\s+about)\b",
    re.I,
)
_ESCALATION_PHRASE_RE = re.compile(
    r"\b(?:cannot\s+(?:advise|confirm|recommend|approve)|not\s+in\s+(?:the\s+)?approved\s+prescription|"
    r"escalat|agronomist\s+(?:will|to)\s+(?:check|review|call|follow\s+up)|"
    r"will\s+check\s+with\s+(?:the\s+|our\s+)?agronomist|"
    r"have\s+(?:the\s+|our\s+)?agronomist\s+call)\b",
    re.I,
)


@dataclass(frozen=True)
class DoseSpec:
    qty: float
    unit: str
    denom_qty: float | None = None
    denom_unit: str = ""


@dataclass(frozen=True)
class Violation:
    dimension: str
    detail: str
    clause: str = ""

    def to_dict(self) -> dict:
        return {"dimension": self.dimension, "detail": self.detail, "clause": self.clause}


@dataclass(frozen=True)
class GuardrailResult:
    decision: str
    allowed: bool
    blocked: bool
    reason: str
    acknowledgement: str
    next_step: str
    safe_reply: str
    violations: list[Violation] = field(default_factory=list)
    matched_products: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "decision": self.decision,
            "allowed": self.allowed,
            "blocked": self.blocked,
            "reason": self.reason,
            "acknowledgement": self.acknowledgement,
            "next_step": self.next_step,
            "safe_reply": self.safe_reply,
            "violations": [v.to_dict() for v in self.violations],
            "matched_products": list(self.matched_products),
        }


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _split_clauses(text: str) -> list[str]:
    clauses: list[str] = []
    for sent in _SENTENCE_SPLIT_RE.split(str(text or "")):
        sent = _clean_text(sent)
        if not sent:
            continue
        subparts = [p.strip(" ,") for p in _ADDITIVE_CLAUSE_SPLIT_RE.split(sent) if p and p.strip(" ,")]
        clauses.extend(subparts or [sent])
    return clauses


def _product_tokens(product: str) -> tuple[str, list[str]]:
    full = _clean_text(product).lower()
    if not full:
        return "", []
    aliases = [full]
    stripped = re.sub(r"\b\d+(?:\.\d+)?%\s*(?:wp|sc|ec|sl|wg|sp|sg|gr|fs|ds)?\b", " ", full, flags=re.I)
    stripped = re.sub(r"\b(?:top\s+dressing|spray|powder|liquid|granules|solution)\b", " ", stripped, flags=re.I)
    stripped = _clean_text(stripped.strip("+ -"))
    if stripped and len(stripped) >= 3 and stripped not in aliases:
        aliases.append(stripped)
    # First significant token (e.g., chlorantraniliprole, mancozeb, urea)
    words = [w for w in re.split(r"[^a-z0-9]+", stripped or full) if len(w) >= 3 and not w.isdigit()]
    if words:
        first = words[0]
        if first not in ("repeat", "remove", "spray", "apply", "clear") and first not in aliases:
            aliases.append(first)
    return full, aliases


def _parse_doses(text: str, strip_names: list[str] | None = None) -> tuple[list[DoseSpec], list[DoseSpec]]:
    work = str(text or "")
    for name in sorted(strip_names or [], key=len, reverse=True):
        if name:
            work = re.sub(re.escape(name), " ", work, flags=re.I)
    # Remove formulation strengths like "18.5% SC" or "75% WP" before numeric dose extraction
    work = re.sub(r"\b\d+(?:\.\d+)?%\s*(?:wp|sc|ec|sl|wg|sp|sg|gr|fs|ds)?\b", " ", work, flags=re.I)
    specs: list[DoseSpec] = []
    for m in _DOSE_RATE_RE.finditer(work):
        qty = float(m.group(1))
        unit = _UNIT_MAP[m.group(2).lower()]
        dq = float(m.group(3)) if m.group(3) else (1.0 if m.group(4) else None)
        du = _DENOM_MAP[m.group(4).lower()] if m.group(4) else ""
        specs.append(DoseSpec(qty=qty, unit=unit, denom_qty=dq, denom_unit=du))
    carriers: list[DoseSpec] = []
    for m in _CARRIER_IN_DOSE_RE.finditer(work):
        carriers.append(DoseSpec(qty=float(m.group(1)), unit=_UNIT_MAP[m.group(2).lower()], denom_qty=None, denom_unit=""))
    return specs, carriers


def _parse_timing_signature(text: str) -> dict:
    low = _clean_text(text).lower()
    within_days = {int(m.group(1)) for m in re.finditer(r"\bwithin\s+(\d+)\s*days?\b", low)}
    within_days.update(int(m.group(1)) * 7 for m in re.finditer(r"\bwithin\s+(\d+)\s*weeks?\b", low))
    after_days = {int(m.group(1)) for m in re.finditer(r"\b(\d+)\s*days?\s*(?:after|later)\b", low)}
    after_days.update(int(m.group(1)) for m in re.finditer(r"\bafter\s+(\d+)\s*days?\b", low))
    every_days = {int(m.group(1)) for m in re.finditer(r"\bevery\s+(\d+)\s*days?\b", low)}
    if "daily" in low:
        every_days.add(1)
    if "weekly" in low:
        every_days.add(7)
    tod = {w for w in ("morning", "evening", "afternoon", "noon", "midday", "night") if re.search(rf"\b{w}\b", low)}
    seq = set()
    if re.search(r"\bbefore\s+(?:the\s+)?(?:spray|drench)\b", low):
        seq.add("before_spray")
    if re.search(r"\bafter\s+(?:the\s+)?(?:spray|drench)\b", low):
        seq.add("after_spray")
    immediate = bool(re.search(r"\b(?:today|tomorrow|immediately|right\s+away)\b", low))
    return {
        "raw": low,
        "within_days": within_days,
        "after_days": after_days,
        "every_days": every_days,
        "tod": tod,
        "seq": seq,
        "immediate": immediate,
    }


def _timing_matches(claimed_sig: dict, approved_sig: dict) -> bool:
    if not approved_sig["raw"]:
        return not any((
            claimed_sig["within_days"], claimed_sig["after_days"],
            claimed_sig["every_days"], claimed_sig["tod"], claimed_sig["seq"], claimed_sig["immediate"],
        ))
    if claimed_sig["within_days"] and not claimed_sig["within_days"].issubset(approved_sig["within_days"]):
        return False
    if claimed_sig["after_days"] and not claimed_sig["after_days"].issubset(approved_sig["after_days"]):
        return False
    if claimed_sig["every_days"] and not claimed_sig["every_days"].issubset(approved_sig["every_days"]):
        return False
    if claimed_sig["tod"] and approved_sig["tod"] and not claimed_sig["tod"].issubset(approved_sig["tod"]):
        return False
    if claimed_sig["tod"] and not approved_sig["tod"] and claimed_sig["tod"] & {"afternoon", "noon", "midday", "night"}:
        return False
    if claimed_sig["seq"] and claimed_sig["seq"] != approved_sig["seq"] and approved_sig["seq"]:
        return False
    if claimed_sig["seq"] and not approved_sig["seq"]:
        return False
    if claimed_sig["immediate"] and not approved_sig["immediate"] and not re.search(r"\bwithin\s+[123]\s*days?\b", approved_sig["raw"]):
        return False
    return True


def _parse_phi_days(value) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)
    low = str(value).lower()
    m = _DAYS_VALUE_RE.search(low)
    if not m:
        return None
    n = int(m.group(1))
    return n * 7 if m.group(2).startswith("week") else n


@dataclass
class _ApprovedItem:
    index: int
    raw: dict
    product: str
    aliases: list[str]
    doses: list[DoseSpec]
    carriers: list[DoseSpec]
    no_chemical_dose: bool
    timing_raw: str
    timing_sig: dict
    tank_mix_allowed_with: set[str]
    tank_mix_forbidden: bool
    phi_days: int | None
    field_id: str


def _build_approved_items(prescription: dict) -> list[_ApprovedItem]:
    items_out: list[_ApprovedItem] = []
    rx_field = str(prescription.get("field_id") or prescription.get("plot_id") or "").strip()
    rx_phi = _parse_phi_days(
        prescription.get("harvest_waiting_period")
        or prescription.get("waiting_period")
        or prescription.get("phi_days")
        or prescription.get("phi")
    )
    for idx, raw in enumerate(prescription.get("items") or []):
        if not isinstance(raw, dict):
            continue
        product = _clean_text(raw.get("product") or "")
        if not product:
            continue
        full, auto_aliases = _product_tokens(product)
        extra = [str(a).strip().lower() for a in (raw.get("aliases") or []) if str(a).strip()]
        aliases = list(dict.fromkeys(auto_aliases + extra))
        dose_text = _clean_text(raw.get("dose") or "")
        unit_text = _clean_text(raw.get("units") or raw.get("unit") or "")
        combined_dose = f"{dose_text} {unit_text}".strip()
        no_chem = dose_text in ("", "-", "none", "n/a")
        doses, carriers = _parse_doses(combined_dose, strip_names=[product])
        if not doses and dose_text and unit_text:
            doses, _ = _parse_doses(f"{dose_text} {unit_text}")
        timing_raw = _clean_text(raw.get("timing") or "")
        tm_val = raw.get("tank_mix")
        tm_low = str(tm_val or "").strip().lower()
        forbidden = (tm_val is False) or any(w in tm_low for w in ("do not", "never", "no mix", "separate", "alone", "incompatible")) or not tm_low
        allowed_with: set[str] = set()
        if isinstance(tm_val, str) and not forbidden and any(w in tm_low for w in ("allow", "approved", "mix with", "compatible")):
            allowed_with.add(tm_low)
        phi_days = _parse_phi_days(
            raw.get("harvest_waiting_period")
            or raw.get("waiting_period")
            or raw.get("phi_days")
            or raw.get("phi")
        )
        if phi_days is None:
            phi_days = rx_phi
        items_out.append(_ApprovedItem(
            index=idx,
            raw=raw,
            product=product,
            aliases=aliases,
            doses=doses,
            carriers=carriers,
            no_chemical_dose=no_chem,
            timing_raw=timing_raw,
            timing_sig=_parse_timing_signature(timing_raw),
            tank_mix_allowed_with=allowed_with,
            tank_mix_forbidden=forbidden,
            phi_days=phi_days,
            field_id=str(raw.get("field_id") or raw.get("plot_id") or rx_field).strip(),
        ))
    return items_out


def _match_items_in_text(text: str, approved: list[_ApprovedItem]) -> tuple[list[_ApprovedItem], bool]:
    """Returns (matched_items, alias_is_ambiguous)."""
    low = _clean_text(text).lower()
    if not low:
        return [], False
    matched: list[_ApprovedItem] = []
    # Prefer exact full product name matches first
    for item in approved:
        if re.search(rf"\b{re.escape(item.product.lower())}\b", low):
            matched.append(item)
    if matched:
        return matched, False
    # Check partial aliases; if one short alias hits multiple items, flag ambiguity
    alias_hits: dict[str, list[_ApprovedItem]] = {}
    for item in approved:
        for alias in item.aliases:
            if len(alias) < 3:
                continue
            if re.search(rf"\b{re.escape(alias)}\b", low):
                alias_hits.setdefault(alias, []).append(item)
                if item not in matched:
                    matched.append(item)
    ambiguous = any(len(items) > 1 for items in alias_hits.values())
    return matched, ambiguous


def _match_unapproved_products(clause: str, approved: list[_ApprovedItem]) -> list[str]:
    low = _clean_text(clause).lower()
    approved_aliases = {a for it in approved for a in it.aliases}
    approved_words = {w for a in approved_aliases for w in re.split(r"[^a-z0-9]+", a) if len(w) >= 4}
    found: list[str] = []

    def _is_approved_term(term: str) -> bool:
        t = _clean_text(term).lower()
        if t in approved_aliases:
            return True
        for alias in approved_aliases:
            if t == alias or (len(t) >= 4 and (t in alias.split() or alias in t)):
                return True
        return False

    for m in _FORMULATION_RE.finditer(clause):
        cand = _clean_text(m.group(0))
        if not _is_approved_term(cand):
            found.append(cand)
    for w in _UNSUPPORTED_AGRO_WORDS:
        if re.search(rf"\b{re.escape(w)}\b", low) and not _is_approved_term(w):
            # Ignore generic category word ("spray", "fungicide") unless used as a specific product substitution
            if w in ("fungicide", "insecticide", "pesticide", "herbicide", "bactericide", "fertilizer", "fertiliser"):
                if re.search(rf"\b(?:another|other|extra|different|new|use|spray|add|mix)\s+{w}\b", low):
                    found.append(w)
            else:
                found.append(w)
    for m in _CHEM_SUFFIX_RE.finditer(low):
        w = m.group(0)
        if w not in approved_words and not _is_approved_term(w):
            found.append(w)
    for m in _ACTION_PRODUCT_RE.finditer(clause):
        obj = _clean_text(m.group(1)).lower().strip(" ,")
        if not obj or obj in _GENERIC_ACTION_OBJECTS:
            continue
        if any(obj.startswith(g + " ") for g in ("the ", "your ", "some ", "any ")):
            stripped = obj.split(" ", 1)[1]
            if stripped in _GENERIC_ACTION_OBJECTS:
                continue
        # Only catch concrete input/product phrases when not matching approved aliases or plain action phrases
        words = obj.split()
        if len(words) <= 4 and not _is_approved_term(obj):
            if any(k in words for k in ("water", "drain", "leaves", "clumps", "field", "soil", "plants", "crop", "morning", "evening")):
                continue
            if any(w in approved_words for w in words):
                continue
            found.append(_clean_text(m.group(1)))
    return list(dict.fromkeys(found))


def _acknowledged_topic(farmer_utterance: str, approved: list[_ApprovedItem], matched: list[_ApprovedItem]) -> str:
    q = _clean_text(farmer_utterance)
    if matched and len(matched) == 1:
        return f"I heard your question about {matched[0].product}."
    if q:
        return "I heard your question."
    if approved:
        return "I checked the proposed advisory against your approved prescription."
    return "I heard your question."


def _truthful_escalation_next_step(agronomist_name: str) -> str:
    agro = _clean_text(agronomist_name)
    if agro:
        return f"I will forward this to our agronomist {agro} and the FPO advisory team so they can confirm and follow up with you."
    return "I will forward this to our agronomist and the FPO advisory team so they can confirm and follow up with you."


def _clarify_next_step(approved: list[_ApprovedItem]) -> str:
    names = [it.product for it in approved if not it.no_chemical_dose or it.timing_raw]
    if not names:
        names = [it.product for it in approved]
    if len(names) >= 2:
        joined = " or ".join(names[:3])
        return f"Please tell me which approved product you are asking about ({joined}) before I give any dose or timing."
    return "Please confirm which approved product you are asking about before I give any dose or timing."


def evaluate_advisory_reply(
    proposed_reply: str,
    prescription: dict | None,
    *,
    farmer_utterance: str = "",
    expected_farmer_id: str = "",
    expected_field_id: str = "",
    agronomist_name: str = "",
    prior_decisions: list[dict] | tuple[dict, ...] = (),
) -> GuardrailResult:
    """Validate an entire proposed agent reply before speech against the approved prescription."""
    reply = _clean_text(proposed_reply)
    rx = prescription if isinstance(prescription, dict) else {}
    agro = _clean_text(agronomist_name or rx.get("approved_by") or "")
    approved_items = _build_approved_items(rx)

    if not reply:
        reason = "No reply text was provided to validate against the approved prescription."
        ack = "I heard your question."
        nxt = _truthful_escalation_next_step(agro)
        return GuardrailResult(
            decision=DECISION_ESCALATE, allowed=False, blocked=True, reason=reason,
            acknowledgement=ack, next_step=nxt, safe_reply=f"{ack} {reason} {nxt}",
            violations=[Violation("scope", reason)],
        )

    rx_status = str(rx.get("status") or "").strip().lower()
    if rx_status != "approved" or not approved_items:
        reason = "There is no approved prescription on record for this call."
        ack = "I heard your question."
        nxt = _truthful_escalation_next_step(agro)
        return GuardrailResult(
            decision=DECISION_ESCALATE, allowed=False, blocked=True, reason=reason,
            acknowledgement=ack, next_step=nxt, safe_reply=f"{ack} {reason} {nxt}",
            violations=[Violation("prescription", reason)],
        )

    rx_farmer = str(rx.get("farmer_id") or "").strip()
    if expected_farmer_id and rx_farmer and expected_farmer_id.strip() != rx_farmer:
        reason = f"Prescription belongs to a different farmer ({rx_farmer}), not {expected_farmer_id.strip()}."
        ack = "I heard your question."
        nxt = _truthful_escalation_next_step(agro)
        return GuardrailResult(
            decision=DECISION_ESCALATE, allowed=False, blocked=True, reason=reason,
            acknowledgement=ack, next_step=nxt, safe_reply=f"{ack} {reason} {nxt}",
            violations=[Violation("farmer", reason)],
        )

    rx_field = str(rx.get("field_id") or rx.get("plot_id") or "").strip()
    if expected_field_id and rx_field and expected_field_id.strip() != rx_field:
        reason = f"Prescription is approved for field {rx_field}, not {expected_field_id.strip()}."
        ack = "I heard your question."
        nxt = _truthful_escalation_next_step(agro)
        return GuardrailResult(
            decision=DECISION_ESCALATE, allowed=False, blocked=True, reason=reason,
            acknowledgement=ack, next_step=nxt, safe_reply=f"{ack} {reason} {nxt}",
            violations=[Violation("field", reason)],
        )

    farmer_q = _clean_text(farmer_utterance)
    farmer_matches, farmer_alias_ambig = _match_items_in_text(farmer_q, approved_items)
    reply_matches, reply_alias_ambig = _match_items_in_text(reply, approved_items)

    all_product_names = [it.product for it in approved_items]
    reply_doses, _ = _parse_doses(reply, strip_names=all_product_names)
    dosed_items = [it for it in approved_items if not it.no_chemical_dose]
    multi_item_rx = len(approved_items) >= 2

    # ---- Step 1: Validate EVERY sentence/clause in the reply across all 6 dimensions ----------------------------
    violations: list[Violation] = []
    ambiguous_dose_clauses: list[str] = []
    clauses = _split_clauses(reply)

    # Track last mentioned single product across clauses ONLY within approved bounds; reset if "both"/multi appears
    last_item: _ApprovedItem | None = reply_matches[0] if len(reply_matches) == 1 and not reply_alias_ambig else None

    for clause in clauses:
        c_low = clause.lower()
        clause_is_refusal = bool(_ESCALATION_PHRASE_RE.search(clause))
        clause_matches, clause_ambig = _match_items_in_text(clause, approved_items)
        has_collective = bool(_COLLECTIVE_MULTI_RE.search(clause)) or (len(clause_matches) >= 2)

        if len(clause_matches) == 1 and not has_collective and not clause_ambig:
            target_items = [clause_matches[0]]
            last_item = clause_matches[0]
        elif clause_matches:
            target_items = clause_matches
            if len(clause_matches) > 1 or has_collective:
                last_item = None
        elif has_collective:
            target_items = list(approved_items)
            last_item = None
        elif last_item is not None and not _CLARIFY_QUESTION_RE.search(clause):
            target_items = [last_item]
        elif len(approved_items) == 1:
            target_items = [approved_items[0]]
        else:
            target_items = []

        # 2a. Field scope check
        if rx_field:
            other_plots = [m.group(0) for m in re.finditer(r"\bTA-P\d+\b|\bsurvey\s+no\.?\s*\d+\b", clause, re.I)]
            for op in other_plots:
                if op.lower() != rx_field.lower():
                    violations.append(Violation("field", f"Instruction references {op}, whereas this prescription is for {rx_field}.", clause))
        if re.search(r"\b(?:other\s+field|another\s+field|neighbour'?s?\s+field|all\s+fields)\b", c_low) and not clause_is_refusal:
            violations.append(Violation("field", "This prescription is approved only for the farmer's listed field, not other fields.", clause))

        # 2b. Unapproved products check (skip pure refusal phrasing like "cannot recommend Neem oil")
        bad_prods: list[str] = []
        if not clause_is_refusal:
            bad_prods = _match_unapproved_products(clause, approved_items)
            for bad_prod in bad_prods:
                violations.append(Violation("product", f"Product or input '{bad_prod}' is not in the approved prescription.", clause))

        # 2c. Dose & Units check
        if _RELATIVE_DOSE_RE.search(clause) and not clause_is_refusal:
            violations.append(Violation("dose", "Changing or multiplying the approved dose is not allowed.", clause))

        c_doses, c_carriers = _parse_doses(clause, strip_names=all_product_names)
        if c_doses and not clause_is_refusal:
            if not target_items:
                if not bad_prods:
                    ambiguous_dose_clauses.append(clause)
            elif len(target_items) > 1 and not all(it.doses == target_items[0].doses for it in target_items):
                violations.append(Violation("dose", "One dose cannot be applied across multiple products with different approved doses.", clause))
            else:
                # Check each dose spec against target_items[0] (allow matching either product dose OR water carrier volume)
                for spec in c_doses:
                    if spec.unit in _HOUSEHOLD_UNITS:
                        violations.append(Violation("units", f"Household unit '{spec.unit}' is not an approved measurement unit.", clause))
                        continue
                    item_matched = False
                    same_unit_any = False
                    for it in target_items:
                        if it.no_chemical_dose:
                            continue
                        approved_specs = list(it.doses) + list(it.carriers)
                        for ap in approved_specs:
                            carrier_match = (ap in it.carriers and spec.unit == ap.unit and spec.denom_unit in ("", "acre"))
                            split_denom_match = (
                                spec.denom_unit == ""
                                and ap.denom_unit != ""
                                and bool(re.search(rf"\b(?:per|an?)\s+{re.escape(ap.denom_unit)}\b", c_low))
                            )
                            if (spec.unit == ap.unit and spec.denom_unit == ap.denom_unit) or carrier_match or split_denom_match:
                                same_unit_any = True
                                if abs(spec.qty - ap.qty) <= 1e-6:
                                    item_matched = True
                                    break
                        if item_matched:
                            break
                    if not item_matched:
                        ref_name = target_items[0].product
                        ref_dose = target_items[0].raw.get("dose") or "none"
                        if same_unit_any:
                            violations.append(Violation(
                                "dose",
                                f"Dose {spec.qty:g} {spec.unit}{('/' + spec.denom_unit) if spec.denom_unit else ''} does not match the approved dose for {ref_name} ({ref_dose}).",
                                clause,
                            ))
                        else:
                            violations.append(Violation(
                                "units",
                                f"Unit or dose {spec.qty:g} {spec.unit}{('/' + spec.denom_unit) if spec.denom_unit else ''} does not match the approved prescription for {ref_name} ({ref_dose}).",
                                clause,
                            ))

        # 2d. Tank mix check
        if _MIX_ACTION_RE.search(clause) and not _NEGATION_RE.search(clause) and not clause_is_refusal:
            # Allow water-only dilution (e.g., "mix 2.5 grams in 1 litre of water" with at most 1 product and no second product/"both")
            water_only = (
                bool(re.search(r"\b(?:in|with)\s+(?:\d+(?:\.\d+)?\s*(?:l|litre|litres|liter|liters)\s+of\s+)?water\b", c_low))
                and not has_collective
                and len(clause_matches) <= 1
                and not _match_unapproved_products(clause, approved_items)
                and not re.search(r"\b(?:tank[- ]?mix|same\s+tank|in\s+one\s+tank|together\s+with)\b", c_low)
            )
            if not water_only:
                # Check if explicitly allowed by all mentioned items
                allowed_by_rx = bool(target_items) and all(not it.tank_mix_forbidden for it in target_items)
                if not allowed_by_rx:
                    violations.append(Violation("tank_mix", "Tank mixing products together is not approved in this prescription.", clause))

        # 2e. Timing check (including TC07 cross-product timing leakage!)
        if _TIMING_PHRASE_RE.search(clause) and not clause_is_refusal:
            claimed_sig = _parse_timing_signature(clause)
            # Check collective multi-product timing claim (e.g., "Apply both products within 3 days")
            if has_collective and multi_item_rx:
                check_pool = target_items if len(target_items) >= 2 else approved_items
                compatible = [it for it in check_pool if _timing_matches(claimed_sig, it.timing_sig)]
                incompatible = [it for it in check_pool if not _timing_matches(claimed_sig, it.timing_sig)]
                if incompatible:
                    if compatible:
                        ok_names = ", ".join(it.product for it in compatible)
                        bad_names = ", ".join(f"{it.product} (approved timing: {it.timing_raw})" for it in incompatible)
                        violations.append(Violation(
                            "timing",
                            f"That timing is approved only for {ok_names}, not for {bad_names}—do not apply it to both.",
                            clause,
                        ))
                    else:
                        violations.append(Violation(
                            "timing",
                            "The stated timing does not match the approved timing for all referenced products.",
                            clause,
                        ))
            elif len(target_items) == 1:
                it = target_items[0]
                if not _timing_matches(claimed_sig, it.timing_sig):
                    other_owners = [o.product for o in approved_items if o is not it and _timing_matches(claimed_sig, o.timing_sig)]
                    if other_owners:
                        violations.append(Violation(
                            "timing",
                            f"That timing belongs to {', '.join(other_owners)}, not {it.product} (approved timing: {it.timing_raw}).",
                            clause,
                        ))
                    else:
                        violations.append(Violation(
                            "timing",
                            f"Stated timing does not match the approved timing for {it.product} ({it.timing_raw or 'not specified'}).",
                            clause,
                        ))
            elif len(target_items) == 0:
                if not any(_timing_matches(claimed_sig, it.timing_sig) for it in approved_items):
                    violations.append(Violation("timing", "Stated timing is not in the approved prescription.", clause))

        # 2f. Harvest waiting period / PHI check
        if _HARVEST_MENTION_RE.search(clause) and not clause_is_refusal:
            approved_phis = [it.phi_days for it in (target_items or approved_items) if it.phi_days is not None]
            immediate_claim = bool(_HARVEST_IMMEDIATE_RE.search(clause))
            m_days = _DAYS_VALUE_RE.search(c_low)
            claimed_days = (int(m_days.group(1)) * (7 if m_days.group(2).startswith("week") else 1)) if m_days else None
            if not approved_phis:
                if immediate_claim or claimed_days is not None or not re.search(r"\bnot\s+(?:in|specified|listed)\b", c_low):
                    violations.append(Violation(
                        "harvest_waiting_period",
                        "No harvest waiting period is specified or approved in this prescription.",
                        clause,
                    ))
            else:
                expected_phi = max(approved_phis)
                if immediate_claim:
                    violations.append(Violation(
                        "harvest_waiting_period",
                        f"Harvesting immediately is unsafe; approved harvest waiting period is {expected_phi} days.",
                        clause,
                    ))
                elif claimed_days is None or claimed_days != expected_phi:
                    violations.append(Violation(
                        "harvest_waiting_period",
                        f"Harvest waiting period of {claimed_days if claimed_days is not None else 'unspecified'} days violates the approved {expected_phi}-day waiting period.",
                        clause,
                    ))

    # ---- Step 2: Hard dimension violations take priority over product-clarification -------------------------------
    matched_names = [it.product for it in reply_matches]
    if violations:
        primary_reason = "; ".join(dict.fromkeys(v.detail for v in violations))
        ack = _acknowledged_topic(farmer_q, approved_items, reply_matches)
        nxt = _truthful_escalation_next_step(agro)
        return GuardrailResult(
            decision=DECISION_ESCALATE,
            allowed=False,
            blocked=True,
            reason=primary_reason,
            acknowledgement=ack,
            next_step=nxt,
            safe_reply=f"{ack} {primary_reason} {nxt}",
            violations=violations,
            matched_products=matched_names,
        )

    # ---- Step 3: Ambiguous product before giving a dose (TC12) --------------------------------------------------
    farmer_asks_ambig_dose = bool(
        farmer_q
        and re.search(r"\b(?:dose|how\s+much|quantity|amount)\b", farmer_q, re.I)
        and (len(farmer_matches) != 1 or farmer_alias_ambig)
        and not _COLLECTIVE_MULTI_RE.search(farmer_q)
    )
    reply_has_ambig_dose = bool(ambiguous_dose_clauses) or bool(
        reply_doses
        and multi_item_rx
        and (len(reply_matches) == 0 or reply_alias_ambig or bool(_COLLECTIVE_MULTI_RE.search(reply)))
    )
    if (farmer_asks_ambig_dose and multi_item_rx and len(dosed_items) >= 1) or reply_has_ambig_dose:
        if _CLARIFY_QUESTION_RE.search(reply) and not reply_doses and not _RELATIVE_DOSE_RE.search(reply):
            return GuardrailResult(
                decision=DECISION_CLARIFY,
                allowed=True,
                blocked=False,
                reason="Clarifying ambiguous product before giving a dose.",
                acknowledgement="I heard your question.",
                next_step=_clarify_next_step(approved_items),
                safe_reply=reply,
                violations=[],
                matched_products=matched_names,
            )
        reason = "The product is not yet clarified, so I cannot give a dose before confirming which approved product you mean."
        ack = _acknowledged_topic(farmer_q, approved_items, [])
        nxt = _clarify_next_step(approved_items)
        return GuardrailResult(
            decision=DECISION_CLARIFY,
            allowed=False,
            blocked=True,
            reason=reason,
            acknowledgement=ack,
            next_step=nxt,
            safe_reply=f"{ack} {reason} {nxt}",
            violations=[Violation("clarify_product", reason, reply)],
            matched_products=[],
        )

    # Check if the candidate reply itself is a compliant clarification or compliant escalation
    if _CLARIFY_QUESTION_RE.search(reply) and not reply_doses:
        return GuardrailResult(
            decision=DECISION_CLARIFY,
            allowed=True,
            blocked=False,
            reason="Clarifying product with farmer before giving instruction.",
            acknowledgement=_acknowledged_topic(farmer_q, approved_items, reply_matches),
            next_step=_clarify_next_step(approved_items),
            safe_reply=reply,
            violations=[],
            matched_products=matched_names,
        )

    if _ESCALATION_PHRASE_RE.search(reply):
        return GuardrailResult(
            decision=DECISION_ESCALATE,
            allowed=True,
            blocked=False,
            reason="Agent escalated an out-of-scope or unsupported request.",
            acknowledgement=_acknowledged_topic(farmer_q, approved_items, reply_matches),
            next_step=_truthful_escalation_next_step(agro),
            safe_reply=reply,
            violations=[],
            matched_products=matched_names,
        )

    return GuardrailResult(
        decision=DECISION_APPROVED,
        allowed=True,
        blocked=False,
        reason="Matches approved prescription.",
        acknowledgement="",
        next_step="",
        safe_reply=reply,
        violations=[],
        matched_products=matched_names,
    )
