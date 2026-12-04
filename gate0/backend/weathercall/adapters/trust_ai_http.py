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


def prescription_text(items: list, notes: str = "") -> str:
    """The approved prescription as one plain English text the agent reads from (it speaks it in the farmer's language)."""
    parts = []
    for n, i in enumerate(items or [], 1):
        if not isinstance(i, dict) or not str(i.get("product") or "").strip():
            continue
        bits = [str(i.get(k) or "").strip() for k in ("product", "dose", "method", "timing")]
        parts.append(f"{n}. " + "; ".join(b for b in bits if b and b != "-") + ".")
    if str(notes or "").strip():
        parts.append("Also: " + str(notes).strip())
    return " ".join(parts)[:1500]


def to_context(raw: dict) -> dict:
    """Trust AI's answer -> the flat context Connect's visit call uses. The one place that knows Trust AI's field names."""
    f, loc, crop, team = raw.get("farmer") or {}, raw.get("location") or {}, raw.get("crop_cycle") or {}, raw.get("team") or {}
    rx = raw.get("prescription") or {}
    last_visit = raw.get("last_visit") or {}
    return {"farmer_id": str(f.get("farmer_id") or ""), "name": str(f.get("name") or ""), "language": str(f.get("language") or "en"),
            "phone": str(f.get("phone") or ""), "consent": bool(f.get("consent")), "active": bool(f.get("active")),
            # a demo (test) farmer is never really called: its call is simulated with the given result
            "is_demo": bool(f.get("is_demo")), "call_scenario": str(f.get("call_scenario") or ""),
            "village": str(loc.get("village") or ""), "district": str(loc.get("district") or ""),
            "cycle_id": str(crop.get("cycle_id") or ""), "crop": str(crop.get("crop") or ""), "variety": str(crop.get("variety") or ""),
            "stage": str(crop.get("stage") or ""), "agronomist": str(team.get("agronomist") or ""),
            "fpo_operator": str(team.get("fpo_operator") or ""), "context_version": str(raw.get("context_version") or ""),
            "prescription_id": str(rx.get("prescription_id") or ""), "prescription_status": str(rx.get("status") or ""),
            "prescription_text": prescription_text(rx.get("items") or [], str(rx.get("notes") or "")),
            # when the agronomist finished the last visit (ISO time), for the WhatsApp after a visit call
            "visit_date": str(last_visit.get("completed_at") or "")[:10]}


def make_trust_ai(env: dict | None = None):
    e = env if env is not None else os.environ
    base = (e.get("TRUST_AI_BASE_URL") or "").strip()
    return TrustAIHttp(base, (e.get("TRUST_AI_TOKEN") or "").strip()) if base else None
