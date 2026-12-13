"""Builds the written message (email) that follows a call. Pure: farmer name, place, weather and situation in, text out.

Decided 5 Nov 2026 (docs/DECISIONS.md): a fixed template with the four weather facts and no free text from the call. Sent
after a successful call, and after the last failed attempt or an unanswered or missed callback. WhatsApp and SMS could not
be used, so email carries it (15 Nov 2026); the template is English for every farmer. Farmers are our customers, so the
wording is polite, professional and short. The subject and the lead-in line change with the situation, see KINDS. Each message has a plain-text version and an HTML version with the Agrythm logo (sent as the inline image LOGO_CID).
"""
from __future__ import annotations

from html import escape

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


def build_email(name: str, place: str, weather: dict, kind: str, callback_time: str = "") -> tuple[str, str, str]:
    """(subject, plain text, html). weather: temp_min, temp_max, wind, rain, humidity as saved with the call result.
    callback_time: the time the farmer asked to be called, in 24-hour form such as 14:15 (callback kinds only).
    Only the four weather facts: no advice and nothing the farmer said on the call."""
    if kind not in KINDS:
        raise ValueError(f"unknown message kind {kind!r}")
    f = _fields(name, place, weather, callback_time)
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
WHATSAPP_TEMPLATE_TEXT = {
    KIND_WEATHER: "Hello {{1}}, thank you for speaking with us today. Today's weather for {{2}}: temperature {{3}} to "
                  "{{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. "
                  "Team Agrythm",
    KIND_MISSED: "Hello {{1}}, we tried to call you today but could not reach you. Today's weather for {{2}}: temperature "
                 "{{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} "
                 "percent. Team Agrythm",
    KIND_CALLBACK_WEATHER: "Hello {{1}}, thank you for speaking with us at {{8}}. Today's weather for {{2}}: temperature "
                           "{{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity "
                           "{{7}} percent. Team Agrythm",
    KIND_CALLBACK_MISSED: "Hello {{1}}, we called you back at {{8}} as you asked, but could not reach you. Today's weather "
                          "for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain "
                          "{{6}} percent, humidity {{7}} percent. Team Agrythm",
    KIND_WEATHER_ONLY: "Hello {{1}}, today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} "
                       "km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm",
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
TRUST_AI_TEMPLATE_TEXT = {
    # {{1}} name, {{2}} crop, {{3}} bill in rupees, {{4}} pickup or delivery in plain words
    KIND_FPO_READY: "Hello {{1}}, the products for your {{2}} advisory are ready. Bill: Rs {{3}}. {{4}}. We will call "
                    "you to explain how to use them. Team Agrythm",
    # {{1}} name, {{2}} agronomist, {{3}} crop, {{4}} visit date
    KIND_VISIT: "Hello {{1}}, {{2}} from Agrythm visited your {{3}} field on {{4}}. Your crop advisory is being prepared "
                "and we will send it to you soon. Team Agrythm",
    # {{1}} name, {{2}} crop, {{3}} agronomist, {{4}} the approved steps in short (product, dose, method, timing)
    KIND_ADVISORY: "Hello {{1}}, here is the advisory for your {{2}} crop, approved by {{3}}: {{4}} Please follow it as "
                   "advised. For any doubt, please contact your agronomist. Team Agrythm",
}


def _one_line(text: str, limit: int) -> str:
    """WhatsApp template values may not hold line breaks, tabs or long runs of spaces: one tidy line, cut to the limit."""
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[: limit - 3].rstrip() + "..."


def trust_ai_whatsapp_values(kind: str, name: str, crop: str, agronomist: str, visit_date: str = "",
                             advisory_text: str = "", bill_amount: str = "", fulfilment_text: str = "") -> list[str]:
    """The template's variables in order, for TRUST_AI_TEMPLATE_TEXT[kind]. The advisory text is the approved one only."""
    crop, agronomist = crop or "crop", agronomist or "your agronomist"
    if kind == KIND_FPO_READY:
        if not str(bill_amount or "").strip():
            raise ValueError("no bill to send")
        return [_one_line(name, 60), _one_line(crop, 40), _one_line(bill_amount, 12),
                _one_line(str(fulfilment_text or "").rstrip("."), 120)]
    if kind == KIND_VISIT:
        return [_one_line(name, 60), _one_line(agronomist, 60), _one_line(crop, 40), _one_line(visit_date, 20)]
    if kind == KIND_ADVISORY:
        if not str(advisory_text or "").strip():
            raise ValueError("no approved advisory to send")
        return [_one_line(name, 60), _one_line(crop, 40), _one_line(agronomist, 60), _one_line(advisory_text, 700)]
    raise ValueError(f"unknown message kind {kind!r}")


# -- the same messages by email (ACK-118: until SMS or WhatsApp is set up) ------------------------------------------------
def _page(greeting: str, paragraphs: list[str], rows: list[tuple[str, str]], lines: list[str], after: list[str]) -> str:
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
        + f'<p style="margin:0;font-size:15px;line-height:1.5;color:{_INK}">{e(_SIGNOFF[0])}<br><strong style="color:{_GREEN}">{e(_SIGNOFF[1])}</strong></p>'
        '</td></tr>'
        f'<tr><td style="padding:14px 28px;background:{_BG};font-size:12px;color:{_MUTED};text-align:center">{e(_FOOTER)}</td></tr>'
        '</table></td></tr></table></body></html>')


def build_trust_ai_email(kind: str, name: str, crop: str, agronomist: str, visit_date: str = "", advisory_text: str = "",
                         bill_amount: str = "", fulfilment_text: str = "", no_call: bool = False) -> tuple[str, str, str]:
    """(subject, plain text, html) of the message after a visit, advisory or products-ready call. The same facts as the
    WhatsApp template: no advice beyond the approved advisory, nothing the farmer said on the call."""
    crop, agronomist = (crop or "crop").strip(), (agronomist or "your agronomist").strip()
    greeting = f"Dear {name},"
    rows: list[tuple[str, str]] = []
    lines: list[str] = []
    after: list[str] = []
    if kind == KIND_VISIT:
        subject = f"Field visit to your {crop} crop"
        paras = [f"{agronomist} from Agrythm visited your {crop} field on {visit_date or 'today'}.",
                 "Your crop advisory is being prepared and we will send it to you soon."]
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
    text = "\n".join([greeting, "", *paras, *(f"- {label}: {value}" for label, value in rows), *lines,
                      *([""] + after if after else []), "", *_SIGNOFF, "", _FOOTER])
    return subject, text, _page(greeting, paras, rows, lines, after)
