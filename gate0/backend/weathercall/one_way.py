"""One-way calls: a custom advisory that is only played (user, 20 Dec 2026). Chosen per advisory in Mock Trust AI, next to the
custom advisory's text; everything else, and every advisory by default, is two-way.

The approved text is the whole call: nothing is added before or after it and the farmer is not asked anything. An agent of its
own (SARVAM_ONE_WAY_APP_ID) says it: the first sentence is its greeting, and all the rest its one silence message, 3 to 4 s
later. Sarvam gives a greeting to the voice in one piece, and the voice mixed up and skipped sentences of long ones; a silence
message it cuts into sentences itself and says without a pause (traces of real calls, 20 Dec 2026). The farmer is not listened
to: whatever he says, the rest of the text is said and the call ends, and nothing of it is kept.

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


GREETING_CHARS = 220        # longer ones risk being mixed up by the voice
_SENTENCE_END = re.compile(r"(?<=[^\d\s][.!?।॥])\s+")       # not after the "1." of a numbered point


def parts(text: str) -> tuple[str, str]:
    """(the greeting, everything after it): the first sentence, and the rest. No word, number or order is changed."""
    first = _SENTENCE_END.split(text.strip().splitlines()[0].strip())[0]
    if len(first) > GREETING_CHARS:                         # no full stop in time: the last comma or space before the limit
        cut = first[:GREETING_CHARS]
        first = cut[:max(cut.rfind(", ") + 1, 0) or max(cut.rfind(" "), 0) or GREETING_CHARS].rstrip()
    return first, " ".join(text.strip()[len(first):].split())
