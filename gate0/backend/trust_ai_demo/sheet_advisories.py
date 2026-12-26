"""The product advisories in the agronomist's Google Sheet (user, 23 Dec 2026). Each plot's tab has a table per advisory: Application
Method, Brand, Technical, Dosage. The newest one of each plot is read and checked here; the MCP makes a draft of it, and nobody is
called before a person approves that draft.

Only the names, the dose, the method and the advised date are read. Quantities and prices never are.
The call is made from the table (team meeting, 21 Dec 2026). The agronomist's ready script, in the note of "Farmer-call script", is
only compared with it: a dose that differs stops the draft, because one of the two is wrong and only he knows which.
"""
from __future__ import annotations

import re
from datetime import date

from sheet_import import _txt, open_book, read_workbook
from sheet_notes import _PHONE, _day, _kind, product_tables
from weathercall.adapters.trust_ai_http import _normalize_prescription_items
from weathercall.advisory_guardrail import _build_approved_items, _match_items_in_text, _parse_doses
from weathercall.products import barrel_dose, product_name

_UNITS = {"gm": "g", "gms": "g", "gram": "g", "grams": "g", "g": "g", "kg": "kg", "kgs": "kg", "ml": "ml", "l": "litre", "lt": "litre",
          "ltr": "litre", "ltrs": "litre", "litre": "litre", "litres": "litre", "liter": "litre", "liters": "litre", "lts": "litre"}
_DOSE = re.compile(r"(\d+(?:\.\d+)?)\s*([a-z]+)\.?\s*(?:/|per)\s*([a-z]+)\.?", re.I)
_TWICE = re.compile(r"(.+?)\s*\((\d+(?:\.\d+)?)\s*([a-z]+)\.?\s*(?:/|per)\s*200\s*(?:l|lts?|ltrs?|lit(?:re|er)s?)\.?\)", re.I)
_INDIC = re.compile(r"[\u0900-\u097F\u0C00-\u0C7F\u0C80-\u0CFF]")


# an amount of a product in a script: 10 ml, 500 g, and as written in Telugu, Kannada and Hindi
_AMOUNT = re.compile(r"\d\s*(?:(?:ml|gms?|grams?|g|kgs?|litres?|liters?|ltrs?|l)\b|మి\.?\s*లీ|మిల్లీ|గ్రా|కిలో|కేజీ|లీట|ಮಿ\.?\s*ಲೀ|ಮಿಲಿ|ಗ್ರಾ|ಕೆಜಿ|ಕಿಲೋ|ಲೀಟ|मि\.?\s*ली|मिली|ग्राम|किलो|लीटर)", re.I)


def has_amounts(text: str) -> bool:
    """A script that tells amounts is a product script; without them it is about the visit (the real sheet, 23 Dec 2026: all of them)."""
    return bool(_AMOUNT.search(str(text or "")))


def tidy_dose(v) -> str:
    """As it is read out: '10ml / ltr' -> '10 ml per litre', '2kgs / acre' -> '2 kg per acre'. Anything else stays as typed.
    '0.25 ml/L (50 ml/200 L)' is one dose written twice: said once, when both agree."""
    text = _txt(v)
    if (two := _TWICE.fullmatch(text)):
        one = tidy_dose(two[1])
        barrel = re.fullmatch(r"([\d.]+) (\w+)", barrel_dose(one))
        big = {"kg": ("g", 1000), "litre": ("ml", 1000), "litres": ("ml", 1000)}
        same = lambda n, u: (round(float(n) * big.get(u, (u, 1))[1], 3), big.get(u, (u, 1))[0])      # noqa: E731
        if barrel and same(*barrel.groups()) == same(two[2], _UNITS.get(two[3].lower(), two[3].lower())):
            return one
        return text
    m = _DOSE.fullmatch(text)
    if not m or m.group(2).lower() not in _UNITS:
        return text
    return f"{m.group(1)} {_UNITS[m.group(2).lower()]} per {_UNITS.get(m.group(3).lower(), m.group(3).lower())}"


_PACK = re.compile(r"\s+\d+(?:\.\d+)?\s*(?:kgs?|gms?|g|ml|ltrs?|lts?|litres?|l)\.?$", re.I)
AS_ADVISED = "as per the advised schedule"
IN_FIELD = "in the field"                    # traps: no '-', which would take them off the FPO's list


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split())


def as_in_script(step: dict, script: str) -> str:
    """The dose of a product that has none in the table, in the words of the agronomist's script (user, 23 Dec 2026: what the script
    says is right). '' when the script does not say it: a dose is never made up."""
    name = _plain(step.get("packet") or step["technical"] or step["product"])
    said = [s for x in re.split(r"\n|(?<=[.!?])\s", script) if f" {name} " in f" {(s := _plain(x))} "] if name else []
    if any("schedule" in s for s in said):
        return AS_ADVISED
    return IN_FIELD if said and re.search(r"trap|install", f"{name} {step['method']}", re.I) else ""


def script_check(script: str, products: list[dict]) -> tuple[list[str], str]:
    """(what differs between the script and the table, one line on what was compared)."""
    if not script.strip():
        return [], "There is no script. The call is made from the table."
    english = "\n".join(x for x in script.splitlines() if not _INDIC.search(x))
    items = _build_approved_items({"items": _normalize_prescription_items(products)})
    named, given, wrong = set(), False, []
    for part in re.split(r"[\n;]|(?<=[.!?])\s", english):
        here = _match_items_in_text(part, items)[0]
        doses, waters = _parse_doses(part, strip_names=[i.product for i in here])
        named.update(i.product for i in here)
        for d in doses:
            if d in waters or (d.unit == "l" and d.denom_unit == "" and d.qty in (15, 200)):
                continue                                     # the water, or the size of the tank or the barrel
            given = True
            ok = any(a.unit == d.unit and abs(a.qty - d.qty) < 1e-6 and (a.denom_unit, a.denom_qty or 1) == (d.denom_unit, d.denom_qty or 1)
                     or d.denom_unit in ("tank", "barrel") and a.unit == d.unit and a.denom_unit == d.denom_unit and abs(a.qty - d.qty) < 1e-6
                     for i in here or items for a in i.doses)
            if not ok:
                per = f" per {d.denom_unit}" if d.denom_unit else ""
                table = "; ".join(f"{i.product}: {i.raw.get('dose') or 'no dose'}" for i in here) or "no product with that dose"
                wrong.append(f"The script says {d.qty:g} {d.unit}{per}, the table says {table}.")
    if not given:                                            # about the visit: it may name a product in passing (EPN, sticky traps)
        if has_amounts(script):
            return [], "The script has amounts that could not be compared with the table. Read them yourself. The call is made from the table."
        return [], "The script is about the visit and gives no doses. The call is made from the table."
    wrong += [f"{i.product} is in the table but not in the script." for i in items if i.product not in named]
    return list(dict.fromkeys(wrong)), "The script agrees with the table." if not wrong else "The script and the table differ."


def advisories_in(data: bytes) -> list[dict]:
    """The newest product advisory of every plot: {tab, sl_no, name, village, plot, title, date, steps, script, script_check,
    problems, notes, not_said}. problems stop the call; notes are shown; not_said are products left out of it; older: the ones before it, the newest first."""
    wb = open_book(data)
    out = []
    by_tab = {p["sheet"]: p for p in reversed(read_workbook(data)) if p["sheet"]}
    for title, p in by_tab.items():
        ws = wb[title]
        tables = product_tables(ws)
        for t, after in zip(tables, [*tables[1:], None]):    # the dates and notes in A and B can go on under a short table
            t["last"] = min(t["last"] + 2, after["first"] - 1 if after else ws.max_row)
            t["day"] = max((d for r in range(t["first"], t["last"] + 1) if (d := _day(ws.cell(r, 2).value))), default=None)
        found = sorted((t for t in tables if t["rows"]), key=lambda t: (t["day"] or date.min, t["first"]), reverse=True)
        if found:
            out.append({**_advisory_of(ws, p, title, found[0]), "older": [_advisory_of(ws, p, title, t) for t in found[1:]]})
    return sorted(out, key=lambda a: (a["date"], -a["sl_no"]), reverse=True)


def _advisory_of(ws, p: dict, title: str, t: dict) -> dict:
    """One product table of a plot, as advisories_in returns it."""
    day = t["day"]
    written = [_PHONE.sub("(number left out)", c.comment.text).strip() for r in range(t["first"], t["last"] + 1)
             if _kind(_txt(ws.cell(r, 1).value)) == "message" for c in (ws.cell(r, 1), ws.cell(r, 2)) if c.comment and c.comment.text]
    script = "\n".join(written)
    problems, shown, no_dose, not_said = [], [], [], []
    steps, last_on, empty = [], None, []
    for r in t["rows"]:
        technical, brand, method, dose = (_txt(r.get(k)) for k in ("technical", "product", "method", "dose"))
        trade = _PACK.sub("", _txt(r.get("trade")))
        if not (technical or brand or trade or dose):    # the empty form of the next advisory has the method already
            empty.append(r["row"])
            continue
        if not (technical or brand or trade):
            problems.append(f"Row {r['row']} has no product name.")
            continue
        on = _day(r.get("day"))
        technical = _PACK.sub("", technical)              # '19:19:19 25Kg': heard as 25 kg to apply, and amounts are for the FPO
        step = {"technical": technical, "product": brand, "dose": tidy_dose(r.get("dose")), "method": method,
                "timing": f"on {on.day} {on:%B %Y}" if on else ""}
        if trade:                                        # a column of its own since 26 Dec 2026: the name the farmer hears
            step.update(technical=f"{trade} ({technical})" if technical else trade, packet=trade)
        elif technical and "trade" in t["cols"]:         # really a technical name: never said to the farmer (user, 26 Dec 2026)
            step["no_trade"] = True
        last_on = max(on, last_on or on) if on else last_on
        number = bool(re.fullmatch(r"[\d.]+", dose))
        if (not dose or number) and (words := as_in_script(step, script)):
            step["dose"] = words
            shown.append(f"{product_name(step)}: " + (f"the table has {dose}, without saying for how much. " if number else "")
                         + f'The call says "{words}", as in the script.')
        elif not dose:
            no_dose.append(step)
        elif _TWICE.fullmatch(dose) and "(" in step["dose"]:
            problems.append(f"{product_name(step)} has two doses that do not agree: {dose}.")
        elif number:
            problems.append(f"{product_name(step)} has only the number {dose} as its dose. Of what, and for how much?")
        # sprays under each other are one tank, in the order of the table (Chetan, 21 Dec 2026)
        if steps and re.search(r"spray", method, re.I) and method.lower() == steps[-1]["method"].lower() and step["timing"] == steps[-1]["timing"]:
            step["same_tank"] = True
        steps.append(step)
    if shown and no_dose:                                # the script goes for this table, and it does not have this product
        not_said = [product_name(s) for s in no_dose]
        steps = [s for s in steps if s not in no_dose]
        shown += [f"{n} is not said: it has no dose and the script does not name it." for n in not_said]
    else:
        problems += [f"{product_name(s)} has no dose." for s in no_dose]
    if empty and steps:
        shown.append(f"Row {', '.join(map(str, empty))} has no product and is left out.")
    if not steps and not problems:                       # shown, or the farmer would be missing without a word (26 Dec 2026)
        problems.append(f"{t['title'] or 'The newest advisory'}{f' of {day.day} {day:%B}' if day else ''} has no products yet. Fill in the table in the sheet.")
    differs, said = script_check(script, steps) if steps else ([], "")
    return {"tab": title.strip(), "sl_no": p["sl_no"], "name": p["name"], "village": p["village"], "plot": p["plot"],
                "sheet_phone": p["phone"], "title": t["title"], "date": day.isoformat() if day else "",
                "advised_for": last_on.isoformat() if last_on else "", "steps": steps,
                "script": script, "script_check": said, "problems": problems + differs, "notes": shown, "not_said": not_said}
