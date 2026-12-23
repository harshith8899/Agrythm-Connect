"""The first thing said on a visit, advisory or products-ready call we place, built per call in the farmer's language
(user, 9 Dec 2026: like the weather call's greeting). One sentence says who is calling and what the call is about, and
it ends with the one question the farmer answers first:
- on a farmer's first answered calls (identity check): "Am I speaking with <name>?"
- later: "Do you have a few minutes?"
So no lone "Namaste" waits for an answer and there is no second "do you have time" question. Sent to Sarvam as the
call's initial_bot_message. No honorific ("ji", "avare", "garu") after any name (user, 9 Dec 2026). Hindi, Kannada and
Telugu wording is a draft until a native speaker has reviewed it (rule 6 in gate0/CLAUDE.md)."""
from __future__ import annotations

from .call_packet import FPO_READY, PRESCRIPTION, RECOMMENDATION, SPRAY_CHECK

# what the call is about, per language ({c} is the crop, in lower case)
_TOPIC = {
    "English": {"visit": "the visit to your {c} field", PRESCRIPTION: "the advisory for your {c} crop",
                RECOMMENDATION: "the products recommended for your {c} crop",
                FPO_READY: "the products for your {c} crop", SPRAY_CHECK: "how the spraying went on your {c} crop"},
    "Hindi": {"visit": "आपके {c} खेत की विज़िट", PRESCRIPTION: "आपकी {c} फ़सल की सलाह",
              RECOMMENDATION: "आपकी {c} फ़सल के लिए सुझाई गई दवाओं",
              FPO_READY: "आपकी {c} फ़सल के सामान", SPRAY_CHECK: "आपकी {c} फ़सल पर छिड़काव कैसा रहा"},
    "Kannada": {"visit": "ನಿಮ್ಮ {c} ಹೊಲಕ್ಕೆ ಆದ ವಿಸಿಟ್", PRESCRIPTION: "ನಿಮ್ಮ {c} ಬೆಳೆಯ ಸಲಹೆ",
                RECOMMENDATION: "ನಿಮ್ಮ {c} ಬೆಳೆಗೆ ಶಿಫಾರಸು ಮಾಡಿದ ಔಷಧಿಗಳ",
                FPO_READY: "ನಿಮ್ಮ {c} ಬೆಳೆಗೆ ಬೇಕಾದ ಔಷಧಿಗಳ", SPRAY_CHECK: "ನಿಮ್ಮ {c} ಬೆಳೆಗೆ ಸಿಂಪಡಣೆ ಹೇಗಾಯಿತು ಅನ್ನೋದರ"},
    "Telugu": {"visit": "మీ {c} పొలం విజిట్", PRESCRIPTION: "మీ {c} పంట సలహా",
               RECOMMENDATION: "మీ {c} పంటకు సిఫార్సు చేసిన మందుల", FPO_READY: "మీ {c} పంటకు కావాల్సిన మందుల",
               SPRAY_CHECK: "మీ {c} పంటపై పిచికారీ ఎలా జరిగిందో"},
}
# {a} the agronomist, {t} the topic, {n} the farmer
_LEAD = {
    "English": "Namaste, I am {a}'s assistant from Agrythm, calling about {t}.",
    "Hindi": "नमस्ते, मैं Agrythm से {a} की सहायक बोल रही हूँ, {t} के बारे में फ़ोन किया है।",
    "Kannada": "ನಮಸ್ಕಾರ, ನಾನು Agrythm ಇಂದ {a} ಅಸಿಸ್ಟೆಂಟ್ ಮಾತಾಡ್ತಿದ್ದೀನಿ, {t} ಬಗ್ಗೆ ಕರೆ ಮಾಡಿದ್ದೀನಿ.",
    "Telugu": "నమస్కారం, నేను Agrythm నుండి {a} అసిస్టెంట్‌ని, {t} గురించి కాల్ చేశాను.",
}
_WHO = {
    "English": "Am I speaking with {n}?",
    "Hindi": "क्या मेरी बात {n} से हो रही है?",
    "Kannada": "ನಾನು {n} ಜೊತೆ ಮಾತಾಡ್ತಿದ್ದೀನಾ?",
    "Telugu": "నేను {n}తోనే మాట్లాడుతున్నానా?",
}
_TIME = {
    "English": "Do you have a few minutes?",
    "Hindi": "क्या आपके पास कुछ मिनट हैं?",
    "Kannada": "ನಿಮಗೆ ಸ್ವಲ್ಪ ನಿಮಿಷ ಮಾತಾಡೋಕೆ ಸಮಯ ಇದೆಯಾ?",
    "Telugu": "మీకు కొన్ని నిమిషాలు మాట్లాడటానికి సమయం ఉందా?",
}


def lead_text(call_type: str, language_name: str, agronomist: str, crop: str) -> str:
    """Who is calling and what about, without a question."""
    lang = language_name if language_name in _LEAD else "English"
    kind = call_type if call_type in (PRESCRIPTION, RECOMMENDATION, FPO_READY, SPRAY_CHECK) else "visit"
    topic = _TOPIC[lang][kind].format(c=(crop or "crop").strip().lower())
    return _LEAD[lang].format(a=(agronomist or "Agrythm").strip(), t=topic)


def call_opening(call_type: str, language_name: str, name: str, agronomist: str, crop: str, ask_who: bool) -> str:
    """The opening for this call. ask_who: one of the farmer's first answered calls, so ask whether it is them; otherwise
    ask for a few minutes. A language without wording here uses English."""
    lang = language_name if language_name in _LEAD else "English"
    lead = lead_text(call_type, language_name, agronomist, crop)
    question = _WHO[lang].format(n=name.strip()) if ask_who and name.strip() else _TIME[lang]
    return f"{lead} {question}"
