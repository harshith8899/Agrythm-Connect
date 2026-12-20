"""One-way calls: a custom advisory that is only played (user, 20 Dec 2026). Chosen per advisory in Mock Trust AI, next to the
custom advisory's text; everything else, and every advisory by default, is two-way.

The approved text is the whole call: nothing is added before or after it and the farmer is not asked anything. An agent of its
own (SARVAM_ONE_WAY_APP_ID) says the whole text as its greeting, in one go and at normal speed: no pause anywhere (user, 20 Dec
2026, heard on a real call). The text must be on one line: then Sarvam cuts it into sentences for the voice. With line breaks
it went to the voice in one piece (traces of 20 Dec), which mixed up and skipped sentences.
The farmer is not listened to, and nothing of what he says is kept.

Any approved script is played, also one with products and amounts: the agronomist wrote and approved it (user, 20 Dec 2026).

The text is never polished or translated: it is played in the language it was written in, whatever the farmer speaks."""
from __future__ import annotations

import re

from .call_packet import PRESCRIPTION
from .call_script import text_language
from .contracts import Language

CHARS_PER_S = 13            # how fast the voice speaks (real test call, 20 Dec 2026); the silence between two parts is not counted
HEARD_SHARE = 0.8           # less of the message than this: he hung up before the end, so he is called again


def message(packet) -> str:
    """The approved text when this advisory is played one-way, else '' (then it is a two-way call)."""
    if not packet.one_way or packet.call_type != PRESCRIPTION or packet.advisory_kind != "custom":
        return ""
    text = packet.prescription_text.removeprefix("Advice: ")
    return text if text.strip() else ""


def language(text: str) -> Language:
    return Language(text_language(text))


def heard_to_the_end(text: str, duration_s) -> bool:
    return float(duration_s or 0) >= HEARD_SHARE * len(text) / CHARS_PER_S


def in_one_go(text: str) -> tuple[str, str]:
    """(everything but the last sentence, the last sentence), each on one line, so that it is said without a break. The last
    one is the agent's silence message: the call ends after it. Left empty, Sarvam asked "Hello, can you hear me?" instead and
    the line stayed open (real call, 20 Dec 2026). No word, number or order is changed."""
    line = " ".join(text.split())
    cuts = [m.end() for m in re.finditer(r"[^\d\s][.!?।॥] ", line)] or [line.rfind(" ") + 1]
    return line[:cuts[-1]].strip() or line, line[cuts[-1]:] if cuts[-1] else ""
