"""One-way calls (CEO and user, 20 Dec 2026): the whole message is played and the call ends; the farmer is not asked anything.
Chosen on the Settings page ("Conversation on calls"); two-way is the default.

One-way: the observation call, an advisory in plain words, and products ready at the FPO.
A plain advisory is said exactly as it was approved (20 Dec 2026): no word, number or order of it is changed.

Always two-way, whatever the switch says: an advisory with an amount of a product (a wrong dose is dangerous, so we must hear
that he has the products and understood the steps) and the after-spray check (it is a question). A call whose message could not
be written is two-way too, so the farmer is still told.

The message is the agent's greeting, so it is said word for word and cannot be interrupted. It names the farmer it is for,
because nobody is asked who picked up, and ends with how to reach us: the same number, where the agent does listen.
Hindi, Kannada and Telugu wording is a draft until a native speaker has reviewed it."""
from __future__ import annotations

from .call_openings import lead_text
from .call_packet import FPO_READY, PRESCRIPTION
from .call_script import CONTACT, crop_name, goodbye
from .consultation_text import language_code

TWO_WAY, ONE_WAY = "two_way", "one_way"
CHARS_PER_S = 14            # how fast the voice speaks (real calls, 19 and 20 Dec 2026: 13 to 15 letters a second)
HEARD_SHARE = 0.7           # less of the message than this: he hung up before the end, so he is called again

FOR = {
    "en": "This is a message for {n}. Please listen to the end.",
    "hi": "यह {n} के लिए एक संदेश है। कृपया पूरा सुनिए।",
    "kn": "ಇದು {n} ಗೆ ಒಂದು ಸಂದೇಶ. ದಯವಿಟ್ಟು ಪೂರ್ತಿ ಕೇಳಿ.",
    "te": "ఇది {n} కోసం ఒక సందేశం. దయచేసి పూర్తిగా వినండి.",
}
ASK_BACK = {
    "en": "If you want to ask anything, please call us on this same number.",
    "hi": "कुछ पूछना हो तो इसी नंबर पर हमें फ़ोन कीजिए।",
    "kn": "ಏನಾದ್ರೂ ಕೇಳಬೇಕಿದ್ರೆ ಇದೇ ನಂಬರ್‌ಗೆ ಕರೆ ಮಾಡಿ.",
    "te": "ఏదైనా అడగాలంటే ఇదే నంబర్‌కి కాల్ చేయండి.",
}
READY = {
    "en": ("The products for your {c} crop are ready. The bill is {b} rupees.", "You can collect them at the FPO.",
           "They will be delivered to your farm."),
    "hi": ("आपकी {c} फ़सल के सामान तैयार हैं। बिल {b} रुपये है।", "आप उन्हें FPO से ले सकते हैं।", "वे आपके खेत पर पहुँचा दिए जाएँगे।"),
    "kn": ("ನಿಮ್ಮ {c} ಬೆಳೆಗೆ ಬೇಕಾದ ಔಷಧಿಗಳು ಸಿದ್ಧವಾಗಿವೆ. ಬಿಲ್ {b} ರೂಪಾಯಿ.", "ಅವುಗಳನ್ನು FPO ನಲ್ಲಿ ತಗೊಳ್ಳಬಹುದು.", "ಅವುಗಳನ್ನು ನಿಮ್ಮ ಹೊಲಕ್ಕೆ ತಲುಪಿಸ್ತೀವಿ."),
    "te": ("మీ {c} పంటకు కావాల్సిన మందులు సిద్ధంగా ఉన్నాయి. బిల్లు {b} రూపాయలు.", "వాటిని FPO వద్ద తీసుకోవచ్చు.", "వాటిని మీ పొలానికి పంపిస్తాం."),
}


def ready_text(packet, lang: str) -> str:
    """Products ready: the bill, and pickup or delivery. '' without a bill amount."""
    if not str(packet.bill_amount or "").strip():
        return ""
    what, pickup, delivery = READY[lang]
    return (what.format(c=crop_name(packet.crop, lang), b=packet.bill_amount)
            + " " + (delivery if "deliver" in (packet.fulfilment_text or "").lower() else pickup))


def message(packet, call_type: str, language_name: str, body: str, hour: int) -> str:
    """Everything that is said, from the greeting to the goodbye. '' when there is nothing to tell."""
    lang = language_code(language_name) or "en"
    body = (ready_text(packet, lang) if call_type == FPO_READY else str(body or "")).strip()
    if not body:
        return ""
    name = packet.name.strip()
    start = lead_text(call_type, language_name, packet.agronomist_spoken, packet.crop) + (" " + FOR[lang].format(n=name) if name else "")
    contact = CONTACT[lang].format(a=packet.agronomist_spoken)
    if call_type != PRESCRIPTION:                           # approved words are never touched
        body = body.replace(contact, "").strip()            # the observation script ends with it: said once, with the number
    return "\n\n".join([start, body, f"{ASK_BACK[lang]} {goodbye(lang, hour)}"])


def heard_to_the_end(text: str, duration_s) -> bool:
    return float(duration_s or 0) >= HEARD_SHARE * len(text) / CHARS_PER_S
