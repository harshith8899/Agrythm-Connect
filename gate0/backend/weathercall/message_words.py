"""Every message to a farmer in the farmer's own language (user, 24 Dec 2026): Hindi, Kannada and Telugu. English is in messages.py.

The WhatsApp or SMS text and the email are made from the same sentences, so there is one wording to read and correct. DRAFT until a
native speaker has read them. No honorific after a name. Names, products and "Foliar Spray" stay as they are written.
What the agronomist wrote (visit notes, advice) comes in already in the farmer's language: visits.py sees to that.
"""
from __future__ import annotations

from datetime import datetime

from .call_script import crop_name
from .consultation_text import _MONTHS, language_code

LOCAL = ("hi", "kn", "te")
W = {
    "hi": {
        "hello": "नमस्ते {n}", "team": "टीम Agrythm", "regards": "धन्यवाद,", "auto": "यह Agrythm का स्वचालित संदेश है।",
        "crop": "फ़सल", "agronomist": "हमारे कृषि विशेषज्ञ",
        "tried": "हमने आपको फ़ोन किया था, पर बात नहीं हो पाई।", "details": "इसलिए जानकारी यहाँ भेज रहे हैं।",
        "visited": "{a} ने {d} को आपका {c} का खेत देखा।", "saw": "खेत में क्या देखा", "do": "क्या करना है",
        "preparing": "आपके खेत के लिए सलाह तैयार हो रही है।",
        "advice": "आपकी {c} की फ़सल के लिए {a} की सलाह",
        "follow": "कृपया सलाह के अनुसार ही करें। कोई सवाल हो तो अपने कृषि विशेषज्ञ से बात करें।",
        "ready": "आपकी {c} की फ़सल की सलाह वाले प्रोडक्ट तैयार हैं।", "bill": "बिल", "collect": "प्रोडक्ट कैसे मिलेंगे",
        "pickup": "FPO से ले सकते हैं", "delivery": "आपके खेत पर पहुँचाए जाएँगे", "explain": "इन्हें कैसे इस्तेमाल करना है, यह बताने के लिए हम आपको फ़ोन करेंगे।",
        "thanks": "हमसे बात करने के लिए धन्यवाद।", "thanks_at": "{t} बजे हमसे बात करने के लिए धन्यवाद।",
        "tried_at": "आपके कहने पर हमने {t} बजे फ़ोन किया था, पर बात नहीं हो पाई।",
        "weather": "{p} में आज का मौसम", "temp": "तापमान", "wind": "हवा", "rain": "बारिश की संभावना", "humidity": "नमी",
        "deg": "{x} से {y} डिग्री सेल्सियस", "speed": "{x} किमी/घंटा तक", "pct": "{x} प्रतिशत",
        "s_visit": "आपके {c} के खेत का दौरा", "s_both": "आपके {c} के खेत का दौरा और सलाह", "s_advice": "आपकी {c} की फ़सल के लिए सलाह",
        "s_ready": "आपके प्रोडक्ट तैयार हैं",
    },
    "kn": {
        "hello": "ನಮಸ್ಕಾರ {n}", "team": "ಟೀಮ್ Agrythm", "regards": "ಧನ್ಯವಾದಗಳು,", "auto": "ಇದು Agrythm ನ ಸ್ವಯಂಚಾಲಿತ ಸಂದೇಶ.",
        "crop": "ಬೆಳೆ", "agronomist": "ನಮ್ಮ ಕೃಷಿ ತಜ್ಞರು",
        "tried": "ನಿಮಗೆ ಕರೆ ಮಾಡಿದ್ದೆವು, ಆದರೆ ಮಾತನಾಡಲು ಆಗಲಿಲ್ಲ.", "details": "ಆದ್ದರಿಂದ ಮಾಹಿತಿಯನ್ನು ಇಲ್ಲಿ ಕಳುಹಿಸುತ್ತಿದ್ದೇವೆ.",
        "visited": "{a} {d} ರಂದು ನಿಮ್ಮ {c} ಹೊಲ ನೋಡಿದ್ದಾರೆ.", "saw": "ಹೊಲದಲ್ಲಿ ಕಂಡದ್ದು", "do": "ಏನು ಮಾಡಬೇಕು",
        "preparing": "ನಿಮ್ಮ ಹೊಲಕ್ಕೆ ಬೇಕಾದ ಸಲಹೆ ಸಿದ್ಧವಾಗುತ್ತಿದೆ.",
        "advice": "ನಿಮ್ಮ {c} ಬೆಳೆಗೆ {a} ನೀಡಿದ ಸಲಹೆ",
        "follow": "ದಯವಿಟ್ಟು ಸಲಹೆಯಂತೆಯೇ ಮಾಡಿ. ಏನಾದರೂ ಪ್ರಶ್ನೆ ಇದ್ದರೆ ನಿಮ್ಮ ಕೃಷಿ ತಜ್ಞರನ್ನು ಸಂಪರ್ಕಿಸಿ.",
        "ready": "ನಿಮ್ಮ {c} ಬೆಳೆಯ ಸಲಹೆಯಲ್ಲಿರುವ ಉತ್ಪನ್ನಗಳು ಸಿದ್ಧವಾಗಿವೆ.", "bill": "ಬಿಲ್", "collect": "ಉತ್ಪನ್ನಗಳು ಸಿಗುವುದು ಹೇಗೆ",
        "pickup": "FPO ನಲ್ಲಿ ಪಡೆಯಬಹುದು", "delivery": "ನಿಮ್ಮ ಹೊಲಕ್ಕೆ ತಲುಪಿಸಲಾಗುತ್ತದೆ", "explain": "ಇವುಗಳನ್ನು ಹೇಗೆ ಬಳಸಬೇಕು ಎಂದು ತಿಳಿಸಲು ನಿಮಗೆ ಕರೆ ಮಾಡುತ್ತೇವೆ.",
        "thanks": "ನಮ್ಮೊಂದಿಗೆ ಮಾತನಾಡಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು.", "thanks_at": "{t} ಗಂಟೆಗೆ ನಮ್ಮೊಂದಿಗೆ ಮಾತನಾಡಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು.",
        "tried_at": "ನೀವು ಹೇಳಿದಂತೆ {t} ಗಂಟೆಗೆ ಕರೆ ಮಾಡಿದ್ದೆವು, ಆದರೆ ಮಾತನಾಡಲು ಆಗಲಿಲ್ಲ.",
        "weather": "{p}: ಇಂದಿನ ಹವಾಮಾನ", "temp": "ತಾಪಮಾನ", "wind": "ಗಾಳಿ", "rain": "ಮಳೆ ಬರುವ ಸಾಧ್ಯತೆ", "humidity": "ತೇವಾಂಶ",
        "deg": "{x} ರಿಂದ {y} ಡಿಗ್ರಿ ಸೆಲ್ಸಿಯಸ್", "speed": "ಗಂಟೆಗೆ {x} ಕಿ.ಮೀ. ವರೆಗೆ", "pct": "ಶೇಕಡಾ {x}",
        "s_visit": "ನಿಮ್ಮ {c} ಹೊಲದ ಭೇಟಿ", "s_both": "ನಿಮ್ಮ {c} ಹೊಲದ ಭೇಟಿ ಮತ್ತು ಸಲಹೆ", "s_advice": "ನಿಮ್ಮ {c} ಬೆಳೆಗೆ ಸಲಹೆ",
        "s_ready": "ನಿಮ್ಮ ಉತ್ಪನ್ನಗಳು ಸಿದ್ಧವಾಗಿವೆ",
    },
    "te": {
        "hello": "నమస్కారం {n}", "team": "టీమ్ Agrythm", "regards": "ధన్యవాదాలు,", "auto": "ఇది Agrythm నుండి ఆటోమేటిక్ సందేశం.",
        "crop": "పంట", "agronomist": "మా వ్యవసాయ నిపుణులు",
        "tried": "మీకు కాల్ చేశాము, కానీ మాట్లాడలేకపోయాము.", "details": "అందుకే వివరాలు ఇక్కడ పంపుతున్నాము.",
        "visited": "{a} {d}న మీ {c} పొలం చూశారు.", "saw": "పొలంలో చూసినవి", "do": "ఏమి చేయాలి",
        "preparing": "మీ పొలానికి కావాల్సిన సలహా సిద్ధమవుతోంది.",
        "advice": "మీ {c} పంటకు {a} ఇచ్చిన సలహా",
        "follow": "దయచేసి సలహా ప్రకారమే చేయండి. ఏదైనా సందేహం ఉంటే మీ వ్యవసాయ నిపుణులను సంప్రదించండి.",
        "ready": "మీ {c} పంట సలహాలోని ఉత్పత్తులు సిద్ధంగా ఉన్నాయి.", "bill": "బిల్లు", "collect": "ఉత్పత్తులు ఎలా అందుతాయి",
        "pickup": "FPO వద్ద తీసుకోవచ్చు", "delivery": "మీ పొలానికి చేరవేస్తారు", "explain": "వీటిని ఎలా వాడాలో చెప్పడానికి మేము మీకు కాల్ చేస్తాము.",
        "thanks": "మాతో మాట్లాడినందుకు ధన్యవాదాలు.", "thanks_at": "{t} గంటలకు మాతో మాట్లాడినందుకు ధన్యవాదాలు.",
        "tried_at": "మీరు చెప్పినట్లు {t} గంటలకు కాల్ చేశాము, కానీ మాట్లాడలేకపోయాము.",
        "weather": "{p}: ఈ రోజు వాతావరణం", "temp": "ఉష్ణోగ్రత", "wind": "గాలి", "rain": "వర్షం పడే అవకాశం", "humidity": "తేమ",
        "deg": "{x} నుండి {y} డిగ్రీల సెల్సియస్", "speed": "గంటకు {x} కి.మీ. వరకు", "pct": "{x} శాతం",
        "s_visit": "మీ {c} పొలం సందర్శన", "s_both": "మీ {c} పొలం సందర్శన మరియు సలహా", "s_advice": "మీ {c} పంటకు సలహా",
        "s_ready": "మీ ఉత్పత్తులు సిద్ధంగా ఉన్నాయి",
    },
}
_NOBODY = {"", "our agronomist", "your agronomist"}        # no name on record


def local(language) -> str:
    """'hi', 'kn' or 'te'; '' for an English farmer."""
    code = language_code(language)
    return code if code in LOCAL else ""


def crop_word(crop: str, lang: str) -> str:
    c = str(crop or "").strip()
    return W[lang]["crop"] if c.lower() in ("", "crop") else crop_name(c, lang) if crop_name(c, lang) != c.lower() else c


def agronomist_word(name: str, lang: str) -> str:
    return W[lang]["agronomist"] if str(name or "").strip().lower() in _NOBODY else name.strip()


def day_word(text: str, lang: str) -> str:
    """'19 Dec 2026' (or 2026-12-19) -> '19 दिसंबर', 'ಡಿಸೆಂಬರ್ 19', 'డిసెంబర్ 19'. Anything else stays as it is."""
    for form in ("%d %b %Y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(str(text or "").strip(), form)
        except ValueError:
            continue
        month = _MONTHS[lang][d.month - 1]
        return f"{d.day} {month}" if lang == "hi" else f"{month} {d.day}"
    return str(text or "")


def collect_word(text: str, lang: str) -> str:
    """How he gets the products ('It will be delivered to your farm on 2026-12-08'), in his language, with its date."""
    t = str(text or "").strip().rstrip(".")
    if not t:
        return ""
    how = W[lang]["delivery" if "deliver" in t.lower() else "pickup"]
    day = t.rpartition(" on ")[2] if " on " in t else ""
    said = day_word(day, lang) if day else ""
    return f"{how} ({said})" if said else how


def _facts(lang: str, x: dict) -> list[tuple[str, str]]:
    w = W[lang]
    return [(w["temp"], w["deg"].format(x=x["tmin"], y=x["tmax"])), (w["wind"], w["speed"].format(x=x["wind"])),
            (w["rain"], w["pct"].format(x=x["rain"])), (w["humidity"], w["pct"].format(x=x["humidity"]))]


# ---- the WhatsApp or SMS text, with {{1}}, {{2}} ... in the same order as the English template --------------------------------------
def template(kind: str, lang: str) -> str:
    w, v = W[lang], [""] + ["{{%d}}" % i for i in range(1, 9)]
    missed, base = kind.endswith("_missed") and kind != "callback_missed", kind.removesuffix("_missed")
    tried = [w["tried"]] if missed else []
    if kind in ("weather", "missed", "callback_weather", "callback_missed", "weather_only"):
        lead = {"weather": [w["thanks"]], "missed": [w["tried"]], "callback_weather": [w["thanks_at"].format(t=v[8])],
                "callback_missed": [w["tried_at"].format(t=v[8])], "weather_only": []}[kind]
        facts = _facts(lang, dict(tmin=v[3], tmax=v[4], wind=v[5], rain=v[6], humidity=v[7]))
        said = [*lead, w["weather"].format(p=v[2]) + ": " + ", ".join(f"{a} {b}" for a, b in facts) + "."]
    elif base in ("visit", "visit_acknowledgement"):
        said = [*tried, w["visited"].format(a=v[2], c=v[3], d=v[4]), f"{w['saw']}: {v[5]}", w["preparing"]]
    elif base == "visit_summary":
        said = [*tried, w["visited"].format(a=v[2], c=v[3], d=v[4]), f"{w['saw']}: {v[5]}", f"{w['do']}: {v[6]}"]
    elif base == "advisory":
        said = [*tried, f"{w['advice'].format(c=v[2], a=v[3])}: {v[4]}"]
    elif kind == "fpo_ready":
        said = [w["ready"].format(c=v[2]), f"{w['bill']}: Rs {v[3]}. {v[4]}."]
    else:
        raise ValueError(f"unknown message kind {kind!r}")
    return " ".join([w["hello"].format(n=v[1]) + ",", *said, w["team"]])


# ---- the parts of the email: subject, greeting, paragraphs, table, lines, closing ------------------------------------------------------
def weather_email(kind: str, lang: str, name: str, x: dict) -> tuple:
    w = W[lang]
    lead = {"weather": w["thanks"], "missed": w["tried"], "callback_weather": w["thanks_at"].format(t=x["time"]),
            "callback_missed": w["tried_at"].format(t=x["time"]), "weather_only": ""}[kind]
    title = w["weather"].format(p=x["place"])
    return title, w["hello"].format(n=name) + ",", [p for p in (lead, title + ":") if p], _facts(lang, x), [], []


def call_email(kind: str, lang: str, name: str, crop: str, agronomist: str, *, missed: bool, visit_date: str, advice: list[str],
               seen: list[str], bill: str, fulfilment: str, no_call: bool) -> tuple:
    w, c, a = W[lang], crop_word(crop, lang), agronomist_word(agronomist, lang)
    paras, rows, lines, after = [f"{w['tried']} {w['details']}"] if missed else [], [], [], []
    visited = w["visited"].format(a=a, c=c, d=day_word(visit_date, lang))
    if kind == "visit_acknowledgement":
        subject, after = w["s_visit"], [w["preparing"]]
        paras += [visited] + ([w["saw"] + ":"] if seen else [])
        lines = seen
    elif kind == "visit_summary":
        subject, after = w["s_both"], [w["follow"]]
        paras.append(visited)
        lines = ([w["saw"] + ":", *seen] if seen else []) + [w["do"] + ":", *advice]
    elif kind == "advisory":
        subject, after, lines = w["s_advice"], [w["follow"]], advice
        paras.append(w["advice"].format(c=c, a=a) + ":")
    else:
        subject, after = w["s_ready"], [] if no_call else [w["explain"]]
        paras.append(w["ready"].format(c=c))
        rows = [(w["bill"], f"Rs {bill}")] + ([(w["collect"], collect_word(fulfilment, lang))] if fulfilment else [])
    return subject.format(c=c), w["hello"].format(n=name) + ",", paras, rows, lines, after
