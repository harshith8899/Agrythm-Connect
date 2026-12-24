"""Every message to a farmer goes in the farmer's own language (user, 24 Dec 2026), with product names, the application and every number
as the agronomist wrote them."""
import re

import pytest

from test_missed_call_message import tries
from test_visit_calls import A, Dial
from test_visit_messages_email import RX, setup
from weathercall import whatsapp_setup
from weathercall.adapters.meta_whatsapp import MetaWhatsApp
from weathercall.adapters.msg91_whatsapp import RecordingWhatsApp
from weathercall.call_script import ScriptError, translate_advice
from weathercall.message_words import LOCAL, W, collect_word, day_word
from weathercall.messages import FARMER_SAMPLES, FARMER_TEMPLATE_TEXT, KINDS, build_email, filled_text, template_text

ITEMS = [{"product": "Demo Brand", "technical": "Mancozeb 75% WP", "dose": "2.5 g per litre", "method": "Foliar Spray", "timing": ""}]
LETTERS = {"hi": "\u0900-\u097f", "kn": "\u0c80-\u0cff", "te": "\u0c00-\u0c7f"}
WEATHER = {"temp_min": 21, "temp_max": 32, "wind": 14, "rain": 30, "humidity": 65}
KEY = {"GEMINI_API_KEY": "test"}


def english_left(text, *allowed):
    for a in (*allowed, "Agrythm", "FPO", "Rs"):
        text = text.replace(a, " ")
    return re.findall(r"[A-Za-z]{2,}", text)


@pytest.mark.parametrize("lang", LOCAL)
@pytest.mark.parametrize("kind", FARMER_TEMPLATE_TEXT)
def test_every_message_has_its_text_in_every_language(kind, lang):
    text = template_text(kind, lang)
    blanks = lambda t: sorted(re.findall(r"{{\d}}", t))      # noqa: E731
    assert blanks(text) == blanks(FARMER_TEMPLATE_TEXT[kind]) == ["{{%d}}" % i for i in range(1, len(FARMER_SAMPLES[kind]) + 1)]
    assert not english_left(text) and re.search(f"[{LETTERS[lang]}]", text)
    others = "".join(v for k, v in LETTERS.items() if k != lang).replace("\u0900-\u097f", "\u0900-\u0963\u0966-\u097f")
    assert not re.search(f"[{others}]", text)


def test_the_three_languages_have_the_same_sentences():
    assert W["hi"].keys() == W["kn"].keys() == W["te"].keys()
    for key in W["hi"]:
        assert len({tuple(sorted(re.findall(r"{\w}", W[x][key]))) for x in LOCAL}) == 1, key


@pytest.mark.parametrize("lang", LOCAL)
@pytest.mark.parametrize("kind", KINDS)
def test_the_weather_email(kind, lang):
    subject, text, html = build_email("Ravi", "Bidar", WEATHER, kind, "14:15", language=lang)
    assert not english_left(subject + text, "Ravi", "Bidar") and all(x in text for x in ("21", "32", "14", "30", "65"))
    assert "Regards" not in html and W[lang]["team"] in html


def words(v):
    """Stands in for Gemini: says which text it was given."""
    asked = []
    v.translate = lambda text, language, keep=(): asked.append((text, language, keep)) or f"ಅನುವಾದ {len(asked)}"
    v.product_words = lambda items, notes, lang: __import__("weathercall.product_script", fromlist=["x"]).write(items, notes, language=lang, env=KEY)
    return asked


def test_a_kannada_farmer_gets_the_visit_and_the_products_in_kannada(tmp_path):
    s, v, mail = setup(tmp_path, ctx=dict(language="kn", prescription_id="RX-1", prescription_status="approved", prescription_text=RX,
                                          advisory_items=ITEMS))
    asked = words(v)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    visit, advice = mail.sent[0][2], mail.sent[1][2]
    assert "Chetan Dabke ಡಿಸೆಂಬರ್ 2 ರಂದು ನಿಮ್ಮ ಶುಂಠಿ ಹೊಲ ನೋಡಿದ್ದಾರೆ." in visit and "ಅನುವಾದ 1" in visit
    assert [a[:2] for a in asked] == [("Leaf spots on the lower leaves", "kn")]        # the products need no translation
    assert "Demo Brand Mancozeb 75 percent WP, Foliar Spray, 1 ಲೀಟರ್ ನೀರಿಗೆ 2.5 ಗ್ರಾಂ, 200 ಲೀಟರ್ ಬ್ಯಾರೆಲ್‌ಗೆ 500 ಗ್ರಾಂ" in advice
    assert not english_left(advice, "Ravi Kumar Patil", "Chetan Dabke", "Demo Brand Mancozeb 75 percent WP", "Foliar Spray")


def test_not_picked_up_goes_in_his_language_too_and_is_translated_once(tmp_path):
    s, v, mail = setup(tmp_path, ctx=dict(language="kn"))
    v.dialler = Dial(status=A.NO_ANSWER)
    asked = words(v)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")

    class Now:
        def __setattr__(self, k, at):
            v._now = s._now = lambda: at
    tries(v, Now())
    assert len(v.dialler.placed) == 3 and len(mail.sent) == 1 and len(asked) == 1
    assert W["kn"]["tried"] in mail.sent[0][2] and "ಅನುವಾದ 1" in mail.sent[0][2]


def test_words_approved_in_his_language_are_not_changed(tmp_path):
    said = "ಬೆಳಿಗ್ಗೆ ನೀರು ಕೊಡಿ."
    s, v, mail = setup(tmp_path, ctx=dict(language="kn", prescription_id="RX-1", prescription_status="approved",
                                          prescription_text="Advice: " + said, advisory_kind="custom"))
    asked = words(v)
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1")
    assert said in mail.sent[0][2] and "Advice" not in mail.sent[0][2] and asked == []


def test_when_it_cannot_be_translated_the_message_still_goes_and_the_team_is_told(tmp_path):
    s, v, mail = setup(tmp_path, ctx=dict(language="te"))

    def no(*a, **k):
        raise ScriptError("Gemini is busy")
    v.translate = no
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1")
    assert "Leaf spots on the lower leaves" in mail.sent[0][2] and W["te"]["preparing"] in mail.sent[0][2]
    assert [a["kind"] for a in s.alerts()] == ["message_not_translated"]


def test_whatsapp_asks_for_the_template_in_his_language(tmp_path):
    wa = RecordingWhatsApp()
    s, v, mail = setup(tmp_path, ctx=dict(language="kn"), whatsapp=wa)
    words(v)
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert wa.languages == ["kn"] and wa.sent[0][2][2:] == ["ಶುಂಠಿ", "ಡಿಸೆಂಬರ್ 2", "ಅನುವಾದ 1"]
    sent = MetaWhatsApp("T", "1").payload("9876543210", "visit_acknowledgement", ["x"], "kn")
    assert sent["template"]["language"] == {"code": "kn"}


def test_a_translation_without_the_product_name_is_refused(monkeypatch):
    from weathercall import call_script
    answers = iter(["ಔಷಧಿ 2 ಗ್ರಾಂ ಹಾಕಿ", "Demo Zinc 2 ಗ್ರಾಂ ಹಾಕಿ ನೀರಿನಲ್ಲಿ ಬೆರೆಸಿ"])
    asked = []
    monkeypatch.setattr(call_script, "_ask", lambda prompt, *a: asked.append(prompt) or {"translation": next(answers)})
    assert translate_advice("Use 2 g Demo Zinc", language="kn", env=KEY, keep=("Demo Zinc",)).startswith("Demo Zinc")
    assert len(asked) == 2 and "Copy these exactly" in asked[0]


def test_small_words():
    assert [day_word("19 Dec 2026", x) for x in LOCAL] == ["19 दिसंबर", "ಡಿಸೆಂಬರ್ 19", "డిసెంబర్ 19"]
    assert collect_word("It will be delivered to your farm", "kn") == W["kn"]["delivery"]
    assert collect_word("You can collect them at the FPO", "te") == W["te"]["pickup"]
    assert "{{" not in filled_text("fpo_ready", FARMER_SAMPLES["fpo_ready"], "hi")


def test_the_setup_tool_creates_them_in_the_language_asked_for():
    from test_whatsapp_setup import run
    ok, made, _ = run(languages=("kn",))
    assert ok and {m[1]["language"] for m in made} == {"kn"}
    assert len(made) == len(whatsapp_setup.TEMPLATES) + len(whatsapp_setup.FARMER_TEMPLATES)
