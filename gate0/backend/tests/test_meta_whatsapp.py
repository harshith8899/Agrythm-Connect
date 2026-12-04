"""ACK-71, 4 Dec 2026: WhatsApp straight through Meta's Cloud API (no MSG91 in between)."""
import io
import json
import urllib.error

import pytest

from weathercall.adapters.meta_whatsapp import MetaWhatsApp
from weathercall.adapters.msg91_whatsapp import NullWhatsApp, WhatsAppHTTPError, make_whatsapp


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener(sent, body=None, code=200):
    def go(req, timeout=0):
        sent.append(req)
        if code != 200:
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(json.dumps(body or {}).encode()))
        return Answer(json.dumps(body or {"messaging_product": "whatsapp",
                                          "messages": [{"id": "wamid.ABC", "message_status": "accepted"}]}).encode())
    return go


def test_the_request_matches_metas_template_message_api():
    sent = []
    wa = MetaWhatsApp("TOKEN", "123456789012345", language="en", opener=opener(sent))
    assert wa.send("98765 43210", "advisory", ["Ravi", "Ginger", "Chetan Dabke", "1. Mancozeb; 2.5 g/l"]) == "wamid.ABC"
    req = sent[0]
    assert req.full_url == "https://graph.facebook.com/v25.0/123456789012345/messages"
    assert req.get_header("Authorization") == "Bearer TOKEN"
    body = json.loads(req.data)
    assert body["messaging_product"] == "whatsapp" and body["type"] == "template" and body["to"] == "919876543210"
    t = body["template"]
    assert t["name"] == "agrythm_crop_advisory" and t["language"] == {"code": "en"}
    assert t["components"] == [{"type": "body", "parameters": [
        {"type": "text", "text": "Ravi"}, {"type": "text", "text": "Ginger"},
        {"type": "text", "text": "Chetan Dabke"}, {"type": "text", "text": "1. Mancozeb; 2.5 g/l"}]}]


def test_a_refusal_says_why_without_the_phone_number_or_token():
    sent = []
    err = {"error": {"message": "x", "code": 132001,
                     "error_data": {"details": "template name does not exist for 919876543210"}}}
    wa = MetaWhatsApp("TOKEN", "1", opener=opener(sent, err, code=404))
    with pytest.raises(WhatsAppHTTPError) as e:
        wa.send("9876543210", "weather", ["a"])
    assert "132001" in e.value.safe_text and "9876543210" not in e.value.safe_text and "TOKEN" not in e.value.safe_text
    assert "TOKEN" not in repr(wa)


def test_a_held_or_paused_message_counts_as_not_sent():
    held = {"messages": [{"id": "wamid.X", "message_status": "held_for_quality_assessment"}]}
    with pytest.raises(WhatsAppHTTPError):
        MetaWhatsApp("T", "1", opener=opener([], held)).send("9876543210", "weather", ["a"])


def test_meta_is_chosen_by_the_environment_and_off_without_its_keys():
    assert isinstance(make_whatsapp({"GATE0_WHATSAPP": "meta", "META_WA_TOKEN": "t"}), NullWhatsApp)
    wa = make_whatsapp({"GATE0_WHATSAPP": "meta", "META_WA_TOKEN": "t", "META_WA_PHONE_NUMBER_ID": "42",
                        "META_WA_LANGUAGE": "en_US", "META_WA_API_VERSION": "v27.0",
                        "META_WA_TEMPLATES": "weather=my_weather"})
    assert isinstance(wa, MetaWhatsApp) and wa.url.endswith("/v27.0/42/messages")
    assert wa.language == "en_US" and wa.templates["weather"] == "my_weather"
    assert wa.templates["visit_acknowledgement"] == "agrythm_visit_acknowledgement"
