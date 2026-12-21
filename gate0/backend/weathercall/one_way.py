"""One-way calls: a custom advisory that is only played (user, 20 Dec 2026). Chosen per advisory in Mock Trust AI, next to the
custom advisory's text; everything else, and every advisory by default, is two-way.

The approved text is the whole call: nothing is added before or after it and the farmer is not asked anything. The dedicated
Sarvam agent reads a greeting and one or more follow-up playback segments. Long Telugu text uses bounded segments because
earlier calls with a long greeting mixed up or skipped sentences, even when the logged transcript was correct.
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
TELUGU_PART_CHARS = 220     # the conservative segment size used by the earlier multipart player, not a Sarvam API limit
MAX_PLAYER_PARTS = 20        # the approved player supports a greeting plus up to five follow-up segments
_SENTENCE_END = re.compile(r"(?<=[^\d\s][.!?।॥])\s+")


class PlaybackUnavailable(ValueError):
    """An approved one-way script cannot be played safely; no outbound request has been sent."""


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


def telugu_player_parts(text: str) -> tuple[str, ...]:
    """Keep the existing two-part shape for short scripts; bound every part of a long script.

    Prefer the agronomist's line and sentence boundaries. Use whitespace for a long sentence, never cutting
    a word, a dose written as a single token, or a Telugu character sequence. Never truncate to fit the agent.
    """
    original = in_one_go(text)
    if max(map(len, original)) <= TELUGU_PART_CHARS:
        if not all(original):
            raise PlaybackUnavailable("Telugu one-way playback needs a nonempty closing segment. No call was placed.")
        return original

    def pack(units: list[str]) -> list[str]:
        out: list[str] = []
        for unit in units:
            if len(unit) > TELUGU_PART_CHARS:
                raise PlaybackUnavailable("A word in the Telugu script is too long for one-way playback. No call was placed.")
            if out and len(out[-1]) + 1 + len(unit) <= TELUGU_PART_CHARS:
                out[-1] += " " + unit
            else:
                out.append(unit)
        return out

    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    units = [unit for line in lines for sentence in _SENTENCE_END.split(line)
             for unit in ([sentence] if len(sentence) <= TELUGU_PART_CHARS else sentence.split())]
    out = pack(units)
    if len(out) > MAX_PLAYER_PARTS:
        out = pack(text.split())
    if len(out) > MAX_PLAYER_PARTS:
        raise PlaybackUnavailable("Telugu script is too long for the configured one-way player. No call was placed.")
    return tuple(out)
