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
LONGEST_PIECE = 520         # letters the voice gets at once; a longer piece is cut into pieces of about CUT_AT
CUT_AT = 300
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


def cut_for_the_voice(line: str) -> str:
    """Sarvam gives the voice one piece up to the next "1. ", "?", "!" or "।", never cut at a plain full stop. Pieces of 934 to
    1014 letters were mixed up on the phone (all 4 full Telugu calls, 20 and 21 Dec 2026), about 500 were right. So in a piece
    that is too long some full stops become "।", which is not spoken (real test call, 23 Dec 2026). English is left as it is:
    "।" was not tried there."""
    if text_language(line) == "en":
        return line
    out = []
    for piece in re.split(r"(?<=[?!।]) |(?<=[^\d\s][.:]) (?=\d+\. )", line):
        if len(piece) > LONGEST_PIECE:
            said = 0
            sentences = re.split(r"(?<=[^\d\s]\.) ", piece)
            for i, s in enumerate(sentences[:-1]):
                said += len(s) + 1
                if said + len(sentences[i + 1]) > CUT_AT:
                    sentences[i], said = s[:-1] + "।", 0
            piece = " ".join(sentences)
        out.append(piece)
    return " ".join(out)


def script_for_the_voice(script: str) -> str:
    """The approved product script on one line, each product a piece of its own for the voice. It says "first, second", not
    "1. 2.", so all of it (about 1000 letters for 5 products) went to the voice in one piece and came out as wrong words from the
    second product on, though the text was right (real call, 24 Dec 2026). No word, number or order is changed."""
    lines = [" ".join(x.split()) for x in str(script or "").splitlines() if x.strip()]
    if text_language(" ".join(lines)) != "en":
        lines = [x[:-1] + "।" if x.endswith(".") else x for x in lines]
    return cut_for_the_voice(" ".join(lines))


def advice_for_the_voice(text: str) -> str:
    """A custom advice for the two-way call, with its own line breaks: only some full stops of a long one become "।". A text of
    about 800 letters went to the voice in one piece and the product names at its end came out wrong (real call, 24 Dec 2026)."""
    cut = iter(cut_for_the_voice(" ".join(text.split())).split(" "))
    return re.sub(r"\S+", lambda _: next(cut), text)


def in_one_go(text: str) -> tuple[str, str]:
    """(everything but the last sentence, the last sentence), each on one line, so that it is said without a break. The last
    one is the agent's silence message: the call ends after it. Left empty, Sarvam asked "Hello, can you hear me?" instead and
    the line stayed open (real call, 20 Dec 2026). No word, number or order is changed, see cut_for_the_voice."""
    line = " ".join(text.split())
    cuts = [m.end() for m in re.finditer(r"[^\d\s][.!?।॥] ", line)] or [line.rfind(" ") + 1]
    return cut_for_the_voice(line[:cuts[-1]].strip() or line), line[cuts[-1]:] if cuts[-1] else ""
