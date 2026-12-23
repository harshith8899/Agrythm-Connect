"""The products of an advisory (team meeting, 21 Dec 2026): technical name, brand, dose, how to use it. The dose is also given
for one 200-litre barrel and one 15-litre tank, and products that go in the same tank are named in the order they go in."""
from __future__ import annotations

import re

TANK_L = 15
BARREL_L = 200
_LITRE = r"(?:litres?|liters?|ltrs?|lts?|l)\b"
_AMOUNT = re.compile(r"\s*(\d+(?:\.\d+)?)\s*(kg|grams?|gms?|gm|g|ml|" + _LITRE + r")\b", re.I)
_WATER = re.compile(r"(?:per|/|in|of)\s*(?:an?\s+|one\s+)?(\d+(?:\.\d+)?)?[\s-]*" + _LITRE, re.I)


def product_name(item: dict) -> str:
    """What the farmer hears: 'Triplex of Farm Root', the technical name first, then the brand (the company). One of them when
    only one is written. Never translated."""
    technical, brand = (str((item or {}).get(k) or "").strip() for k in ("technical", "product"))
    return f"{technical} of {brand}" if technical and brand else technical or brand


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


def missing_doses(items: list) -> list[str]:
    """The products with no dose written. A step that has none, such as 'Remove affected clumps', says '-'."""
    return [product_name(i) for i in items or [] if isinstance(i, dict) and not str(i.get("dose") or "").strip()]


def spoken_steps(text: str) -> list[str]:
    """'1. A; 2 g. 2. B; 3 ml. Mixing order: ... Also: ...' as separate lines."""
    return [x.strip() for x in re.split(r"\n|(?:^|(?<=\s))(?=\d+\.\s)|(?=\bMixing order:)|(?=\bAlso:)", str(text or "")) if x.strip()]
