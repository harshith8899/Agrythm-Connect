"""Subscription-gated farmer consultation using Gemini's text API.

The caller must already be identified and subscribed by the application. This
module never guesses farmer data and records token usage for cost reporting.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass


DEFAULT_MODEL = "gemini-2.5-flash-lite"
INPUT_USD_PER_MILLION = 0.10
OUTPUT_USD_PER_MILLION = 0.40

# Initial administrator-managed plans. Prices and limits are intentionally data,
# so the dashboard can change them later without changing the consultation flow.
SUBSCRIPTION_PLANS = (
    {"id": "starter", "name": "Starter", "price_inr": 100, "consultations": 10},
    {"id": "standard", "name": "Standard", "price_inr": 150, "consultations": 18},
    {"id": "pro", "name": "Pro", "price_inr": 250, "consultations": 35},
)


def plan_for(plan_id: str) -> dict | None:
    return next((p.copy() for p in SUBSCRIPTION_PLANS if p["id"] == str(plan_id or "").strip().lower()), None)


def subscription_message(plan: dict) -> str:
    return (f"Your consultation limit for the {plan['name']} plan has been reached. "
            "If you would like more consultations, please subscribe to a higher plan.")


class ConsultationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ConsultationAnswer:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


def _text(payload: dict) -> str:
    try:
        return "".join(p.get("text", "") for p in payload["candidates"][0]["content"]["parts"])
    except (KeyError, IndexError, TypeError):
        raise ConsultationError("Gemini returned no consultation answer") from None


def answer(question: str, farmer: dict, *, env: dict | None = None, opener=urllib.request.urlopen) -> ConsultationAnswer:
    e = env if env is not None else os.environ
    key = str(e.get("GEMINI_API_KEY") or e.get("GOOGLE_API_KEY") or "").strip()
    if not key:
        raise ConsultationError("Consultation AI is not configured")
    model = str(e.get("GEMINI_CONSULTATION_MODEL") or DEFAULT_MODEL).strip()
    context = {k: farmer.get(k) for k in ("farmer_id", "name", "village", "district", "crop", "variety", "soil", "planting_date") if farmer.get(k)}
    prompt = ("You are Agrythm's farmer consultation assistant. Answer in the farmer's language when known. "
              "Use only the supplied farmer context. Never invent a crop, soil value, location, product, dose, or diagnosis. "
              "Give general cultivation guidance. For pesticide dosage, disease diagnosis, or missing/conflicting information, "
              "say that an agronomist must review it. Keep the answer short and practical.\n\n"
              f"Farmer context: {json.dumps(context, ensure_ascii=False)}\nQuestion: {question.strip()}")
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                       "generationConfig": {"temperature": 0.2, "maxOutputTokens": 500}}).encode()
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
                                 data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        with opener(req, timeout=30) as res:
            payload = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ConsultationError(f"Gemini consultation failed ({exc.code})") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise ConsultationError("Gemini consultation is temporarily unavailable") from None
    text = _text(payload).strip()
    usage = payload.get("usageMetadata") or {}
    inp, out = int(usage.get("promptTokenCount") or 0), int(usage.get("candidatesTokenCount") or 0)
    return ConsultationAnswer(text, model, inp, out, round(inp * INPUT_USD_PER_MILLION / 1_000_000 + out * OUTPUT_USD_PER_MILLION / 1_000_000, 8))
