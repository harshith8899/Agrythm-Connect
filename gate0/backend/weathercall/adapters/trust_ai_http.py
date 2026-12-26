"""Trust AI over HTTP: read a farmer's context, write a call's outcome back.

Today it talks to the mock Trust AI (mock-trust-ai/, made-up demo data). The real Trust AI will be reached the same way:
set TRUST_AI_BASE_URL (and TRUST_AI_TOKEN) to its address. If its field names differ, only to_context() below changes.

  TRUST_AI_BASE_URL   e.g. http://127.0.0.1:8090 for the mock
  TRUST_AI_TOKEN      sent as a Bearer token (secret, never in git)
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from ..product_script import for_language, in_other_languages
from ..products import BARREL_L, TANK_L, barrel_dose, called, product_name, tanks


class TrustAIError(RuntimeError):
    """Trust AI could not be reached or refused. safe_text is the HTTP code or error type, never a body (it has farmer data)."""

    def __init__(self, safe_text: str):
        super().__init__(safe_text)
        self.safe_text = safe_text


class TrustAIHttp:
    label = "Trust AI (HTTP)"

    def __init__(self, base_url: str, token: str = "", timeout: float = 15.0, opener=urllib.request.urlopen):
        self.base, self._token, self.timeout, self._open = base_url.rstrip("/"), token, timeout, opener

    def _request(self, path: str, body: dict | None = None) -> dict:
        headers = {"Accept": "application/json", "User-Agent": "agrythm-connect/1.0"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method="POST" if body is not None else "GET", headers=headers)
        try:
            with self._open(req, timeout=self.timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as exc:
            raise TrustAIError(f"HTTP {exc.code}") from None
        except urllib.error.URLError as exc:
            raise TrustAIError(f"no connection ({type(exc.reason).__name__})") from None
        except ValueError:
            raise TrustAIError("answer was not JSON") from None

    def context(self, farmer_id: str) -> dict:
        raw = self._request(f"/api/v1/context/{urllib.parse.quote(farmer_id, safe='')}")
        return to_context(raw)

    def post_outcome(self, outcome: dict) -> None:
        self._request("/api/v1/outcomes", outcome)

    def __repr__(self) -> str:                      # never shows the token
        return f"TrustAIHttp({self.base!r})"


def prescription_text(items: list, notes: str = "", kind: str = "product", spoken: str = "") -> str:
    """The approved prescription as one plain English text the agent reads from (it speaks it in the farmer's language).
    A custom advisory (no products) is the agronomist's advice itself (MoM 13 Dec 2026): his approved words, never shortened
    or changed (20 Dec 2026). spoken: its approved translation, for a farmer who speaks another language."""
    if kind == "custom":
        advice = str(spoken or "").strip() or str(notes or "").strip()
        return "Advice: " + advice if advice else ""
    parts = []
    for n, i in enumerate(items or [], 1):
        if not isinstance(i, dict) or not str(i.get("product") or "").strip():
            continue
        said = lambda k, form="{}": form.format(str(i[k]).strip()) if str(i.get(k) or "").strip() else ""
        barrel = barrel_dose(i.get("dose"))
        bits = [called(i), said("dose"), f"{barrel} per {BARREL_L} litre barrel" if barrel else "",
                said("dose_tank", f"{{}} per {TANK_L} litre tank"), said("method"), said("timing")]
        parts.append(f"{n}. " + "; ".join(b for b in bits if b and b != "-") + ".")
    for group in tanks(items):
        first, *then = [called(i) for i in group]
        parts.append(f"Mixing order: in the same tank, first {first}, then {', then '.join(then)}.")
    if str(notes or "").strip():
        parts.append("Also: " + str(notes).strip())
    return " ".join(parts)[:6000]


def advisory_kind(rx: dict) -> str:
    """'custom' for advice without products (no FPO, no spray check), else 'product'."""
    return "custom" if str((rx or {}).get("kind") or "").strip().lower() == "custom" else "product"


def _normalize_prescription_items(items: list) -> list[dict]:
    """The products as the checks know them. "product" is the name the farmer hears; two products of one company are two names."""
    out = []
    mixed = {id(i): ", ".join(product_name(x) for x in g if x is not i) for g in tanks(items) for i in g}
    for i in items or []:
        if not isinstance(i, dict) or not str(i.get("product") or "").strip():
            continue
        item = {
            "product": product_name(i),
            "dose": str(i.get("dose") or "").strip(),
            "units": str(i.get("units") or i.get("unit") or "").strip(),
            "method": str(i.get("method") or "").strip(),
            "timing": str(i.get("timing") or "").strip(),
            "tank_mix": f"approved with {mixed[id(i)]}" if id(i) in mixed else i.get("tank_mix") if "tank_mix" in i else "",
            "harvest_waiting_period": str(
                i.get("harvest_waiting_period")
                or i.get("waiting_period")
                or i.get("phi_days")
                or i.get("phi")
                or ""
            ).strip(),
        }
        for k in ("technical", "dose_tank"):
            if str(i.get(k) or "").strip():
                item[k] = str(i[k]).strip()
        if item.get("technical"):
            item["brand"] = str(i["product"]).strip()
        if barrel_dose(i.get("dose")):
            item["dose_barrel"] = barrel_dose(i.get("dose"))
        if i.get("field_id") or i.get("plot_id"):
            item["field_id"] = str(i.get("field_id") or i.get("plot_id") or "").strip()
        if isinstance(i.get("aliases"), list):
            item["aliases"] = [str(a).strip() for a in i["aliases"] if str(a).strip()]
        if i.get("packet"):                                 # the names the farmer hears (26 Dec 2026)
            item["aliases"] = [*item.get("aliases", []), str(i["packet"]), *map(str, (i.get("say") or {}).values())]
        out.append(item)
    return out


def to_context(raw: dict) -> dict:
    """Trust AI's answer -> the flat context Connect's visit call uses. The one place that knows Trust AI's field names."""
    f, loc, crop, team = raw.get("farmer") or {}, raw.get("location") or {}, raw.get("crop_cycle") or {}, raw.get("team") or {}
    farm = raw.get("farm") or {}
    rx = raw.get("prescription") or {}
    last_visit = raw.get("last_visit") or {}
    rx_items = _normalize_prescription_items(rx.get("items") or [])
    rx_notes = str(rx.get("notes") or "")
    rx_phi = str(
        rx.get("harvest_waiting_period")
        or rx.get("waiting_period")
        or rx.get("phi_days")
        or rx.get("phi")
        or ""
    ).strip()
    return {"farmer_id": str(f.get("farmer_id") or ""), "name": str(f.get("name") or ""), "language": str(f.get("language") or "en"),
            "phone": str(f.get("phone") or ""), "consent": bool(f.get("consent")), "active": bool(f.get("active")),
            # a demo (test) farmer is never really called: its call is simulated with the given result
            "is_demo": bool(f.get("is_demo")), "call_scenario": str(f.get("call_scenario") or ""),
            "village": str(loc.get("village") or ""), "district": str(loc.get("district") or ""),
            "plot": str(loc.get("plot") or ""),                      # survey/hissa, when the farmer has more than one
            "field_id": str(rx.get("field_id") or rx.get("plot_id") or farm.get("plot_id") or farm.get("farm_id") or ""),
            "cycle_id": str(crop.get("cycle_id") or ""), "crop": str(crop.get("crop") or ""), "variety": str(crop.get("variety") or ""),
            "stage": str(crop.get("stage") or ""), "agronomist": str(team.get("agronomist") or ""),
            "fpo_operator": str(team.get("fpo_operator") or ""),
            # only an FPO sent as empty means there is none; one not sent at all is unknown, and the FPO wait stays
            "has_fpo": "fpo_operator" not in team or bool(str(team["fpo_operator"] or "").strip()),
            "fpo_email": str(team.get("fpo_email") or ""),           # for the bill reminders (T+1 rule)
            "context_version": str(raw.get("context_version") or ""),
            "prescription_id": str(rx.get("prescription_id") or ""), "prescription_status": str(rx.get("status") or ""),
            "advisory_items": [i for i in rx.get("items") or [] if isinstance(i, dict)],     # as written: the written message
            "prescription_items": rx_items, "prescription_notes": rx_notes,
            "prescription_approved_by": str(rx.get("approved_by") or ""),
            "prescription_harvest_waiting_period": rx_phi,
            "prescription_text": prescription_text(rx.get("items") or [], rx_notes, advisory_kind(rx), str(rx.get("spoken") or "")),
            "one_way": advisory_kind(rx) == "custom" and bool(rx.get("one_way")),
            "advisory_kind": advisory_kind(rx),
            "follow_up": advisory_kind(rx) == "custom" and bool(rx.get("follow_up")),     # call back to ask if it was done
            "recommendation": advisory_kind(rx) == "product" and bool(rx.get("recommendation")),     # "these products are recommended"
            # its approved spoken script, said as it is (24 Dec 2026); '' : told from the text above
            "product_script": for_language(rx.get("spoken") or "", str(f.get("language") or "en")) if advisory_kind(rx) == "product" and rx.get("recommendation") else "",
            "product_script_others": in_other_languages(rx.get("items") or [], rx_notes, str(rx.get("spoken") or ""), str(f.get("language") or "en"))
            if advisory_kind(rx) == "product" and rx.get("recommendation") else "",
            # when the agronomist finished the last visit (ISO time), for the WhatsApp after a visit call
            "visit_date": str(last_visit.get("completed_at") or "")[:10],
            "visit_id": str(last_visit.get("visit_id") or ""),
            # what the agronomist recorded at that visit: no observations, no acknowledgement call (ACK-79, 7 Dec)
            "observations": str(last_visit.get("observations") or "")}


def make_trust_ai(env: dict | None = None):
    e = env if env is not None else os.environ
    base = (e.get("TRUST_AI_BASE_URL") or "").strip()
    return TrustAIHttp(base, (e.get("TRUST_AI_TOKEN") or "").strip()) if base else None
