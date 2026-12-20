"""One-way calls: a custom advisory that is only played (user, 20 Dec 2026). Chosen per advisory in Mock Trust AI, next to the
custom advisory's text; everything else, and every advisory by default, is two-way.

The approved text is the whole call: nothing is added before or after it and the farmer is not asked anything. An agent of its
own (SARVAM_ONE_WAY_APP_ID) says it in short parts: sent as one long greeting, the voice mixed up and skipped sentences (real
calls of 20 Dec 2026). The parts are its greeting and its silence messages, at least 3 s apart; when the farmer says something,
it says all the parts that are left and ends the call.

An amount of a product or the name of a pesticide is never played one-way: a wrong dose is dangerous, so we must hear that he
understood. Approving such a text is refused; a call that still has one goes two-way.

The text is never polished or translated: it is played in the language it was written in, whatever the farmer speaks."""
from __future__ import annotations

import re

from .call_packet import PRESCRIPTION
from .call_script import text_language
from .consultation_text import unsafe_answer
from .contracts import Language

CHARS_PER_S = 13            # how fast the voice speaks (real test call, 20 Dec 2026); the silence between two parts is not counted
HEARD_SHARE = 0.8           # less of the message than this: he hung up before the end, so he is called again


def message(packet) -> str:
    """The approved text when this advisory is played one-way, else '' (then it is a two-way call)."""
    if not packet.one_way or packet.call_type != PRESCRIPTION or packet.advisory_kind != "custom":
        return ""
    text = packet.prescription_text.removeprefix("Advice: ")
    return "" if not text.strip() or unsafe_answer(text) else text


def language(text: str) -> Language:
    return Language(text_language(text))


def heard_to_the_end(text: str, duration_s) -> bool:
    return float(duration_s or 0) >= HEARD_SHARE * len(text) / CHARS_PER_S


MAX_PARTS = 6               # the greeting and five silence messages: what the one-way agent can play by itself
PART_CHARS = 220            # real calls of 20 Dec 2026: the voice mixed up and skipped sentences of texts of 550 letters and more
_SENTENCE_END = re.compile(r"(?<=[^\d\s][.!?।॥])\s+")       # not after the "1." of a numbered point


def parts(text: str) -> list[str]:
    """The text in at most MAX_PARTS short parts, cut only between sentences. No word, number or order is changed."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    limit = PART_CHARS
    while True:
        out: list[str] = []                                 # a line (one point) stays whole unless it is too long by itself
        for s in (s for x in lines for s in ([x] if len(x) <= limit else _SENTENCE_END.split(x))):
            if out and len(out[-1]) + 1 + len(s) <= limit:
                out[-1] += " " + s
            else:
                out.append(s)
        if len(out) <= MAX_PARTS:
            return out
        limit += 20
