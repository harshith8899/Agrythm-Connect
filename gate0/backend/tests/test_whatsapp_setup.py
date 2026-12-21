"""The WhatsApp setup tool, against a made-up Meta."""
import io
import json
import urllib.error

from weathercall import whatsapp_setup as ws

ENV = {"META_WA_TOKEN": "SECRET", "META_WA_PHONE_NUMBER_ID": " 11 ", "META_WA_BUSINESS_ACCOUNT_ID": "22"}


def run(templates=(), fail="", languages=("en",)):
    asked, said = [], []

    def opener(req, timeout=None):
        path = req.full_url.split("/v25.0/")[1]
        asked.append((path, json.loads(req.data) if req.data else None))
        if fail and fail in path:
            raise urllib.error.HTTPError(req.full_url, 401, "x", {}, io.BytesIO(b'{"error":{"code":190,"message":"expired"}}'))
        if req.data is None and "message_templates" in path:
            return io.BytesIO(json.dumps({"data": list(templates)}).encode())
        return io.BytesIO(json.dumps({"verified_name": "Test", "status": "PENDING"}).encode())
    ok = ws.setup(ws.Meta(ENV, opener), list(languages), said.append)
    return ok, [a for a in asked if a[1] and "message_templates" in a[0]], "\n".join(said)


def test_it_creates_each_template_with_an_example_for_every_blank():
    ok, made, said = run()
    from weathercall.messages import FARMER_TEMPLATES      # the 8 farmer messages too (15 Dec 2026)
    assert ok and [m[1]["name"] for m in made] == [*ws.TEMPLATES.values(), *FARMER_TEMPLATES.values()] and "SECRET" not in said
    for _, t in made:
        body = t["components"][0]
        assert t["category"] == "UTILITY" and len(body["example"]["body_text"][0]) == body["text"].count("{{")


def test_what_is_already_there_is_left_alone():
    from weathercall.messages import FARMER_TEMPLATES
    have = [{"name": n, "language": "en", "status": "APPROVED", "category": "UTILITY"}
            for n in [*ws.TEMPLATES.values(), *FARMER_TEMPLATES.values()]]
    ok, made, _ = run(have)
    assert ok and made == []
    have[0].update(status="REJECTED")
    assert run(have)[0] is False


def test_a_wrong_token_is_said_plainly_and_nothing_is_created():
    ok, made, said = run(fail="11?")
    assert not ok and made == [] and "META_WA_TOKEN" in said and "expired" in said and "SECRET" not in said
    assert "BUSINESS_ACCOUNT" in run(fail="22/")[2]


def test_the_test_message_needs_the_settings(monkeypatch, capsys):
    monkeypatch.setattr(ws, "load_env_file", lambda p: None)
    for k in ws.NEEDED:
        monkeypatch.delenv(k, raising=False)
    assert ws.main(["--test"]) == 1 and "META_WA_TOKEN" in capsys.readouterr().out
