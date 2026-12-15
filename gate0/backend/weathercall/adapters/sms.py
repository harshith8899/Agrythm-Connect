"""SMS for a farmer who has no WhatsApp (user, 15 Dec 2026). No provider yet: the text is built and logged as a simulated
SMS, so the whole fallback can be seen working; a real provider (MSG91, Twilio...) plugs in here later through gate0/.env.
In India real SMS to farmers also need DLT-registered templates with the chosen provider."""
from __future__ import annotations

import os
import uuid


class SimulatedSms:
    label, live = "simulated SMS", False

    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, text: str) -> str:
        self.sent.append((to, text))
        return "SIM-" + uuid.uuid4().hex[:10]


def make_sms(env: dict | None = None):
    """GATE0_SMS chooses the provider; none is built yet, so every choice is simulated for now."""
    e = env if env is not None else os.environ
    _ = (e.get("GATE0_SMS") or "").strip().lower()
    return SimulatedSms()
