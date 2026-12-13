"""What the agent says first when a farmer rings the call-back line. The agent's default opening is the one for calls we place
("I am calling to give you weather information"), which is wrong when the farmer rings us, so each caller gets an opening that
fits what happened today. Sent with the roster as the cohort's initial_bot_message. The name is put in here, not left as a
placeholder. Hindi, Kannada and Telugu wording is a draft until a native speaker has reviewed it (rule 6 in CLAUDE.md)."""
from __future__ import annotations

# kind -> language -> text ({n} is the farmer's name)
_TEXT = {
    "ask": {
        "English": "Hello, welcome to Agrythm weather information. Am I speaking with {n}?",
        "Hindi": "नमस्ते, Agrythm मौसम जानकारी में आपका स्वागत है। क्या मेरी बात {n} से हो रही है?",
        "Kannada": "ನಮಸ್ಕಾರ, Agrythm ಹವಾಮಾನ ಮಾಹಿತಿಗೆ ಸ್ವಾಗತ. ನಾನು {n} ಜೊತೆ ಮಾತಾಡ್ತಿದ್ದೀನಾ?",
        "Telugu": "నమస్కారం, Agrythm వాతావరణ సమాచారానికి స్వాగతం. నేను {n}తోనే మాట్లాడుతున్నానా?",
    },
    "shared": {
        "English": "Hello {n}, we have already shared today's weather with you. The next update will come tomorrow. Thank you, have a good day from Agrythm.",
        "Hindi": "नमस्ते {n}, हमने आज का मौसम आपको पहले ही बता दिया है। अगली जानकारी कल मिलेगी। धन्यवाद, Agrythm की ओर से आपका दिन शुभ हो।",
        "Kannada": "ನಮಸ್ಕಾರ {n}, ಇಂದಿನ ಹವಾಮಾನವನ್ನು ನಾವು ನಿಮಗೆ ಈಗಾಗಲೇ ತಿಳಿಸಿದ್ದೇವೆ. ಮುಂದಿನ ಮಾಹಿತಿ ನಾಳೆ ಸಿಗುತ್ತದೆ. ಧನ್ಯವಾದಗಳು, Agrythm ಕಡೆಯಿಂದ ನಿಮ್ಮ ದಿನ ಶುಭವಾಗಿರಲಿ.",
        "Telugu": "నమస్కారం {n}, ఈ రోజు వాతావరణం గురించి మేము మీకు ఇప్పటికే చెప్పాము. తదుపరి సమాచారం రేపు వస్తుంది. ధన్యవాదాలు, Agrythm తరఫున మీ రోజు శుభంగా ఉండాలి.",
    },
    "declined": {
        "English": "Hello {n}, we noted that you do not need today's weather. The next update will come tomorrow. Thank you, have a good day from Agrythm.",
        "Hindi": "नमस्ते {n}, हमने नोट किया है कि आपको आज का मौसम नहीं चाहिए। अगली जानकारी कल मिलेगी। धन्यवाद, Agrythm की ओर से आपका दिन शुभ हो।",
        "Kannada": "ನಮಸ್ಕಾರ {n}, ನಿಮಗೆ ಇಂದಿನ ಹವಾಮಾನ ಬೇಡ ಎಂದು ನಾವು ಗಮನಿಸಿದ್ದೇವೆ. ಮುಂದಿನ ಮಾಹಿತಿ ನಾಳೆ ಸಿಗುತ್ತದೆ. ಧನ್ಯವಾದಗಳು, Agrythm ಕಡೆಯಿಂದ ನಿಮ್ಮ ದಿನ ಶುಭವಾಗಿರಲಿ.",
        "Telugu": "నమస్కారం {n}, మీకు ఈ రోజు వాతావరణం అవసరం లేదని మేము గమనించాము. తదుపరి సమాచారం రేపు వస్తుంది. ధన్యవాదాలు, Agrythm తరఫున మీ రోజు శుభంగా ఉండాలి.",
    },
    "stopped": {
        "English": "Hello {n}, as you asked, we have stopped the calls. Your Agrythm contact person can change that. Thank you, goodbye.",
        "Hindi": "नमस्ते {n}, आपके कहने पर हमने कॉल बंद कर दिए हैं। आपके Agrythm संपर्क व्यक्ति इसे बदल सकते हैं। धन्यवाद।",
        "Kannada": "ನಮಸ್ಕಾರ {n}, ನೀವು ಹೇಳಿದಂತೆ ನಾವು ಕರೆಗಳನ್ನು ನಿಲ್ಲಿಸಿದ್ದೇವೆ. ನಿಮ್ಮ Agrythm ಸಂಪರ್ಕ ವ್ಯಕ್ತಿ ಇದನ್ನು ಬದಲಾಯಿಸಬಹುದು. ಧನ್ಯವಾದಗಳು.",
        "Telugu": "నమస్కారం {n}, మీరు చెప్పినట్లు మేము కాల్స్ ఆపేశాము. మీ Agrythm సంప్రదింపు వ్యక్తి దీన్ని మార్చగలరు. ధన్యవాదాలు.",
    },
    # ACK-114 (user, 10 Dec 2026): the line is answered by the advisory agent and farmers may ring about anything, so
    # every registered caller is greeted the same way and asked who is speaking; the agent then offers the advisory
    # and today's weather (or follows what it knows about today's weather call)
    "line": {
        "English": "Namaste, thank you for calling Agrythm. Am I speaking with {n}?",
        "Hindi": "नमस्ते, Agrythm को फ़ोन करने के लिए धन्यवाद। क्या मेरी बात {n} से हो रही है?",
        "Kannada": "ನಮಸ್ಕಾರ, Agrythm ಗೆ ಕರೆ ಮಾಡಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ನಾನು {n} ಜೊತೆ ಮಾತಾಡ್ತಿದ್ದೀನಾ?",
        "Telugu": "నమస్కారం, Agrythm కి కాల్ చేసినందుకు ధన్యవాదాలు. నేను {n}తోనే మాట్లాడుతున్నానా?",
    },
    # guardrail GR-01 (Agrythm_Connect_Guardrails_v3, 9 Dec 2026): a warm welcome and an offer to register, never "this
    # number is only for registered farmers"; the agent then takes the name, village and crop (weather agent v26)
    "unknown": {
        "English": "Namaste, and thank you for calling Agrythm. I don't see this number registered with us yet, but no worries at all. Would you like to register? Just tell me your name, village and crop, and our team will help you get started.",
        "Hindi": "नमस्ते, Agrythm को फ़ोन करने के लिए धन्यवाद। यह नंबर अभी हमारे पास रजिस्टर नहीं है, लेकिन कोई बात नहीं। क्या आप रजिस्टर करना चाहेंगे? बस अपना नाम, गाँव और फ़सल बताइए, हमारी टीम आपकी मदद करेगी।",
        "Kannada": "ನಮಸ್ಕಾರ, Agrythm ಗೆ ಕರೆ ಮಾಡಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. ಈ ನಂಬರ್ ಇನ್ನೂ ನಮ್ಮಲ್ಲಿ ರಿಜಿಸ್ಟರ್ ಆಗಿಲ್ಲ, ಆದರೆ ಪರವಾಗಿಲ್ಲ. ನೀವು ರಿಜಿಸ್ಟರ್ ಮಾಡಿಕೊಳ್ಳಲು ಇಷ್ಟಪಡುತ್ತೀರಾ? ನಿಮ್ಮ ಹೆಸರು, ಊರು ಮತ್ತು ಬೆಳೆ ಹೇಳಿ, ನಮ್ಮ ತಂಡ ನಿಮಗೆ ಸಹಾಯ ಮಾಡುತ್ತದೆ.",
        "Telugu": "నమస్కారం, Agrythm కి కాల్ చేసినందుకు ధన్యవాదాలు. ఈ నంబర్ ఇంకా మా దగ్గర రిజిస్టర్ కాలేదు, కానీ పర్వాలేదు. మీరు రిజిస్టర్ చేసుకోవాలనుకుంటున్నారా? మీ పేరు, ఊరు మరియు పంట చెప్పండి, మా టీమ్ మీకు సహాయం చేస్తుంది.",
    },
}
# no honorific ("ji", "avare", "garu") after any name (user, 9 Dec 2026): the name as it is
_ENDING = {"Hindi": "{}", "Kannada": "{}", "Telugu": "{}", "English": "{}"}                 # addressing someone
_ENDING_WITH = {"Hindi": "{}", "Kannada": "{}", "Telugu": "{}", "English": "{}"}            # "speaking with {n}"
_KIND = {"completed": "shared", "declined": "declined", "stopped": "stopped", "unregistered": "unknown"}


def inbound_opening(state: str, language_name: str, name: str = "", general: bool = False) -> str:
    """The first thing said to a caller in this state. state is a _caller_state value ('callback 14:15', 'missed', ... all
    mean 'ask who is speaking'); an unknown or unregistered number is welcomed and offered registration (GR-01)."""
    kind = _KIND.get(state.split(" ")[0].split("|")[0], "ask")
    if general and kind in ("ask", "shared", "declined"):  # ACK-114: the advisory agent answers every registered caller
        kind = "line"
    language = language_name if language_name in _ENDING else "English"
    if kind != "unknown" and not name.strip():
        kind = "unknown"                                   # no name to speak to: never greet someone as if they were known
    text = _TEXT[kind][language]
    ending = (_ENDING_WITH if kind in ("ask", "line") else _ENDING)[language]
    return text.replace("{n}", ending.format(name.strip()))
