"""What a farmer hears about the consultation service besides the answer itself, in every farmer language, and the check
that keeps risky advice away from the voice.

The wording is a draft until a native speaker has read it, like the other call texts. It never claims to be human.

needs_agronomist() reads the question, unsafe_answer() reads what Gemini wrote. Both lean to the safe side: a question sent
to the agronomist without need costs a little time, a made-up dose can cost a crop (safety decision, 18 Dec 2026)."""
from __future__ import annotations

import re
import unicodedata
from datetime import date

from .advisory_guardrail import _CHEM_SUFFIX_RE, _FORMULATION_RE

LANGUAGE_NAMES = {"hi": "Hindi", "kn": "Kannada", "te": "Telugu", "en": "English"}
_CODES = {**{k: k for k in LANGUAGE_NAMES}, **{v.lower(): k for k, v in LANGUAGE_NAMES.items()}}
_MONTHS = {
    "en": "January February March April May June July August September October November December".split(),
    "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
    "kn": "ಜನವರಿ ಫೆಬ್ರವರಿ ಮಾರ್ಚ್ ಏಪ್ರಿಲ್ ಮೇ ಜೂನ್ ಜುಲೈ ಆಗಸ್ಟ್ ಸೆಪ್ಟೆಂಬರ್ ಅಕ್ಟೋಬರ್ ನವೆಂಬರ್ ಡಿಸೆಂಬರ್".split(),
    "te": "జనవరి ఫిబ్రవరి మార్చి ఏప్రిల్ మే జూన్ జూలై ఆగస్టు సెప్టెంబర్ అక్టోబర్ నవంబర్ డిసెంబర్".split(),
}

SAY = {
    "en": {
        "plan": "{name}: {price} rupees a month for {n} consultations",
        "no_plan": "Farming advice on a call is for farmers with a plan. With a plan you can ask about crops, seeds and farm planning. The plans are: {plans}.",
        "limit": "You have used all {n} consultations of your {plan} plan for this month.{upgrade} Your consultations start again on {day}.",
        "upgrade": " If you would like more, you can move to the {name} plan: {n} consultations for {price} rupees a month.",
        "agronomist": "An agronomist should look at this question. I have passed it on, and our agronomist will get back to you. "
                      "Please wait for their advice before you spray or apply anything.",
        "failed": "I could not get a full answer just now. I have passed your question to our agronomist, who will get back to you.",
        "again": "Sorry, could you please say your question once more?",
        "unavailable": "I am not able to open the advice service for this number right now. Our team will look into it.",
    },
    "hi": {
        "plan": "{name}: महीने के {price} रुपये में {n} सलाह",
        "no_plan": "फ़ोन पर खेती की सलाह प्लान लेने वाले किसानों के लिए है। प्लान के साथ आप फसल, बीज और खेती की योजना के बारे में पूछ सकते हैं। प्लान ये हैं: {plans}।",
        "limit": "आपके {plan} प्लान की इस महीने की सभी {n} सलाह पूरी हो चुकी हैं।{upgrade} {day} से आप फिर सलाह ले सकते हैं।",
        "upgrade": " अगर आपको और सलाह चाहिए, तो आप {name} प्लान ले सकते हैं: महीने के {price} रुपये में {n} सलाह।",
        "agronomist": "यह सवाल कृषि विशेषज्ञ को देखना चाहिए। आपका सवाल उन तक पहुँचा दिया गया है, वे आपको जवाब देंगे। "
                      "उनकी सलाह मिलने तक कृपया कुछ भी न छिड़कें और न डालें।",
        "failed": "अभी पूरा जवाब नहीं मिल पाया। आपका सवाल हमारे कृषि विशेषज्ञ तक पहुँचा दिया गया है, वे आपको जवाब देंगे।",
        "again": "माफ़ कीजिए, क्या आप अपना सवाल एक बार फिर बता सकते हैं?",
        "unavailable": "इस नंबर के लिए सलाह सेवा अभी नहीं खुल पा रही है। हमारी टीम इसे देखेगी।",
    },
    "kn": {
        "plan": "{name}: ತಿಂಗಳಿಗೆ {price} ರೂಪಾಯಿಗೆ {n} ಸಲಹೆಗಳು",
        "no_plan": "ಫೋನ್‌ನಲ್ಲಿ ಕೃಷಿ ಸಲಹೆ ಪ್ಲಾನ್ ಪಡೆದ ರೈತರಿಗಾಗಿ ಇದೆ. ಪ್ಲಾನ್ ಇದ್ದರೆ ಬೆಳೆ, ಬೀಜ ಮತ್ತು ಕೃಷಿ ಯೋಜನೆಯ ಬಗ್ಗೆ ಕೇಳಬಹುದು. ಪ್ಲಾನ್‌ಗಳು ಹೀಗಿವೆ: {plans}.",
        "limit": "ನಿಮ್ಮ {plan} ಪ್ಲಾನ್‌ನ ಈ ತಿಂಗಳ ಎಲ್ಲಾ {n} ಸಲಹೆಗಳು ಮುಗಿದಿವೆ.{upgrade} {day} ರಿಂದ ನೀವು ಮತ್ತೆ ಸಲಹೆ ಪಡೆಯಬಹುದು.",
        "upgrade": " ಇನ್ನೂ ಹೆಚ್ಚು ಸಲಹೆಗಳು ಬೇಕಿದ್ದರೆ {name} ಪ್ಲಾನ್ ಪಡೆಯಬಹುದು: ತಿಂಗಳಿಗೆ {price} ರೂಪಾಯಿಗೆ {n} ಸಲಹೆಗಳು.",
        "agronomist": "ಈ ಪ್ರಶ್ನೆಯನ್ನು ಕೃಷಿ ತಜ್ಞರು ನೋಡಬೇಕು. ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ಅವರಿಗೆ ತಲುಪಿಸಿದ್ದೇವೆ, ಅವರು ನಿಮಗೆ ಉತ್ತರ ನೀಡುತ್ತಾರೆ. "
                      "ಅವರ ಸಲಹೆ ಸಿಗುವವರೆಗೆ ದಯವಿಟ್ಟು ಏನನ್ನೂ ಸಿಂಪಡಿಸಬೇಡಿ ಅಥವಾ ಹಾಕಬೇಡಿ.",
        "failed": "ಈಗ ಪೂರ್ಣ ಉತ್ತರ ಸಿಗಲಿಲ್ಲ. ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ನಮ್ಮ ಕೃಷಿ ತಜ್ಞರಿಗೆ ತಲುಪಿಸಿದ್ದೇವೆ, ಅವರು ನಿಮಗೆ ಉತ್ತರ ನೀಡುತ್ತಾರೆ.",
        "again": "ಕ್ಷಮಿಸಿ, ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ಇನ್ನೊಮ್ಮೆ ಹೇಳುತ್ತೀರಾ?",
        "unavailable": "ಈ ಸಂಖ್ಯೆಗೆ ಸಲಹೆ ಸೇವೆಯನ್ನು ಈಗ ತೆರೆಯಲು ಆಗುತ್ತಿಲ್ಲ. ನಮ್ಮ ತಂಡ ಇದನ್ನು ನೋಡುತ್ತದೆ.",
    },
    "te": {
        "plan": "{name}: నెలకు {price} రూపాయలకు {n} సలహాలు",
        "no_plan": "ఫోన్‌లో వ్యవసాయ సలహా ప్లాన్ తీసుకున్న రైతుల కోసం. ప్లాన్ ఉంటే పంటలు, విత్తనాలు, సాగు ప్రణాళిక గురించి అడగవచ్చు. ప్లాన్‌లు ఇవి: {plans}.",
        "limit": "మీ {plan} ప్లాన్‌లో ఈ నెల {n} సలహాలు అన్నీ పూర్తయ్యాయి.{upgrade} {day} నుండి మీరు మళ్ళీ సలహా పొందవచ్చు.",
        "upgrade": " ఇంకా సలహాలు కావాలంటే {name} ప్లాన్ తీసుకోవచ్చు: నెలకు {price} రూపాయలకు {n} సలహాలు.",
        "agronomist": "ఈ ప్రశ్నను వ్యవసాయ నిపుణులు చూడాలి. మీ ప్రశ్నను వారికి పంపించాము, వారు మీకు సమాధానం ఇస్తారు. "
                      "వారి సలహా వచ్చే వరకు దయచేసి ఏదీ పిచికారీ చేయవద్దు, వేయవద్దు.",
        "failed": "ఇప్పుడు పూర్తి సమాధానం దొరకలేదు. మీ ప్రశ్నను మా వ్యవసాయ నిపుణులకు పంపించాము, వారు మీకు సమాధానం ఇస్తారు.",
        "again": "క్షమించండి, మీ ప్రశ్నను మరోసారి చెప్పగలరా?",
        "unavailable": "ఈ నంబర్‌కు సలహా సేవను ఇప్పుడు తెరవలేకపోతున్నాము. మా బృందం దీన్ని చూస్తుంది.",
    },
}


def language_code(value) -> str:
    """'Kannada', 'kn' or 'kn-IN' -> 'kn'; '' when it is not a farmer language."""
    return _CODES.get(str(value or "").strip().lower().split("-")[0], "")


def day_text(d: date, lang: str) -> str:
    return f"{d.day} {_MONTHS[lang][d.month - 1]}"


def plans_text(plans: list[dict], lang: str) -> str:
    return ", ".join(SAY[lang]["plan"].format(name=p["name"], price=p["price_inr"], n=p["consultations"]) for p in plans)


# ---- what only an agronomist may answer ----------------------------------------------------------------------------------
def _same(text) -> str:
    """One way of writing: Indian letters with a dot can be one sign or two, and invisible joiners split a word."""
    return unicodedata.normalize("NFC", str(text or "")).replace("\u200c", "").replace("\u200d", "")


def _words(pattern: str) -> re.Pattern:
    return re.compile(_same(pattern), re.I)


_RISKY = _words(
    # English, and how the words are often written in English letters
    r"\b(?:pesticides?|insecticides?|fungicides?|herbicides?|weedicides?|chemicals?|spray(?:s|ed|ing)?|dos(?:e|es|age)|poison\w*|"
    r"diseases?|pests?|insects?|worms?|borers?|aphids?|thrips|mites?|whitefl(?:y|ies)|fung(?:us|al|i)|infect\w*|blight|wilt\w*|"
    r"rot(?:s|ting|ten)?|mildew|virus\w*|rust|lesions?|spots?|yellowing|yellow(?:ish)? leaves|curl(?:s|ed|ing)?|dying|medicines?|"
    r"leaves (?:are |is |have )?(?:turn\w* |turned )?(?:yellow|brown|black|dry\w*)|"
    r"dawai?|davai|keetnashak|rog|beemari|bimari|keeda|keede|roga|aushadhi?|oushadhi?|hula|mandu|tegulu|purugu\w*)\b"
    r"|कीटनाशक|दवा|औषध|छिड़क|छिड़का|स्प्रे|रोग|बीमारी|कीट|कीड़|इल्ली|फफूंद|फफूँद|खुराक|डोज|डोस|पीले पड़|पीली पड़|पीला पड़|"
    r"पत्ते पीले|पत्तियाँ पीली|पत्तियां पीली|धब्बे|मुरझा|सड़(?!क)"
    r"|ಕೀಟ|ಔಷಧ|ಸಿಂಪಡ|ಸಿಂಪರಣ|ಸ್ಪ್ರೇ|ರೋಗ|ಹುಳು|ಹುಳ|ಶಿಲೀಂಧ್ರ|ಡೋಸ್|ಹಳದಿ|ಚುಕ್ಕೆ|ಬಾಡು|ಬಾಡಿ(?!ಗೆ)|ಕೊಳೆ|ಒಣಗುತ್ತ"
    r"|పురుగు|మందు|పిచికారీ|స్ప్రే|తెగులు|రోగ|కీటక|శిలీంధ్ర|డోస్|మోతాదు|పసుపు రంగు|పసుపుగా|మచ్చలు|వాడిపో|కుళ్ళ|కుళ్ల|ఎండిపో")
# "which seed resists disease?" is a seed question: Gemini may answer it (its answer is still checked)
_RESISTANT = _words(r"resist|toleran|प्रतिरोध|रोधी|ನಿರೋಧಕ|ತಡೆದುಕೊಳ್ಳುವ|నిరోధక|తట్టుకునే")
_AMOUNT = _words(
    r"\b(?:ml|millilit\w+|gm|gms|gram\w*|cc|ppm)\b|\d\s*g\b|\bdos(?:e|es|age)\b|मिली|मि\.ली|ग्राम|ಮಿಲಿ|ಮಿ\.ಲೀ|ಗ್ರಾಂ|ಗ್ರಾಮ್|మిల్లీ|మి\.లీ|గ్రాము")
_GRAM_CROP = _words(r"\b(?:red|green|black|bengal|horse)[ -]?grams?\b")        # crops, not an amount in grams
_KILO = _words(r"\d\s*(?:kgs?|kilos?|kilograms?|bags?|किलो|किग्रा|बोरी|ಕೆ\.?ಜಿ|ಕಿಲೋ|ಚೀಲ|కిలో|కేజీ|బస్తా)")
_FERTILISER = _words(
    r"\b(?:urea|dap|mop|npk|ssp|potash|fertili[sz]ers?|nitrogen|phosph\w+|zinc|boron|sulph\w+)\b|यूरिया|डीएपी|पोटाश|उर्वरक|खाद|"
    r"ಯೂರಿಯಾ|ಡಿಎಪಿ|ಪೊಟ್ಯಾಶ್|ರಸಗೊಬ್ಬರ|యూరియా|డీఏపీ|పొటాష్|ఎరువు")
_SEED = _words(r"\bseeds?\b|बीज|ಬೀಜ|విత్తన")
_TREAT = _words(
    r"\b(?:treat\w*|coat\w*|mix\w*|dissolv\w*|spray\w*|per (?:litre|liter|kg|kilo|pump|tank))\b|उपचार|प्रति किलो|प्रति लीटर|छिड़क|"
    r"ಉಪಚಾರ|ಬೀಜೋಪಚಾರ|ಪ್ರತಿ ಕೆಜಿ|ಪ್ರತಿ ಲೀಟರ್|ಸಿಂಪಡ|శుద్ధి|కిలోకు|లీటరుకు|లీటర్కు|పిచికారీ")
_PRODUCT = _words(
    r"\b(?:neem oil|captan|thiram|carbendazim|metalaxyl|copper oxychloride|bordeaux|sulphur dust|glyphosate|atrazine|pendimethalin|"
    r"paraquat|monocrotophos|chlorpyri\w+|malathion|cypermethrin|acephate|emamectin|spinosad|trichoderma|pseudomonas|streptocycline)\b")


def needs_agronomist(question: str) -> bool:
    """Pesticides, doses, pests, diseases and their signs: these go to the agronomist without asking Gemini."""
    q = _GRAM_CROP.sub("pulse", _same(question))
    if _PRODUCT.search(q) or _CHEM_SUFFIX_RE.search(q.lower()) or (_AMOUNT.search(q) and not _SEED.search(q)):
        return True
    return bool(_RISKY.search(q)) and (not _RESISTANT.search(q) or bool(_AMOUNT.search(q)))


def unsafe_answer(text: str) -> str:
    """Why this answer must not be spoken, or ''. An amount of any product, or the name of a pesticide, is never said
    without approved advice. How much seed to sow, spacing and water are planning, and are allowed."""
    text = _GRAM_CROP.sub("pulse", _same(text))
    low = text.lower()
    if _PRODUCT.search(low) or _CHEM_SUFFIX_RE.search(low) or _FORMULATION_RE.search(text):
        return "it names a pesticide"
    for part in re.split(r"(?<!\d)[.!?।;\n]+(?!\d)", low):
        if _AMOUNT.search(part) and (not _SEED.search(part) or _TREAT.search(part)):
            return "it gives an amount of a product"
        if _KILO.search(part) and _FERTILISER.search(part):
            return "it gives an amount of a fertiliser"
    return ""
