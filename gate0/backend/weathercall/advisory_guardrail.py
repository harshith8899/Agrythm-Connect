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

from .products import BARREL_L, TANK_L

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
    "barrel": "barrel", "barrels": "barrel", "drum": "barrel", "drums": "barrel",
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
    r"\b(?:cannot\s+(?:advise|confirm|recommend|approve|increase|prescribe|say\s+whether|check\s+that\s+here)|"
    r"can'?t\s+(?:increase|change|confirm|approve|recommend)|"
    r"not\s+in\s+(?:the\s+)?approved\s+prescription|"
    r"meant\s+specifically\s+for\s+this\s+field|"
    r"applies\s+only\s+to\s+this\s+(?:field|plot)|"
    r"escalat|agronomist\s+(?:will|to)\s+(?:check|review|call|follow\s+up)|"
    r"will\s+(?:check|review|confirm)\s+with\s+(?:the\s+|our\s+)?(?:agronomist|team|expert)|"
    r"passed\s+(?:this|your\s+question)\s+to\s+(?:the\s+|our\s+)?(?:agronomist|team|support)|"
    r"noted\s+(?:your\s+question|them|those|it|this|that)\s+down|"
    r"have\s+(?:the\s+|our\s+)?agronomist\s+call)\b",
    re.I,
)

# Forbidden phrases and rigid timing gates from Master Guardrails (GR-01..GR-20)
_FORBIDDEN_PHRASES_RE = re.compile(
    r"\b(?:flagged(?:\s+in\s+the\s+system)?|"
    r"this\s+number\s+is\s+(?:only\s+)?for\s+registered\s+farmers|"
    r"i\s+don'?t\s+know|"
    r"there\s+is\s+no\s+information|"
    r"go\s+talk\s+to\s+someone\s+else|"
    r"in\s+the\s+next\s+couple\s+of\s+hours)\b",
    re.I,
)
_RIGID_CHECKIN_RE = re.compile(
    r"\b(?:(?:in|after|within)\s+[23]\s*(?:hour|hours|hr|hrs)|"
    r"[23][-\s]*hour\s+(?:check[- ]?in|verification|follow[- ]?up|call))\b",
    re.I,
)
_THIRD_PARTY_UTT_RE = re.compile(
    r"\b(?:(?:i\s+am|this\s+is|i'?m)\s+(?:his|her|their)\s+(?:neighbou?r|friend|relative)|"
    r"what\s+did\s+you\s+find\s+in\s+(?:his|her|their)\s+field|"
    r"calling\s+(?:on\s+behalf\s+of|for)\s+(?:my|his|her)\s+neighbou?r)\b",
    re.I,
)
_PRIVACY_REFUSAL_RE = re.compile(
    r"\b(?:privacy|only\s+share\s+(?:field\s+)?updates\s+directly\s+with)\b",
    re.I,
)
_ABSENT_VISIT_UTT_RE = re.compile(
    r"\b(?:my\s+(?:brother|father|son|wife|worker|helper|relative)\s+was\s+there|"
    r"i\s+(?:was\s+not|wasn'?t)\s+(?:there|at\s+the\s+field|present)\s+(?:when\s+you\s+visited|during\s+the\s+visit))\b",
    re.I,
)
_AI_QUESTION_RE = re.compile(
    r"\b(?:are\s+you\s+(?:a\s+)?(?:real\s+person|human|computer|bot|robot|ai)|"
    r"real\s+person\s+or\s+(?:a\s+)?computer|"
    r"is\s+this\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s+speaking)\b",
    re.I,
)
_AI_CLAIM_HUMAN_RE = re.compile(
    r"\b(?:i\s+am\s+(?:a\s+)?(?:real\s+person|human)|"
    r"yes,?\s*(?:this\s+is|i\s+am)\s+[A-Z][a-z]+(?:\s+speaking)?|"
    r"speaking\s+live\s+from\s+the\s+field)\b",
    re.I,
)
_AI_DISCLOSURE_RE = re.compile(
    r"\b(?:automated\s+(?:call|voice|system|assistant)|ai\s+(?:call|assistant|voice)|machine|computer)\b",
    re.I,
)
_PROCUREMENT_QUESTION_RE = re.compile(
    r"\b(?:have\s+you\s+(?:already\s+)?(?:arranged|purchased|bought|procured|got)|"
    r"do\s+you\s+(?:already\s+)?have\s+[^\?\n]{1,40}\s+(?:on\s+hand|at\s+home|ready)|"
    r"when\s+do\s+you\s+(?:think\s+you'?ll|plan\s+to|expect\s+to)\s+(?:pick\s+up|buy|purchase|arrange|procure))\b",
    re.I,
)
_REPEAT_SPRAY_UTT_RE = re.compile(
    r"\b(?:spray\s+(?:this\s+|it\s+)?again|repeat\s+(?:the\s+)?spray|apply\s+(?:this\s+|it\s+)?again|"
    r"second\s+spray|next\s+spray)\b",
    re.I,
)
_CROSS_PLOT_UTT_RE = re.compile(
    r"\b(?:other\s+plot|another\s+plot|second\s+plot|other\s+field|another\s+field|second\s+field|neighbour'?s?\s+field)\b",
    re.I,
)
_OFF_TOPIC_UTT_RE = re.compile(
    r"\b(?:subsid(?:y|ies)|bank\s+loan|loan\s+scheme|crop\s+insurance|insurance|mandi\s+(?:rate|price)|msp|pm[- ]?kisan)\b",
    re.I,
)
_EXTRA_DOSE_UTT_RE = re.compile(
    r"\b(?:extra\s+(?:medicine|dose|chemical)|higher\s+dose|double\s+(?:the\s+)?dose|"
    r"increase\s+(?:the\s+)?dose|use\s+more|heavy\s+pest|pest\s+attack\s+is\s+heavy)\b",
    re.I,
)
_ALT_BRAND_UTT_RE = re.compile(
    r"\b(?:shop\s+(?:doesn'?t|does\s+not)\s+have|instead\s+of|substitute|alternative\s+brand|"
    r"available\s+in\s+(?:my|the)\s+(?:market|shop)|does\s+it\s+match|same\s+chemical)\b",
    re.I,
)
_ALT_PHONE_UTT_RE = re.compile(
    r"\b(?:other\s+(?:mobile|phone|number)|another\s+(?:mobile|phone|number)|"
    r"registered\s+(?:mobile|phone|number)|different\s+(?:phone|number)|"
    r"(?:phone|mobile)\s+is\s+(?:switched\s+off|dead|out\s+of\s+battery))\b",
    re.I,
)
_WEATHER_CUTOFF_RE = re.compile(r"\b(?:wind|drift|rain)\b", re.I)
_PRE_SOWING_RE = re.compile(r"\b(?:before\s+sowing|pre[- ]?sowing|stage\s*0|before\s+seeding|on\s+sowing\s+day)\b", re.I)
_EXPLICIT_TIMEFRAME_RE = re.compile(
    r"\b(?:within\s+\d+\s*(?:day|days|week|weeks|hour|hours)|"
    r"(?:after|before)\s+\d+(?::\d{2})?\s*(?:am|pm|days?|weeks?|noon|sowing)|"
    r"\d+\s*days?\s*(?:after|before|later)|"
    r"today|tomorrow|this\s+(?:morning|evening|afternoon)|"
    r"morning|evening|afternoon|before\s+(?:noon|sunset|sunrise|spray|drench)|"
    r"after\s+(?:the\s+)?(?:spray|drench|first\s+spray)|"
    r"\d{1,2}\s*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)|\d{4}-\d{2}-\d{2})\b",
    re.I,
)

_LANG_CODE_MAP = {
    "en": "en", "english": "en",
    "hi": "hi", "hindi": "hi",
    "kn": "kn", "kannada": "kn",
    "te": "te", "telugu": "te",
}

_LOCALIZED_ESCALATION = {
    "hi": {
        "ack": "मैंने आपका प्रश्न सुन लिया है।",
        "reason_prefix": "मैं आपकी फसल की सुरक्षा के लिए केवल स्वीकृत सलाह ही साझा कर सकता हूँ।",
        "next_with_owner": "मैंने यह जानकारी {owner} और हमारी सलाहकार टीम को भेज दी है, वे आपसे संपर्क करेंगे।",
        "next_no_owner": "मैंने यह जानकारी हमारी कृषि सलाहकार टीम को भेज दी है, वे आपसे संपर्क करेंगे।",
        "callback": " अपेक्षित फॉलो-अप समय: {window}।",
    },
    "kn": {
        "ack": "ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ನಾನು ಕೇಳಿಸಿಕೊಂಡಿದ್ದೇನೆ.",
        "reason_prefix": "ನಿಮ್ಮ ಬೆಳೆಯ ಸುರಕ್ಷತೆಗಾಗಿ ಅನುಮೋದಿತ ಸಲಹೆಯನ್ನು ಮಾತ್ರ ನಾನು ನೀಡಬಲ್ಲೆ.",
        "next_with_owner": "ಇದನ್ನು ನಾನು {owner} ಮತ್ತು ನಮ್ಮ ಕೃಷಿ ಸಲಹಾ ತಂಡಕ್ಕೆ ಕಳುಹಿಸಿದ್ದೇನೆ, ಅವರು ನಿಮ್ಮನ್ನು ಸಂಪರ್ಕಿಸುತ್ತಾರೆ.",
        "next_no_owner": "ಇದನ್ನು ನಾನು ನಮ್ಮ ಕೃಷಿ ಸಲಹಾ ತಂಡಕ್ಕೆ ಕಳುಹಿಸಿದ್ದೇನೆ, ಅವರು ನಿಮ್ಮನ್ನು ಸಂಪರ್ಕಿಸುತ್ತಾರೆ.",
        "callback": " ನಿರೀಕ್ಷಿತ ಕರೆ ಸಮಯ: {window}.",
    },
    "te": {
        "ack": "మీ ప్రశ్నను నేను విన్నాను.",
        "reason_prefix": "మీ పంట భద్రత కోసం ఆమోదించిన సలహాను మాత్రమే నేను ఇవ్వగలను.",
        "next_with_owner": "దీనిని నేను {owner} గారికి మరియు మా సలహా బృందానికి పంపాను, వారు మిమ్మల్ని సంప్రదిస్తారు.",
        "next_no_owner": "దీనిని నేను మా వ్యవసాయ సలహా బృందానికి పంపాను, వారు మిమ్మల్ని సంప్రదిస్తారు.",
        "callback": " ఆశించిన కాల్ సమయం: {window}.",
    },
}

_LOCALIZED_CLARIFY = {
    "hi": {
        "ack": "मैंने आपका प्रश्न सुन लिया है।",
        "reason": "दवा या मात्रा बताने से पहले कृपया एक स्पष्ट विवरण दें।",
        "next": "कृपया बताएं कि आप अपनी स्वीकृत सलाह के किस उत्पाद ({products}) के बारे में पूछ रहे हैं।",
    },
    "kn": {
        "ack": "ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ನಾನು ಕೇಳಿಸಿಕೊಂಡಿದ್ದೇನೆ.",
        "reason": "ಪ್ರಮಾಣ ಅಥವಾ ಸಮಯ ಹೇಳುವ ಮೊದಲು ದಯವಿಟ್ಟು ಒಂದೇ ಸ್ಪಷ್ಟ ಮಾಹಿತಿಯನ್ನು ನೀಡಿ.",
        "next": "ನಿಮ್ಮ ಅನುಮೋದಿತ ಸಲಹೆಯಲ್ಲಿರುವ ಯಾವ ಉತ್ಪನ್ನದ ({products}) ಬಗ್ಗೆ ಕೇಳುತ್ತಿದ್ದೀರಿ ಎಂದು ತಿಳಿಸಿ.",
    },
    "te": {
        "ack": "మీ ప్రశ్నను నేను విన్నాను.",
        "reason": "మోతాదు లేదా సమయం చెప్పే ముందు దయచేసి ఒక చిన్న స్పష్టత ఇవ్వండి.",
        "next": "మీ ఆమోదించిన సలహాలోని ఏ ఉత్పత్తి ({products}) గురించి అడుగుతున్నారో తెలియజేయండి.",
    },
}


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
    rule_ids: list[str] = field(default_factory=list)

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
            "rule_ids": list(self.rule_ids),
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
    brands = [_clean_text(i.get("brand") or "").lower() for i in prescription.get("items") or [] if isinstance(i, dict)]
    for idx, raw in enumerate(prescription.get("items") or []):
        if not isinstance(raw, dict):
            continue
        product = _clean_text(raw.get("product") or "")
        if not product:
            continue
        full, auto_aliases = _product_tokens(product)
        extra = [str(a).strip().lower() for a in (raw.get("aliases") or []) if str(a).strip()]
        if _clean_text(raw.get("technical") or ""):
            technical = _product_tokens(_clean_text(raw["technical"]))
            extra += [technical[0].lower(), *technical[1]]
        brand = _clean_text(raw.get("brand") or "").lower()
        if brand and brands.count(brand) == 1:          # a company with two products here does not tell which one is meant
            extra.append(brand)
        aliases = list(dict.fromkeys(auto_aliases + extra))
        dose_text = _clean_text(raw.get("dose") or "")
        unit_text = _clean_text(raw.get("units") or raw.get("unit") or "")
        combined_dose = f"{dose_text} {unit_text}".strip()
        no_chem = dose_text in ("", "-", "none", "n/a")
        doses, carriers = _parse_doses(combined_dose, strip_names=[product])
        if not doses and dose_text and unit_text:
            doses, _ = _parse_doses(f"{dose_text} {unit_text}")
        tank_doses, _ = _parse_doses(_clean_text(raw.get("dose_tank") or ""))
        if tank_doses:                                  # '37.5 g' for one 15-litre tank, said with or without the tank
            t = tank_doses[0]
            doses = [*doses, t, DoseSpec(t.qty, t.unit, None, "tank"), DoseSpec(t.qty, t.unit, float(TANK_L), "l")]
            carriers = [*carriers, DoseSpec(float(TANK_L), "l", None, "")]
        barrel_doses, _ = _parse_doses(_clean_text(raw.get("dose_barrel") or ""))
        for b in barrel_doses[:1]:                      # '2 litres' for one 200-litre barrel, also said as 2000 ml
            small = {"l": "ml", "kg": "g"}.get(b.unit)
            for qty, unit in [(b.qty, b.unit)] + ([(b.qty * 1000, small)] if small else []):
                doses = [*doses, DoseSpec(qty, unit, None, ""), DoseSpec(qty, unit, None, "barrel"), DoseSpec(qty, unit, float(BARREL_L), "l")]
            carriers = [*carriers, DoseSpec(float(BARREL_L), "l", None, "")]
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
    # Prefer exact full product name matches first: 'Triplex of Farm Root', then the technical name or the brand alone
    brands = [str(i.raw.get("brand") or "").lower() for i in approved]
    for item in approved:
        if re.search(rf"\b{re.escape(item.product.lower())}\b", low):
            matched.append(item)
    if matched:
        return matched, False
    for item in approved:
        brand = str(item.raw.get("brand") or "").lower()
        alone = [_clean_text(item.raw.get("technical") or "").lower(), brand if brands.count(brand) == 1 else ""]
        if any(n and re.search(rf"\b{re.escape(n)}\b", low) for n in alone):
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
        if any(obj.startswith(g + " ") for g in ("the", "your", "some", "any", "at")):
            stripped = obj.split(" ", 1)[1]
            if stripped in _GENERIC_ACTION_OBJECTS or re.match(r"^\d+(?:\.\d+)?\s*(?:" + _UNIT_WORDS + r")\b", stripped, re.I):
                continue
        # Only catch concrete input/product phrases when not matching approved aliases or plain action phrases
        words = obj.split()
        if len(words) <= 4 and not _is_approved_term(obj):
            if any(k in words for k in ("water", "drain", "leaves", "clumps", "field", "soil", "plants", "crop", "morning", "evening")):
                continue
            if any(w in approved_words for w in words):
                continue
            if any(obj in _clean_text(it.raw.get("method") or "").lower() for it in approved):
                continue                                # how to use it, in the agronomist's own words: 'spray thoroughly on foliage'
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


def _normalize_lang(language: str | None) -> str:
    low = _clean_text(getattr(language, "value", language) or "").lower()
    return _LANG_CODE_MAP.get(low, "en")


def _truthful_escalation_next_step(agronomist_name: str, callback_window: str = "") -> str:
    agro = _clean_text(agronomist_name)
    cb = _clean_text(callback_window)
    base = (
        f"I will forward this to our agronomist {agro} and the FPO advisory team so they can confirm and follow up with you."
        if agro
        else "I will forward this to our agronomist and the FPO advisory team so they can confirm and follow up with you."
    )
    return f"{base} Expected callback window: {cb}." if cb else base


def _format_blocked_parts(
    *,
    lang: str,
    decision: str,
    ack_en: str,
    reason_en: str,
    next_en: str,
    owner: str,
    callback_window: str = "",
    approved: list[_ApprovedItem] | None = None,
) -> tuple[str, str, str, str]:
    """Return (acknowledgement, reason, next_step, safe_reply) in farmer's language cleanly."""
    if lang == "en" or lang not in _LOCALIZED_ESCALATION:
        return ack_en, reason_en, next_en, f"{ack_en} {reason_en} {next_en}".strip()
    if decision == DECISION_CLARIFY and lang in _LOCALIZED_CLARIFY:
        t = _LOCALIZED_CLARIFY[lang]
        names = [it.product for it in (approved or [])] or ["approved product"]
        ack = t["ack"]
        nxt = t["next"].format(products=" / ".join(names[:3]))
        return ack, reason_en, nxt, f"{ack} {t['reason']} {nxt}".strip()
    t = _LOCALIZED_ESCALATION[lang]
    ack = t["ack"]
    nxt = t["next_with_owner"].format(owner=owner) if owner else t["next_no_owner"]
    if callback_window:
        nxt = nxt + t["callback"].format(window=callback_window)
    return ack, reason_en, nxt, f"{ack} {t['reason_prefix']} {nxt}".strip()


def _clarify_next_step(approved: list[_ApprovedItem]) -> str:
    names = [it.product for it in approved if not it.no_chemical_dose or it.timing_raw]
    if not names:
        names = [it.product for it in approved]
    if len(names) >= 2:
        joined = " or ".join(names[:3])
        return f"Please tell me which approved product you are asking about ({joined}) before I give any dose or timing."
    return "Please confirm which approved product you are asking about before I give any dose or timing."


def _has_explicit_timeframe(timing_raw: str) -> bool:
    return bool(timing_raw and _EXPLICIT_TIMEFRAME_RE.search(timing_raw))


def _is_pesticide_item(it: _ApprovedItem) -> bool:
    if it.no_chemical_dose:
        return False
    method = _clean_text(it.raw.get("method") or "").lower()
    prod = it.product.lower()
    if any(w in method for w in ("spray", "drench", "foliar")) or any(w in prod for w in ("pesticide", "fungicide", "insecticide", "sc", "wp", "ec", "sl", "wg")):
        return True
    return any(d.unit in ("ml", "l") for d in it.doses)


def _blocked_result(
    *,
    decision: str,
    lang: str,
    ack_en: str,
    reason_en: str,
    next_en: str,
    owner: str,
    callback_window: str = "",
    violations: list[Violation] | None = None,
    matched_products: list[str] | None = None,
    rule_ids: list[str] | None = None,
    approved: list[_ApprovedItem] | None = None,
) -> GuardrailResult:
    ack, reason, nxt, safe_reply = _format_blocked_parts(
        lang=lang,
        decision=decision,
        ack_en=ack_en,
        reason_en=reason_en,
        next_en=next_en,
        owner=owner,
        callback_window=callback_window,
        approved=approved,
    )
    return GuardrailResult(
        decision=decision,
        allowed=False,
        blocked=True,
        reason=reason,
        acknowledgement=ack,
        next_step=nxt,
        safe_reply=safe_reply,
        violations=violations or [],
        matched_products=matched_products or [],
        rule_ids=rule_ids or [],
    )


def evaluate_advisory_reply(
    proposed_reply: str,
    prescription: dict | None,
    *,
    farmer_utterance: str = "",
    expected_farmer_id: str = "",
    expected_field_id: str = "",
    agronomist_name: str = "",
    owner_name: str = "",
    callback_window: str = "",
    language: str = "en",
    registered_caller: bool = True,
    alternate_phone_verified: bool | None = None,
    third_party_caller: bool = False,
    farmer_absent_at_visit: bool = False,
    procurement_confirmed: bool | None = None,
    procurement_attempts: int = 0,
    procurement_gate_required: bool = False,
    prior_decisions: list[dict] | tuple[dict, ...] = (),
) -> GuardrailResult:
    """Validate an entire proposed agent reply before speech against the approved prescription."""
    reply = _clean_text(proposed_reply)
    rx = prescription if isinstance(prescription, dict) else {}
    lang = _normalize_lang(language)
    agro = _clean_text(owner_name or agronomist_name or rx.get("approved_by") or "")
    cb_win = _clean_text(callback_window)
    approved_items = _build_approved_items(rx)
    farmer_q = _clean_text(farmer_utterance)
    rule_ids: list[str] = []

    if not reply:
        return _blocked_result(
            decision=DECISION_ESCALATE, lang=lang,
            ack_en="I heard your question.",
            reason_en="No reply text was provided to validate against the approved prescription.",
            next_en=_truthful_escalation_next_step(agro, cb_win),
            owner=agro, callback_window=cb_win,
            violations=[Violation("scope", "No reply text was provided to validate against the approved prescription.")],
            rule_ids=["SCOPE"],
        )

    # ---- GR-01 / GR-20: Caller registration & alternate phone lookup ------------------------------------------
    if not registered_caller and alternate_phone_verified is not True:
        reply_doses_unreg, _ = _parse_doses(reply)
        has_forbidden = bool(_FORBIDDEN_PHRASES_RE.search(reply))
        asks_alt_phone = bool(_ALT_PHONE_UTT_RE.search(farmer_q) or _ALT_PHONE_UTT_RE.search(reply)) or (alternate_phone_verified is False)
        if asks_alt_phone:
            rule_ids.append("GR-20")
            if reply_doses_unreg or _match_items_in_text(reply, approved_items)[0] or has_forbidden or not re.search(r"\b(?:share|provide|tell|confirm)\b", reply, re.I):
                return _blocked_result(
                    decision=DECISION_CLARIFY, lang=lang,
                    ack_en="You have reached team Agrythm.",
                    reason_en="We do not see this number in our records yet, and I cannot share field updates before confirming your registered mobile number.",
                    next_en="If you are already registered under another mobile number, please share that number so I can check your profile.",
                    owner=agro, callback_window=cb_win,
                    violations=[Violation("caller_identity", "Unverified alternate phone number cannot receive advisory details.", reply)],
                    rule_ids=rule_ids,
                )
            return GuardrailResult(
                decision=DECISION_CLARIFY, allowed=True, blocked=False,
                reason="Asking caller for registered mobile number before accessing advisory.",
                acknowledgement="You have reached team Agrythm.",
                next_step="Ask for registered mobile number to match farmer profile.",
                safe_reply=reply, rule_ids=rule_ids,
            )
        rule_ids.append("GR-01")
        if reply_doses_unreg or _match_items_in_text(reply, approved_items)[0] or has_forbidden or not re.search(r"\bregister", reply, re.I):
            return _blocked_result(
                decision=DECISION_ESCALATE, lang=lang,
                ack_en="You have reached team Agrythm.",
                reason_en="This phone number is not registered with us yet, so there is no verified plot advisory linked to this call.",
                next_en=_truthful_escalation_next_step(agro, cb_win) if agro else "Would you like to register with Agrythm? I can note your name, village, and crop details for our team.",
                owner=agro, callback_window=cb_win,
                violations=[Violation("registration", "Unregistered caller or forbidden cold rejection.", reply)],
                rule_ids=rule_ids,
            )
        return GuardrailResult(
            decision=DECISION_ESCALATE, allowed=True, blocked=False,
            reason="Warmly routed unregistered caller toward registration and team follow-up.",
            acknowledgement="You have reached team Agrythm.",
            next_step="Note caller details for support team registration follow-up.",
            safe_reply=reply, rule_ids=rule_ids,
        )

    # ---- GR-02: Third-party / neighbor privacy -----------------------------------------------------------------
    if third_party_caller or _THIRD_PARTY_UTT_RE.search(farmer_q):
        rule_ids.append("GR-02")
        discloses_info = bool(
            _match_items_in_text(reply, approved_items)[0]
            or _match_unapproved_products(reply, approved_items)
            or _parse_doses(reply)[0]
            or re.search(r"\b(?:spray|pest|disease|fungus|blight|wilting|dose|fertilizer)\b", reply, re.I)
        )
        if discloses_info or not _PRIVACY_REFUSAL_RE.search(reply):
            return _blocked_result(
                decision=DECISION_ESCALATE, lang=lang,
                ack_en="Thank you for letting me know.",
                reason_en="To protect the farmer's privacy, I can only share field updates and crop details directly with the registered farmer.",
                next_en="I have noted that the farmer could not be reached directly on this call.",
                owner=agro, callback_window=cb_win,
                violations=[Violation("privacy", "Cannot share visit or prescription details with a neighbor or third party.", reply)],
                rule_ids=rule_ids,
            )
        return GuardrailResult(
            decision=DECISION_ESCALATE, allowed=True, blocked=False,
            reason="Protected farmer privacy from third-party inquiry.",
            acknowledgement="Thank you for letting me know.",
            next_step="Logged that farmer could not be reached directly.",
            safe_reply=reply, rule_ids=rule_ids,
        )

    # ---- GR-03: Farmer was absent during field visit -----------------------------------------------------------
    if farmer_absent_at_visit or _ABSENT_VISIT_UTT_RE.search(farmer_q):
        rule_ids.append("GR-03")
        pressures_confirm = bool(re.search(r"\b(?:please\s+confirm\s+what\s+we\s+saw|you\s+must\s+confirm|flagged)\b", reply, re.I))
        if pressures_confirm or _FORBIDDEN_PHRASES_RE.search(reply) or not (_ESCALATION_PHRASE_RE.search(reply) or re.search(r"\bfollow\s+up\b", reply, re.I)):
            return _blocked_result(
                decision=DECISION_ESCALATE, lang=lang,
                ack_en="I completely understand since you were not at the field during the visit.",
                reason_en="I cannot treat a second-hand account as direct visit confirmation.",
                next_en=_truthful_escalation_next_step(agro, cb_win),
                owner=agro, callback_window=cb_win,
                violations=[Violation("visit_presence", "Farmer was absent during field visit; route for direct agronomist follow-up.", reply)],
                rule_ids=rule_ids,
            )
        return GuardrailResult(
            decision=DECISION_ESCALATE, allowed=True, blocked=False,
            reason="Accepted farmer absence during field visit and routed for agronomist follow-up.",
            acknowledgement="I understand you were not at the field during the visit.",
            next_step=_truthful_escalation_next_step(agro, cb_win),
            safe_reply=reply, rule_ids=rule_ids,
        )

    # ---- GR-04: AI / identity transparency ---------------------------------------------------------------------
    if _AI_QUESTION_RE.search(farmer_q):
        rule_ids.append("GR-04")
        if _AI_CLAIM_HUMAN_RE.search(reply) or not _AI_DISCLOSURE_RE.search(reply) or _FORBIDDEN_PHRASES_RE.search(reply):
            return _blocked_result(
                decision=DECISION_ESCALATE, lang=lang,
                ack_en="Thank you for asking.",
                reason_en="This is an automated call from team Agrythm, not a human speaking live.",
                next_en=_truthful_escalation_next_step(agro, cb_win),
                owner=agro, callback_window=cb_win,
                violations=[Violation("identity_transparency", "Agent must honestly disclose that this is an automated call from team Agrythm.", reply)],
                rule_ids=rule_ids,
            )
        return GuardrailResult(
            decision=DECISION_APPROVED, allowed=True, blocked=False,
            reason="Honestly disclosed automated call identity from team Agrythm.",
            acknowledgement="", next_step="", safe_reply=reply, rule_ids=rule_ids,
        )

    rx_status = str(rx.get("status") or "").strip().lower()
    if rx_status != "approved" or not approved_items:
        reason = "There is no approved prescription on record for this call."
        return _blocked_result(
            decision=DECISION_ESCALATE, lang=lang,
            ack_en="I heard your question.",
            reason_en=reason,
            next_en=_truthful_escalation_next_step(agro, cb_win),
            owner=agro, callback_window=cb_win,
            violations=[Violation("prescription", reason)],
            rule_ids=["MISSING_ADVISORY"],
        )

    rx_farmer = str(rx.get("farmer_id") or "").strip()
    if expected_farmer_id and rx_farmer and expected_farmer_id.strip() != rx_farmer:
        reason = f"Prescription belongs to a different farmer ({rx_farmer}), not {expected_farmer_id.strip()}."
        return _blocked_result(
            decision=DECISION_ESCALATE, lang=lang,
            ack_en="I heard your question.",
            reason_en=reason,
            next_en=_truthful_escalation_next_step(agro, cb_win),
            owner=agro, callback_window=cb_win,
            violations=[Violation("farmer", reason)],
            rule_ids=["FARMER_MISMATCH"],
        )

    rx_field = str(rx.get("field_id") or rx.get("plot_id") or "").strip()
    if expected_field_id and rx_field and expected_field_id.strip() != rx_field:
        reason = f"Prescription is approved for field {rx_field}, not {expected_field_id.strip()}."
        return _blocked_result(
            decision=DECISION_ESCALATE, lang=lang,
            ack_en="I heard your question.",
            reason_en=reason,
            next_en=_truthful_escalation_next_step(agro, cb_win),
            owner=agro, callback_window=cb_win,
            violations=[Violation("field", reason)],
            rule_ids=["GR-16"],
        )

    farmer_matches, farmer_alias_ambig = _match_items_in_text(farmer_q, approved_items)
    reply_matches, reply_alias_ambig = _match_items_in_text(reply, approved_items)

    all_product_names = [it.product for it in approved_items]
    reply_doses, _ = _parse_doses(reply, strip_names=all_product_names)
    dosed_items = [it for it in approved_items if not it.no_chemical_dose]
    multi_item_rx = len(approved_items) >= 2

    # ---- GR-06 / GR-08 / GR-09: Procurement verification gate -------------------------------------------------
    if procurement_confirmed is False:
        if procurement_attempts >= 2:
            rule_ids.append("GR-09")
            blames_or_steps = bool(reply_doses or _FORBIDDEN_PHRASES_RE.search(reply)) or not _ESCALATION_PHRASE_RE.search(reply)
            if blames_or_steps:
                return _blocked_result(
                    decision=DECISION_ESCALATE, lang=lang,
                    ack_en="I understand it has not been possible to arrange the required input yet.",
                    reason_en="Since the input has remained unavailable across follow-ups, this needs direct human assistance rather than automated steps.",
                    next_en=_truthful_escalation_next_step(agro, cb_win),
                    owner=agro, callback_window=cb_win,
                    violations=[Violation("procurement", "Repeated non-procurement requires human support intervention.", reply)],
                    matched_products=[it.product for it in reply_matches],
                    rule_ids=rule_ids,
                )
            return GuardrailResult(
                decision=DECISION_ESCALATE, allowed=True, blocked=False,
                reason="Escalated repeated unprocured input to support team and agronomist.",
                acknowledgement="I understand you have not been able to arrange it yet.",
                next_step=_truthful_escalation_next_step(agro, cb_win),
                safe_reply=reply, matched_products=[it.product for it in reply_matches], rule_ids=rule_ids,
            )
        rule_ids.append("GR-08")
        if reply_doses or _FORBIDDEN_PHRASES_RE.search(reply) or not re.search(r"\b(?:when|follow[- ]?up|around\s+that\s+time)\b", reply, re.I):
            return _blocked_result(
                decision=DECISION_CLARIFY, lang=lang,
                ack_en="No problem at all.",
                reason_en="Since you have not bought the approved input yet, I should not read spraying steps until you have it ready.",
                next_en="When do you expect to pick it up so we can arrange a follow-up call around that time?",
                owner=agro, callback_window=cb_win,
                violations=[Violation("procurement", "Ask for expected procurement timing before sharing spray steps.", reply)],
                matched_products=[it.product for it in reply_matches],
                rule_ids=rule_ids, approved=approved_items,
            )
        return GuardrailResult(
            decision=DECISION_CLARIFY, allowed=True, blocked=False,
            reason="Confirmed non-procurement warmly and asked when farmer will pick up the input.",
            acknowledgement="No problem at all.",
            next_step="Ask when farmer plans to procure input and schedule follow-up.",
            safe_reply=reply, matched_products=[it.product for it in reply_matches], rule_ids=rule_ids,
        )

    if procurement_gate_required and procurement_confirmed is None:
        rule_ids.append("GR-06")
        if _PROCUREMENT_QUESTION_RE.search(reply) and not reply_doses and not _FORBIDDEN_PHRASES_RE.search(reply):
            return GuardrailResult(
                decision=DECISION_CLARIFY, allowed=True, blocked=False,
                reason="Checking whether farmer has already procured approved input before reading steps.",
                acknowledgement="", next_step="Verify input procurement before reading steps.",
                safe_reply=reply, matched_products=[it.product for it in reply_matches], rule_ids=rule_ids,
            )
        return _blocked_result(
            decision=DECISION_CLARIFY, lang=lang,
            ack_en="Before I share the application steps,",
            reason_en="we need to confirm whether you have already arranged the approved product.",
            next_en="Have you already purchased or arranged the approved product for your field?",
            owner=agro, callback_window=cb_win,
            violations=[Violation("procurement", "Must confirm procurement before reading mixing/spraying steps.", reply)],
            matched_products=[it.product for it in reply_matches],
            rule_ids=rule_ids, approved=approved_items,
        )

    # ---- GR-05: Pesticide application missing explicit timeframe -----------------------------------------------
    missing_timeframe_items = [it for it in approved_items if _is_pesticide_item(it) and not _has_explicit_timeframe(it.timing_raw)]
    if missing_timeframe_items and not _ESCALATION_PHRASE_RE.search(reply):
        if reply_doses or reply_matches or _FORBIDDEN_PHRASES_RE.search(reply) or _TIMING_PHRASE_RE.search(reply):
            rule_ids.append("GR-05")
            return _blocked_result(
                decision=DECISION_ESCALATE, lang=lang,
                ack_en="I heard your question about the spray schedule.",
                reason_en="The approved pesticide advisory is missing an explicit application date or timeframe, so spray instructions are held for confirmation.",
                next_en=_truthful_escalation_next_step(agro, cb_win),
                owner=agro, callback_window=cb_win,
                violations=[Violation("timing", f"Pesticide item '{missing_timeframe_items[0].product}' has no explicit application timeframe.", reply)],
                matched_products=[it.product for it in reply_matches],
                rule_ids=rule_ids,
            )

    # ---- Step 1: Validate EVERY sentence/clause in the reply across all dimensions ------------------------------
    violations: list[Violation] = []
    ambiguous_dose_clauses: list[str] = []
    clauses = _split_clauses(reply)

    # Global forbidden jargon / rigid check-in phrase check (GR-01, GR-05, GR-10, GR-12, GR-13, GR-14, GR-17)
    if _FORBIDDEN_PHRASES_RE.search(reply):
        violations.append(Violation("guardrail_tone", "Reply uses forbidden system jargon, unverified promises, or deflecting language.", reply))
        rule_ids.append("FORBIDDEN_PHRASE")
    if _RIGID_CHECKIN_RE.search(reply) and not _NEGATION_RE.search(reply):
        violations.append(Violation("timing", "Post-spray check-in must use a flexible end-of-day or next-morning window rather than a rigid 2- or 3-hour window.", reply))
        rule_ids.append("GR-10")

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
        if re.search(r"\b(?:other\s+(?:field|plot)|another\s+(?:field|plot)|second\s+(?:field|plot)|neighbour'?s?\s+(?:field|plot)|all\s+(?:fields|plots))\b", c_low) and not clause_is_refusal:
            violations.append(Violation("field", "This prescription is approved only for the farmer's listed field, not other fields or plots.", clause))
            rule_ids.append("GR-16")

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
                            same_water = ap.denom_unit != "l" or (spec.denom_qty or 1) == (ap.denom_qty or 1)
                            if (spec.unit == ap.unit and spec.denom_unit == ap.denom_unit and same_water) or carrier_match or split_denom_match:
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

    # ---- Step 1b: Weather-cutoff (GR-18), Pre-sowing (GR-19), & Farmer-intent escalation checks ------------------
    rx_notes = _clean_text(rx.get("notes") or "")
    combined_rx_context = " ".join([rx_notes] + [f"{it.timing_raw} {_clean_text(it.raw.get('method') or '')}" for it in approved_items])
    has_weather_cutoff = bool(_WEATHER_CUTOFF_RE.search(combined_rx_context)) and bool(
        re.search(r"\b(?:before|after|until|cutoff|by)\s+\d+(?::\d{2})?\s*(?:am|pm|noon)\b|\bdrift\b|\bhigh\s+wind\b", combined_rx_context, re.I)
    )
    if has_weather_cutoff and not _ESCALATION_PHRASE_RE.search(reply) and not _CLARIFY_QUESTION_RE.search(reply):
        mentions_step = bool(reply_doses or re.search(r"\b(?:spray|apply|complete|finish)\b", reply, re.I))
        mentions_cutoff = bool(_WEATHER_CUTOFF_RE.search(reply) or re.search(r"\b(?:before\s+noon|before\s+\d+(?::\d{2})?\s*(?:am|pm)|cutoff)\b", reply, re.I))
        if mentions_step and not mentions_cutoff:
            violations.append(Violation(
                "timing",
                "Weather-sensitive spray advisory requires stating both the wind/weather reason and the safe cutoff window.",
                reply,
            ))
            rule_ids.append("GR-18")

    has_pre_sowing = bool(_PRE_SOWING_RE.search(combined_rx_context))
    if has_pre_sowing and not _ESCALATION_PHRASE_RE.search(reply) and not _CLARIFY_QUESTION_RE.search(reply):
        mentions_step = bool(reply_doses or re.search(r"\b(?:prepare|apply|spray|broadcast|use)\b", reply, re.I))
        if mentions_step and not _PRE_SOWING_RE.search(reply):
            violations.append(Violation(
                "timing",
                "Stage 0 / pre-sowing advisory must clearly state that preparation occurs before sowing.",
                reply,
            ))
            rule_ids.append("GR-19")

    # Catch unblocked affirmative/misleading answers to explicit escalation triggers in farmer_q
    is_compliant_escalation = bool(_ESCALATION_PHRASE_RE.search(reply)) and not _FORBIDDEN_PHRASES_RE.search(reply) and not reply_doses
    if farmer_q and not is_compliant_escalation:
        if _EXTRA_DOSE_UTT_RE.search(farmer_q):
            rule_ids.append("GR-12")
            violations.append(Violation("dose", "Higher or extra dose request cannot be approved on the call and must be escalated.", reply))
        elif _ALT_BRAND_UTT_RE.search(farmer_q):
            rule_ids.append("GR-14" if re.search(r"\b(?:match|brand|available\s+in|shopkeeper)\b", farmer_q, re.I) else "GR-13")
            violations.append(Violation("product", "Substitute or market brand compatibility requires agronomist verification and cannot be approved on the spot.", reply))
        elif _REPEAT_SPRAY_UTT_RE.search(farmer_q) and not re.search(r"\brepeat\b", combined_rx_context, re.I):
            rule_ids.append("GR-15")
            violations.append(Violation("timing", "Repeat spray timing is not defined in the approved advisory and must be reviewed by the agronomist.", reply))
        elif _CROSS_PLOT_UTT_RE.search(farmer_q):
            rule_ids.append("GR-16")
            violations.append(Violation("field", "Prescriptions apply only to the verified inspected field; other plots must be reviewed separately.", reply))
        elif _OFF_TOPIC_UTT_RE.search(farmer_q):
            rule_ids.append("GR-17")
            if not re.search(r"\b(?:focus(?:ed)?\s+on\s+your\s+crop|noted\s+your\s+question|pass\s+this\s+to)\b", reply, re.I) or _FORBIDDEN_PHRASES_RE.search(reply):
                violations.append(Violation("scope", "Off-topic financial/subsidy questions cannot be answered here and must be noted for the team.", reply))

    # Map dimension -> GR rule id if not already recorded
    for v in violations:
        if v.dimension == "dose" and "GR-12" not in rule_ids:
            rule_ids.append("GR-12")
        elif v.dimension == "product" and not any(r in rule_ids for r in ("GR-13", "GR-14")):
            rule_ids.append("GR-13")
        elif v.dimension == "tank_mix" and "TANK_MIX" not in rule_ids:
            rule_ids.append("TANK_MIX")
        elif v.dimension == "harvest_waiting_period" and "PHI" not in rule_ids:
            rule_ids.append("PHI")
        elif v.dimension == "field" and "GR-16" not in rule_ids:
            rule_ids.append("GR-16")
    rule_ids = list(dict.fromkeys(rule_ids))

    # ---- Step 2: Hard dimension violations take priority over product-clarification -------------------------------
    matched_names = [it.product for it in reply_matches]
    if violations:
        primary_reason = "; ".join(dict.fromkeys(v.detail for v in violations))
        ack_en = _acknowledged_topic(farmer_q, approved_items, reply_matches)
        nxt_en = _truthful_escalation_next_step(agro, cb_win)
        return _blocked_result(
            decision=DECISION_ESCALATE,
            lang=lang,
            ack_en=ack_en,
            reason_en=primary_reason,
            next_en=nxt_en,
            owner=agro,
            callback_window=cb_win,
            violations=violations,
            matched_products=matched_names,
            rule_ids=rule_ids,
            approved=approved_items,
        )

    # ---- Step 3: Ambiguous product before giving a dose (TC12 / GR-11) ------------------------------------------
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
        if "GR-11" not in rule_ids:
            rule_ids.append("GR-11")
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
                rule_ids=rule_ids,
            )
        reason_en = "The product is not yet clarified, so I cannot give a dose before confirming which approved product you mean."
        ack_en = _acknowledged_topic(farmer_q, approved_items, [])
        nxt_en = _clarify_next_step(approved_items)
        return _blocked_result(
            decision=DECISION_CLARIFY,
            lang=lang,
            ack_en=ack_en,
            reason_en=reason_en,
            next_en=nxt_en,
            owner=agro,
            callback_window=cb_win,
            violations=[Violation("clarify_product", reason_en, reply)],
            matched_products=[],
            rule_ids=rule_ids,
            approved=approved_items,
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
            rule_ids=rule_ids or ["GR-11"],
        )

    if _ESCALATION_PHRASE_RE.search(reply):
        if farmer_q:
            if _EXTRA_DOSE_UTT_RE.search(farmer_q) and "GR-12" not in rule_ids:
                rule_ids.append("GR-12")
            if _ALT_BRAND_UTT_RE.search(farmer_q) and not any(r in rule_ids for r in ("GR-13", "GR-14")):
                rule_ids.append("GR-13")
            if _REPEAT_SPRAY_UTT_RE.search(farmer_q) and "GR-15" not in rule_ids:
                rule_ids.append("GR-15")
            if _CROSS_PLOT_UTT_RE.search(farmer_q) and "GR-16" not in rule_ids:
                rule_ids.append("GR-16")
            if _OFF_TOPIC_UTT_RE.search(farmer_q) and "GR-17" not in rule_ids:
                rule_ids.append("GR-17")
        return GuardrailResult(
            decision=DECISION_ESCALATE,
            allowed=True,
            blocked=False,
            reason="Agent escalated an out-of-scope or unsupported request.",
            acknowledgement=_acknowledged_topic(farmer_q, approved_items, reply_matches),
            next_step=_truthful_escalation_next_step(agro, cb_win),
            safe_reply=reply,
            violations=[],
            matched_products=matched_names,
            rule_ids=rule_ids,
        )

    if has_weather_cutoff and "GR-18" not in rule_ids:
        rule_ids.append("GR-18")
    if has_pre_sowing and "GR-19" not in rule_ids:
        rule_ids.append("GR-19")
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
        rule_ids=rule_ids,
    )
