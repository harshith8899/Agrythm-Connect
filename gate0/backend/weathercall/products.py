"""The products of an advisory (team meeting, 21 Dec 2026): technical name, brand, dose, how to use it. The dose is also given
for one 200-litre barrel and one 15-litre tank, and products that go in the same tank are named in the order they go in."""
from __future__ import annotations

import re
from datetime import date, datetime

TANK_L = 15
BARREL_L = 200
_LITRE = r"(?:litres?|liters?|ltrs?|lts?|l)\b"
_AMOUNT = re.compile(r"\s*(\d+(?:\.\d+)?)\s*(kg|grams?|gms?|gm|g|ml|" + _LITRE + r")\b", re.I)
_WATER = re.compile(r"(?:per|/|in|of)\s*(?:an?\s+|one\s+)?(\d+(?:\.\d+)?)?[\s-]*" + _LITRE, re.I)


def product_name(item: dict) -> str:
    """What the farmer hears: 'Farm Root Triplex', the brand (the company), then the technical name, as on the calls of 21 Dec
    2026 ("Triplex of Farm Root" was not good to hear: user, 24 Dec 2026). One of them when only one is written. Never translated."""
    technical, brand = (str((item or {}).get(k) or "").strip() for k in ("technical", "product"))
    return f"{brand} {technical}" if technical and brand and not technical.lower().startswith(brand.lower()) else technical or brand


def called(item: dict, lang: str = "en") -> str:
    """What the farmer hears for this product (user, 26 Dec 2026: the short name on the packet, not the technical name): the name for
    his language from the product list ("say"), else the packet name, else the full name when the list has none yet."""
    say = (item or {}).get("say")
    return str((say.get(lang) if isinstance(say, dict) else "") or (item or {}).get("packet") or "").strip() or product_name(item)


def tidy_name(name: str) -> str:
    """Without signs a voice cannot say: 'Zinc EDTA 12% + Boron' -> 'Zinc EDTA 12 percent and Boron'."""
    return " ".join(re.sub(r"\s*[+&]\s*", " and ", re.sub(r"\s*%", " percent ", name)).split()).replace(" ,", ",").replace(";", " ")


FULL_NAMES = "Only when he asks for the technical name: "


def full_names(items: list) -> str:
    """'Only when he asks for the technical name: Decide is Dhanuka Etofenprox + Diafenthurion.', '' without packet names."""
    known = [f"{i['packet']} is {product_name(i)}" for i in items or [] if isinstance(i, dict) and i.get("packet") and i["packet"] != product_name(i)]
    return FULL_NAMES + "; ".join(dict.fromkeys(known)) + "." if known else ""


def with_full_names(text: str, items: list) -> str:
    """The written message: the packet name as it is printed, and the first time the full name after it."""
    names = {}
    for i in items or []:
        if isinstance(i, dict) and i.get("packet") and i["packet"] != product_name(i):
            for n in (i["packet"], *(i.get("say") or {}).values()):
                names.setdefault(" ".join(str(n).split()), i)
                names.setdefault(tidy_name(str(n)), i)      # as the script has it
    names.pop("", None)
    if not names:
        return text
    seen = set()

    def put(m):
        i = names[m[0]]
        first = i["packet"] not in seen
        seen.add(i["packet"])
        return f"{i['packet']} ({product_name(i)})" if first else i["packet"]
    return re.sub(r"(?<!\w)(?:" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")(?!\w)", put, text)


def _dose_for(dose: str, litres: int) -> tuple[float, str, float] | None:
    """(amount, unit, the water it was written for), or None when the text does not say how much water one amount is for (a barrel
    with no size, a range): never guessed."""
    text = str(dose or "")
    m = _AMOUNT.match(text)
    if not m:
        return None
    rest = text[m.end():]
    waters = _WATER.findall(rest)
    other = re.sub(_WATER, " ", rest)
    if len(waters) != 1 or re.match(r"\s*(?:-|to\b|or\b)", rest, re.I) or re.search(r"\d", other):
        return None
    water = float(waters[0] or 1)
    amount = round(float(m.group(1)) * litres / water, 2) if water > 0 else 0
    return (amount, m.group(2), water) if 0 < amount < 100000 else None


def tank_dose(dose: str) -> str:
    """The same dose for one 15-litre tank: '2.5 g per litre' -> '37.5 g', '200 ml per acre in 200 litres of water' -> '15 ml'."""
    got = _dose_for(dose, TANK_L)
    return f"{got[0]:g} {got[1]}" if got else ""


def barrel_dose(dose: str) -> str:
    """The same dose for one 200-litre barrel: '10 ml per litre' -> '2 litres', '0.25 ml per litre' -> '50 ml'. '' when it is
    already written for a barrel."""
    got = _dose_for(dose, BARREL_L)
    if not got or got[2] == BARREL_L:
        return ""
    amount, unit, _ = got
    big = {"m": "litre", "g": "kg"}.get(unit[0].lower()) if unit.lower() not in ("kg",) else None
    if big and amount >= 1000:
        amount, unit = round(amount / 1000, 3), big if big == "kg" or amount == 1000 else "litres"
    return f"{amount:g} {unit}"


def tanks(items: list) -> list[list[dict]]:
    """The products that go into one tank together, each group in mixing order. Only groups of two or more."""
    groups: list[list[dict]] = []
    for i in items or []:
        if not isinstance(i, dict) or not str(i.get("product") or "").strip():
            continue
        if i.get("same_tank") is True and groups:
            groups[-1].append(i)
        else:
            groups.append([i])
    return [g for g in groups if len(g) > 1]


# said for a product whose dose is not in the sheet, when the admin calls anyway: never a made-up amount (user, 24 Dec 2026)
DOSE_LATER = "the agronomist will tell you the dose"


def missing_doses(items: list) -> list[str]:
    """The products with no dose written. A step that has none, such as 'Remove affected clumps', says '-'."""
    return [product_name(i) for i in items or [] if isinstance(i, dict) and not str(i.get("dose") or "").strip()]


def one_paragraph(text: str) -> str:
    """The same words without line breaks: the phone voice is silent at each one (user, 23 Dec 2026: no gap after each point).
    A line without an end mark gets a full stop, so two points do not run together."""
    lines = [" ".join(x.split()) for x in str(text or "").splitlines() if x.strip()]
    return " ".join(x if x[-1] in ".!?:;,।॥" or n == len(lines) else x + "." for n, x in enumerate(lines, 1))


def spoken_steps(text: str) -> list[str]:
    """'1. A; 2 g. 2. B; 3 ml. Mixing order: ... Also: ...' as separate lines. A year ("2026.") is not a step's number."""
    return [x.strip() for x in re.split(r"\n|(?:^|(?<=\s))(?=\d{1,2}\.\s)|(?=\bFor all of them:)|(?=\bMixing order:)|(?=\bAlso:)|(?=\bOnly when he asks about a tank:)", str(text or "")) if x.strip()]


RECOMMENDED = "Recommended products: "      # the agent's text starts with this on a recommendation call (version 48)
SCRIPT = "Script: "                         # then the words that were approved, said as they are (version 49)
TANK_DOSES = "Only when he asks about a tank: "
_ON_DAY = re.compile(r"on (\d{1,2} [A-Z][a-z]+ \d{4})")


def day_of(now_text: str) -> date | None:
    """The day in 'Thursday, 5 November 2026, 09:05 AM' (script.format_now)."""
    m = re.search(r"\d{1,2} [A-Z][a-z]+ \d{4}", str(now_text or ""))
    return datetime.strptime(m[0], "%d %B %Y").date() if m else None


def _is_over(bit: str, today) -> bool:
    """'on 23 December 2026', when that is today or before: he is asked when he will do it, the day helps nobody any more."""
    m = _ON_DAY.fullmatch(bit.strip())
    try:
        return bool(m and today) and datetime.strptime(m[1], "%d %B %Y").date() <= today
    except ValueError:
        return False


def for_call(text: str, today=None, tank: bool = True) -> str:
    """The approved products as the call says them: nothing is said twice (real call, 23 Dec 2026: 3 minutes for a few products).
    How and when, when they are the same for every product, are said once after the last one. The doses for a 15-litre tank go
    to the end, for when he asks (tank False: left out). No product, dose or unit is changed."""
    lines = spoken_steps(text)
    steps = [x for x in lines if re.match(r"\d{1,2}\.\s", x)]
    if not steps:
        return str(text or "")
    rest = [x for x in lines if x not in steps]
    is_tank = lambda b: b.endswith(f" per {TANK_L} litre tank")      # noqa: E731
    bits, tanks_said = [], []
    for st in steps:
        cut = [b.strip() for b in st.rstrip(".").split(";")]
        tanks_said += [f"{re.sub(r'^\d+[.] +', '', cut[0])}: {b}" for b in cut[1:] if is_tank(b)]
        bits.append([b for b in cut if not is_tank(b) and not _is_over(b, today)])
    same: list[str] = []
    # a dose is never moved: it starts with a number, or has "per" in it ("as per the advised schedule")
    while (len(bits) > 1 and min(map(len, bits)) > 2 and len({b[-1] for b in bits}) == 1
           and " per " not in bits[0][-1] and not bits[0][-1][:1].isdigit()):
        same.insert(0, bits[0][-1])
        bits = [b[:-1] for b in bits]
    out = ["; ".join(b) + "." for b in bits]
    if same:
        out.append("For all of them: " + "; ".join(same) + ".")
    out += [x if x.endswith((".", "!", "?")) else x + "." for x in rest]
    if tanks_said and tank:
        out.append(TANK_DOSES + "; ".join(tanks_said) + ".")
    return " ".join(out)
