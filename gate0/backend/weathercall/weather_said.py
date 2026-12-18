"""Was today's weather told on this call? (user, 18 Dec 2026: the weather is shown only on a call where it was given.)
Read from what the agent said: the temperature in degrees. The word "weather" alone is not enough, because the agent also
says "sorry, I could not get today's weather", and the figures go with every call whether or not the farmer asks."""
from __future__ import annotations

import re

_DEGREES = re.compile(r"\bdegrees?\b|°\s*c?\b|डिग्री|ಡಿಗ್ರಿ|ಡಿಗ್ರೀ|డిగ్రీ|డిగ్రి", re.IGNORECASE)


def weather_given(transcript) -> bool:
    """True when one of the agent's own turns gives the temperature. The farmer saying it does not count."""
    return any(isinstance(t, dict) and str(t.get("speaker") or "").lower() == "agent" and _DEGREES.search(str(t.get("text") or ""))
               for t in transcript or [])
