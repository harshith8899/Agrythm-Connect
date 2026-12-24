"""Builds the written message (email) that follows a call. Pure: farmer name, place, weather and situation in, text out.

Decided 5 Nov 2026 (docs/DECISIONS.md): a fixed template with the four weather facts and no free text from the call. Sent
after a successful call, and after the last failed attempt or an unanswered or missed callback. WhatsApp and SMS could not
be used, so email carries it (15 Nov 2026); the template is English for every farmer. Farmers are our customers, so the
wording is polite, professional and short. The subject and the lead-in line change with the situation, see KINDS. Each message has a plain-text version and an HTML version with the Agrythm logo (sent as the inline image LOGO_CID).
"""
from __future__ import annotations

from html import escape

from . import message_words as mw

KIND_WEATHER = "weather"                      # the call went through: the weather facts
KIND_MISSED = "missed"                        # every attempt of the day went unanswered: we tried, plus the weather
KIND_CALLBACK_WEATHER = "callback_weather"    # the call the farmer asked for went through: the weather facts
KIND_CALLBACK_MISSED = "callback_missed"      # we called at the time the farmer asked for, nobody answered, no more chances
KIND_WEATHER_ONLY = "weather_only"            # no call: weather calls are off in Settings, the message goes instead

KINDS = (KIND_WEATHER, KIND_MISSED, KIND_CALLBACK_WEATHER, KIND_CALLBACK_MISSED, KIND_WEATHER_ONLY)

LOGO_CID = "agrythm-logo"                     # <img src="cid:agrythm-logo"> in the HTML; the sender attaches the picture

_SUBJECT = {
    KIND_WEATHER: "Weather update for {place}",
    KIND_MISSED: "Weather update for {place} (we tried to call you)",
    KIND_CALLBACK_WEATHER: "Weather update for {place}",
    KIND_CALLBACK_MISSED: "Weather update for {place} (missed call at {time})",
    KIND_WEATHER_ONLY: "Weather update for {place}",
}

# one short lead-in per situation, straight to the point
_LEAD = {
    KIND_WEATHER: "Thank you for speaking with us today. Here is today's weather update for {place}:",
    KIND_MISSED: "We tried to call you today but unfortunately could not reach you. Here is today's weather update for {place}:",
    KIND_CALLBACK_WEATHER: "Thank you for speaking with us at {time}. Here is today's weather update for {place}:",
    KIND_CALLBACK_MISSED: "We tried to call you back at {time}, as you requested, but unfortunately could not reach you. "
                          "Here is today's weather update for {place}:",
    KIND_WEATHER_ONLY: "Here is today's weather update for {place}:",
}

_SIGNOFF = ("Regards,", "Team Agrythm")
_FOOTER = "This is an automated message from Agrythm."

_FACTS = (("Temperature", "{tmin} to {tmax} degrees Celsius"), ("Wind speed", "up to {wind} km/h"),
          ("Chance of rain", "{rain} percent"), ("Humidity", "{humidity} percent"))

# the logo is teal and green: the page uses the same two colours
_TEAL, _GREEN, _INK, _MUTED, _BG = "#0f8f8a", "#1c6b4a", "#1f2937", "#6b7280", "#f3f7f6"


def _num(v) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return str(int(f)) if f.is_integer() else f"{f:.1f}"


def _fields(name: str, place: str, weather: dict, callback_time: str) -> dict:
    return dict(name=name, place=place, time=callback_time, tmin=_num(weather.get("temp_min")),
                tmax=_num(weather.get("temp_max")), wind=_num(weather.get("wind")), rain=_num(weather.get("rain")),
                humidity=_num(weather.get("humidity")))


def build_email(name: str, place: str, weather: dict, kind: str, callback_time: str = "",
                language: str = "en") -> tuple[str, str, str]:
    """(subject, plain text, html). weather: temp_min, temp_max, wind, rain, humidity as saved with the call result.
    callback_time: the time the farmer asked to be called, in 24-hour form such as 14:15 (callback kinds only).
    Only the four weather facts: no advice and nothing the farmer said on the call."""
    if kind not in KINDS:
        raise ValueError(f"unknown message kind {kind!r}")
    f = _fields(name, place, weather, callback_time)
    if lang := mw.local(language):
        return _local_email(lang, *mw.weather_email(kind, lang, name, f))
    greeting = f"Dear {name},"
    lead = _LEAD[kind].format(**f)
    facts = [(label, value.format(**f)) for label, value in _FACTS]
    subject = _SUBJECT[kind].format(**f)

    text = "\n".join([greeting, "", lead, *(f"- {label}: {value}" for label, value in facts), "", *_SIGNOFF, "", _FOOTER])

    e = escape
    rows = "".join(
        f'<tr><td style="padding:10px 16px;font-size:14px;color:{_MUTED};border-top:1px solid #e3ece9">{e(label)}</td>'
        f'<td style="padding:10px 16px;font-size:15px;font-weight:600;color:{_INK};border-top:1px solid #e3ece9" align="right">{e(value)}</td></tr>'
        for label, value in facts)
    html = (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>'
        f'<body style="margin:0;padding:0;background:{_BG};font-family:Segoe UI,Helvetica,Arial,sans-serif">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_BG}"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" width="560" cellpadding="0" cellspacing="0" style="max-width:560px;width:100%;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e3ece9">'
        f'<tr><td style="padding:22px 28px;border-bottom:4px solid {_TEAL}"><table role="presentation" cellpadding="0" cellspacing="0"><tr>'
        f'<td><img src="cid:{LOGO_CID}" width="56" height="56" alt="Agrythm" style="display:block;border:0"></td>'
        f'<td style="padding-left:14px;font-size:22px;font-weight:700;color:{_GREEN};letter-spacing:.3px">Agrythm</td></tr></table></td></tr>'
        '<tr><td style="padding:28px">'
        f'<p style="margin:0 0 14px;font-size:16px;font-weight:600;color:{_INK}">{e(greeting)}</p>'
        f'<p style="margin:0 0 14px;font-size:15px;line-height:1.6;color:{_INK}">{e(lead)}</p>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 20px;background:{_BG};border-radius:10px;border:1px solid #e3ece9">{rows}</table>'
        f'<p style="margin:0;font-size:15px;line-height:1.5;color:{_INK}">{e(_SIGNOFF[0])}<br><strong style="color:{_GREEN}">{e(_SIGNOFF[1])}</strong></p>'
        '</td></tr>'
        f'<tr><td style="padding:14px 28px;background:{_BG};font-size:12px;color:{_MUTED};text-align:center">{e(_FOOTER)}</td></tr>'
        '</table></td></tr></table></body></html>')
    return subject, text, html


def has_full_weather(weather: dict) -> bool:
    return all(weather.get(k) not in (None, "") for k in ("temp_min", "temp_max", "wind", "rain", "humidity"))


# -- WhatsApp (ACK-71): the same facts as the email, as the values of an approved template ------------------------------
# Template text to submit (Utility category). {{1}} name, {{2}} place, {{3}} to {{7}} the weather, {{8}} the callback time.
WHATSAPP_TEMPLATE_TEXT = {      # minimal: a greeting and only the facts (user, 15 Dec 2026)
    KIND_WEATHER: "Namaste {{1}}, thank you for the call. Weather today in {{2}}: {{3}} to {{4}} C, wind {{5}} km/h, "
                  "rain chance {{6}} percent, humidity {{7}} percent. Team Agrythm",
    KIND_MISSED: "Namaste {{1}}, we could not reach you today. Weather today in {{2}}: {{3}} to {{4}} C, wind {{5}} km/h, "
                 "rain chance {{6}} percent, humidity {{7}} percent. Team Agrythm",
    KIND_CALLBACK_WEATHER: "Namaste {{1}}, thank you for the call at {{8}}. Weather today in {{2}}: {{3}} to {{4}} C, wind "
                           "{{5}} km/h, rain chance {{6}} percent, humidity {{7}} percent. Team Agrythm",
    KIND_CALLBACK_MISSED: "Namaste {{1}}, we called at {{8}} as asked but could not reach you. Weather today in {{2}}: {{3}} "
                          "to {{4}} C, wind {{5}} km/h, rain chance {{6}} percent, humidity {{7}} percent. Team Agrythm",
    KIND_WEATHER_ONLY: "Namaste {{1}}, weather today in {{2}}: {{3}} to {{4}} C, wind {{5}} km/h, rain chance {{6}} "
                       "percent, humidity {{7}} percent. Team Agrythm",
}


def whatsapp_values(name: str, place: str, weather: dict, kind: str, callback_time: str = "") -> list[str]:
    """The template's variables in order ({{1}}, {{2}}, ...), for WHATSAPP_TEMPLATE_TEXT[kind]. Only the weather facts."""
    if kind not in KINDS:
        raise ValueError(f"unknown message kind {kind!r}")
    f = _fields(name, place, weather, callback_time)
    values = [f["name"], f["place"], f["tmin"], f["tmax"], f["wind"], f["rain"], f["humidity"]]
    if kind in (KIND_CALLBACK_WEATHER, KIND_CALLBACK_MISSED):
        values.append(f["time"])
    return [str(v) for v in values]


# -- WhatsApp after the Trust AI calls (visit acknowledgement and advisory), real farmers only ----------------------------
KIND_VISIT = "visit_acknowledgement"
KIND_ADVISORY = "advisory"
KIND_FPO_READY = "fpo_ready"                  # ACK-118: after the products-ready call
KIND_VISIT_SUMMARY = "visit_summary"          # after the one evening call: what was seen and what to do (CEO, 17 Dec 2026)
# ACK-112: nobody answered any try of the call: the same information, after "we tried to call you" (user, 24 Dec 2026)
KIND_VISIT_MISSED, KIND_ADVISORY_MISSED, KIND_VISIT_SUMMARY_MISSED = "visit_missed", "advisory_missed", "visit_summary_missed"
MISSED_OF = {KIND_VISIT: KIND_VISIT_MISSED, KIND_ADVISORY: KIND_ADVISORY_MISSED, KIND_VISIT_SUMMARY: KIND_VISIT_SUMMARY_MISSED}
_ANSWERED_OF = {m: k for k, m in MISSED_OF.items()}         # the message whose information and values it carries
TRUST_AI_TEMPLATE_TEXT = {
    # {{1}} name, {{2}} crop, {{3}} bill in rupees, {{4}} pickup or delivery in plain words
    KIND_FPO_READY: "Namaste {{1}}, the products for your {{2}} advisory are ready. Bill: Rs {{3}}. {{4}}. Team Agrythm",
    # {{1}} name, {{2}} agronomist, {{3}} crop, {{4}} visit date, {{5}} what was seen (a visit call goes only with some)
    KIND_VISIT: "Namaste {{1}}, {{2}} visited your {{3}} field on {{4}}. What we saw: {{5}} Your advisory is being "
                "prepared. Team Agrythm",
    # {{1}} name, {{2}} agronomist, {{3}} crop, {{4}} visit date, {{5}} what was seen, {{6}} the approved advice
    KIND_VISIT_SUMMARY: "Namaste {{1}}, {{2}} visited your {{3}} field on {{4}}. What we saw: {{5}} What to do: {{6}} "
                        "Team Agrythm",
    # {{1}} name, {{2}} crop, {{3}} agronomist, {{4}} the approved advisory (products and doses, or the advice)
    KIND_ADVISORY: "Namaste {{1}}, the advisory for your {{2}} crop from {{3}}: {{4}} Team Agrythm",
    # the same values as the three above
    KIND_VISIT_MISSED: "Namaste {{1}}, we tried to call you but could not reach you. {{2}} visited your {{3}} field on "
                       "{{4}}. What we saw: {{5}} Your advisory is being prepared. Team Agrythm",
    KIND_VISIT_SUMMARY_MISSED: "Namaste {{1}}, we tried to call you but could not reach you. {{2}} visited your {{3}} "
                               "field on {{4}}. What we saw: {{5}} What to do: {{6}} Team Agrythm",
    KIND_ADVISORY_MISSED: "Namaste {{1}}, we tried to call you but could not reach you. The advisory for your {{2}} crop "
                          "from {{3}}: {{4}} Team Agrythm",
}

# every farmer message as an approved WhatsApp template (Utility, English), names as created on Meta (15 Dec 2026)
FARMER_TEMPLATES = {
    KIND_WEATHER: "agrythm_weather_update", KIND_MISSED: "agrythm_weather_missed_call",
    KIND_CALLBACK_WEATHER: "agrythm_weather_callback", KIND_CALLBACK_MISSED: "agrythm_weather_callback_missed",
    KIND_WEATHER_ONLY: "agrythm_weather_today", KIND_VISIT: "agrythm_visit_observations",
    KIND_ADVISORY: "agrythm_crop_advisory", KIND_FPO_READY: "agrythm_products_ready",
    KIND_VISIT_SUMMARY: "agrythm_visit_summary",
    KIND_VISIT_MISSED: "agrythm_visit_missed_call", KIND_ADVISORY_MISSED: "agrythm_advisory_missed_call",
    KIND_VISIT_SUMMARY_MISSED: "agrythm_summary_missed_call",
}
FARMER_TEMPLATE_TEXT = {**WHATSAPP_TEMPLATE_TEXT, **TRUST_AI_TEMPLATE_TEXT}
_W = ["Ravi", "Halbarga", "21", "33", "12", "20", "55"]
FARMER_SAMPLES = {     # example values Meta asks for when a template is submitted
    KIND_WEATHER: _W, KIND_MISSED: _W, KIND_WEATHER_ONLY: _W,
    KIND_CALLBACK_WEATHER: _W + ["5:00 PM"], KIND_CALLBACK_MISSED: _W + ["5:00 PM"],
    KIND_VISIT: ["Ravi", "Chetan Dabke", "Watermelon", "19 Dec 2026", "Leaf spots on a few plants; fruit setting well."],
    KIND_VISIT_SUMMARY: ["Ravi", "Chetan Dabke", "Watermelon", "19 Dec 2026",
                         "Plot 190/8: Leaf spots on a few plants. Plot 190/7: Fruit setting well.",
                         "Plot 190/8: Mancozeb 75% WP, 2.5 g per litre, spray on the leaves."],
    KIND_ADVISORY: ["Ravi", "Ginger", "Chetan Dabke", "1. Mancozeb 75% WP; 2.5 g per litre; spray on the leaves."],
    KIND_FPO_READY: ["Ravi", "Ginger", "1250", "Ready to pick up at the FPO"],
}
FARMER_SAMPLES.update({m: FARMER_SAMPLES[k] for k, m in MISSED_OF.items()})


def template_text(kind: str, language: str = "en") -> str:
    """The template in the farmer's language (user, 24 Dec 2026: every message goes in his language)."""
    lang = mw.local(language)
    return mw.template(kind, lang) if lang else FARMER_TEMPLATE_TEXT[kind]


def filled_text(kind: str, values: list[str], language: str = "en") -> str:
    """The template's text with its values: what an SMS says when the farmer has no WhatsApp."""
    text = template_text(kind, language)
    for i, v in enumerate(values, 1):
        text = text.replace("{{%d}}" % i, str(v))
    return text


def _one_line(text: str, limit: int) -> str:
    """WhatsApp template values may not hold line breaks, tabs or long runs of spaces: one tidy line, cut to the limit."""
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[: limit - 3].rstrip() + "..."


def trust_ai_whatsapp_values(kind: str, name: str, crop: str, agronomist: str, visit_date: str = "",
                             advisory_text: str = "", bill_amount: str = "", fulfilment_text: str = "",
                             observations: str = "", language: str = "en") -> list[str]:
    """The template's variables in order, for TRUST_AI_TEMPLATE_TEXT[kind]. The advisory text is the approved one only."""
    crop, agronomist = crop or "crop", agronomist or "your agronomist"
    kind = _ANSWERED_OF.get(kind, kind)
    if lang := mw.local(language):
        crop, agronomist = mw.crop_word(crop, lang), mw.agronomist_word(agronomist, lang)
        visit_date, fulfilment_text = mw.day_word(visit_date, lang), mw.collect_word(fulfilment_text, lang)
    if kind == KIND_FPO_READY:
        if not str(bill_amount or "").strip():
            raise ValueError("no bill to send")
        return [_one_line(name, 60), _one_line(crop, 40), _one_line(bill_amount, 12),
                _one_line(str(fulfilment_text or "").rstrip("."), 120)]
    if kind in (KIND_VISIT, KIND_VISIT_SUMMARY):
        if not str(observations or "").strip():
            raise ValueError("no observations to send")
        head = [_one_line(name, 60), _one_line(agronomist, 60), _one_line(crop, 40), _one_line(visit_date, 20)]
        if kind == KIND_VISIT:
            return head + [_one_line(observations, 600)]
        if not str(advisory_text or "").strip():
            raise ValueError("no approved advisory to send")
        return head + [_one_line(observations, 400), _one_line(advisory_text, 600)]
    if kind == KIND_ADVISORY:
        if not str(advisory_text or "").strip():
            raise ValueError("no approved advisory to send")
        return [_one_line(name, 60), _one_line(crop, 40), _one_line(agronomist, 60), _one_line(advisory_text, 700)]
    raise ValueError(f"unknown message kind {kind!r}")


# -- the same messages by email (ACK-118: until SMS or WhatsApp is set up) ------------------------------------------------
def _page(greeting: str, paragraphs: list[str], rows: list[tuple[str, str]], lines: list[str], after: list[str],
          signoff: tuple[str, str] = _SIGNOFF, footer: str = _FOOTER) -> str:
    """The Agrythm email page: logo, greeting, paragraphs, an optional table of facts, optional plain lines (the advisory
    steps), closing paragraphs and the sign-off. Every value is escaped."""
    e = escape
    p = f'<p style="margin:0 0 14px;font-size:15px;line-height:1.6;color:{_INK}">'
    table = "".join(
        f'<tr><td style="padding:10px 16px;font-size:14px;color:{_MUTED};border-top:1px solid #e3ece9">{e(label)}</td>'
        f'<td style="padding:10px 16px;font-size:15px;font-weight:600;color:{_INK};border-top:1px solid #e3ece9" align="right">{e(value)}</td></tr>'
        for label, value in rows)
    steps = "".join(f'<div style="padding:8px 16px;font-size:15px;color:{_INK};border-top:1px solid #e3ece9">{e(x)}</div>'
                    for x in lines)
    box = f'<div style="margin:0 0 20px;background:{_BG};border-radius:10px;border:1px solid #e3ece9">'
    return (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>'
        f'<body style="margin:0;padding:0;background:{_BG};font-family:Segoe UI,Helvetica,Arial,sans-serif">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{_BG}"><tr><td align="center" style="padding:24px 12px">'
        '<table role="presentation" width="560" cellpadding="0" cellspacing="0" style="max-width:560px;width:100%;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e3ece9">'
        f'<tr><td style="padding:22px 28px;border-bottom:4px solid {_TEAL}"><table role="presentation" cellpadding="0" cellspacing="0"><tr>'
        f'<td><img src="cid:{LOGO_CID}" width="56" height="56" alt="Agrythm" style="display:block;border:0"></td>'
        f'<td style="padding-left:14px;font-size:22px;font-weight:700;color:{_GREEN};letter-spacing:.3px">Agrythm</td></tr></table></td></tr>'
        '<tr><td style="padding:28px">'
        f'<p style="margin:0 0 14px;font-size:16px;font-weight:600;color:{_INK}">{e(greeting)}</p>'
        + "".join(f"{p}{e(x)}</p>" for x in paragraphs)
        + (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:0 0 20px;background:{_BG};border-radius:10px;border:1px solid #e3ece9">{table}</table>' if rows else "")
        + (f"{box}{steps}</div>" if lines else "")
        + "".join(f"{p}{e(x)}</p>" for x in after)
        + f'<p style="margin:0;font-size:15px;line-height:1.5;color:{_INK}">{e(signoff[0])}<br><strong style="color:{_GREEN}">{e(signoff[1])}</strong></p>'
        '</td></tr>'
        f'<tr><td style="padding:14px 28px;background:{_BG};font-size:12px;color:{_MUTED};text-align:center">{e(footer)}</td></tr>'
        '</table></td></tr></table></body></html>')


def _local_email(lang: str, subject: str, greeting: str, paras: list[str], rows: list, lines: list[str], after: list[str]) -> tuple[str, str, str]:
    signoff, footer = (mw.W[lang]["regards"], mw.W[lang]["team"]), mw.W[lang]["auto"]
    text = "\n".join([greeting, "", *paras, *(f"- {a}: {b}" for a, b in rows), *lines, *([""] + after if after else []), "",
                      *signoff, "", footer])
    return subject, text, _page(greeting, paras, rows, lines, after, signoff, footer)


def build_trust_ai_email(kind: str, name: str, crop: str, agronomist: str, visit_date: str = "", advisory_text: str = "",
                         bill_amount: str = "", fulfilment_text: str = "", no_call: bool = False,
                         observations: str = "", language: str = "en") -> tuple[str, str, str]:
    """(subject, plain text, html) of the message after a visit, advisory or products-ready call. The same facts as the
    WhatsApp template: no advice beyond the approved advisory, nothing the farmer said on the call."""
    crop, agronomist = (crop or "crop").strip(), (agronomist or "your agronomist").strip()
    missed, kind = kind in _ANSWERED_OF, _ANSWERED_OF.get(kind, kind)
    if lang := mw.local(language):
        if kind in (KIND_ADVISORY, KIND_VISIT_SUMMARY) and not str(advisory_text or "").strip():
            raise ValueError("no approved advisory to send")
        if kind == KIND_FPO_READY and not str(bill_amount or "").strip():
            raise ValueError("no bill to send")
        tidy = lambda t: [" ".join(x.split()) for x in str(t or "").splitlines() if x.strip()]      # noqa: E731
        return _local_email(lang, *mw.call_email(kind, lang, name, crop, agronomist, missed=missed, visit_date=visit_date,
                                                 advice=tidy(advisory_text), seen=tidy(observations), bill=bill_amount,
                                                 fulfilment=fulfilment_text, no_call=no_call))
    greeting = f"Dear {name},"
    rows: list[tuple[str, str]] = []
    lines: list[str] = []
    after: list[str] = []
    if kind == KIND_VISIT:
        subject = f"Field visit to your {crop} crop"
        paras = [f"{agronomist} from Agrythm visited your {crop} field on {visit_date or 'today'}."]
        if str(observations or "").strip():
            paras.append("What we saw:")
            lines = [" ".join(x.split()) for x in str(observations).splitlines() if x.strip()]
        after = ["Your crop advisory is being prepared and we will send it to you soon."]
    elif kind == KIND_VISIT_SUMMARY:
        if not str(advisory_text or "").strip():
            raise ValueError("no approved advisory to send")
        subject = f"Field visit and advisory for your {crop} crop"
        paras = [f"{agronomist} from Agrythm visited your {crop} field on {visit_date or 'today'}."]
        steps = [" ".join(x.split()) for x in str(advisory_text).splitlines() if x.strip()]
        seen = " ".join(str(observations or "").split())
        lines = ([f"What we saw: {seen}"] if seen else []) + [f"What to do: {steps[0]}", *steps[1:]]
        after = ["Please follow it as advised. For any doubt, please contact your agronomist."]
    elif kind == KIND_ADVISORY:
        if not str(advisory_text or "").strip():
            raise ValueError("no approved advisory to send")
        subject = f"Advisory for your {crop} crop"
        paras = [f"Here is the advisory for your {crop} crop, approved by {agronomist}:"]
        lines = [" ".join(x.split()) for x in str(advisory_text).splitlines() if x.strip()]
        after = ["Please follow it as advised. For any doubt, please contact your agronomist."]
    elif kind == KIND_FPO_READY:
        if not str(bill_amount or "").strip():
            raise ValueError("no bill to send")
        subject = f"Your products for the {crop} advisory are ready"
        paras = [f"The products for your {crop} advisory are ready."]
        rows = [("Bill", f"Rs {bill_amount}")] + ([("Collection", fulfilment_text)] if fulfilment_text else [])
        after = [] if no_call else ["We will call you to explain how to use them."]
    else:
        raise ValueError(f"unknown message kind {kind!r}")
    if missed:
        paras = ["We tried to call you but could not reach you, so we are sending you the details here.", *paras]
    text = "\n".join([greeting, "", *paras, *(f"- {label}: {value}" for label, value in rows), *lines,
                      *([""] + after if after else []), "", *_SIGNOFF, "", _FOOTER])
    return subject, text, _page(greeting, paras, rows, lines, after)
