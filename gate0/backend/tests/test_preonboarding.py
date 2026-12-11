"""Pre-onboarding: soil test messages on WhatsApp, reminders, and the reports farmers send back. (All numbers made up.)"""
import base64
import hashlib
import hmac
import io
import json
import threading
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer

import openpyxl
import pytest

from weathercall.adapters.dialers import MockDialler
from weathercall.adapters.meta_whatsapp import MetaWhatsApp
from weathercall.adapters.msg91_whatsapp import WhatsAppHTTPError
from weathercall.preonboarding import IST, LANGUAGES, TEXTS, PreOnboarding, make_sender, mobile, read_list, schedule
from weathercall.server import create_session_token, make_handler
from weathercall.service import DashboardService

JPG, PDF = b"\xff\xd8\xff" + b"photo", b"%PDF-1.4 report"
ENV = {"META_WA_APP_SECRET": "sec", "META_WA_VERIFY_TOKEN": "word"}
P1, P2 = "9000000001", "9000000002"


class Sender:
    phone_number_id = "555"

    def __init__(self):
        self.templates, self.texts, self.fail, self.media = [], [], None, {}

    def send_template(self, to, name, language, values):
        if self.fail:
            raise self.fail
        self.templates.append((to, name, language, values))
        return f"W{len(self.templates)}"

    def send_text(self, to, text):
        self.texts.append((to, text))
        return f"T{len(self.texts)}"

    def fetch_media(self, media_id, max_bytes):
        if isinstance(self.media[media_id], Exception):
            raise self.media[media_id]
        return self.media[media_id]


class World:
    def __init__(self, tmp_path, live=True, **env):
        self.now = datetime(2026, 12, 14, 10, 0, tzinfo=IST)
        self.sender = Sender() if live else None
        self.pre = PreOnboarding(str(tmp_path / "p.db"), env={**ENV, **env}, sender=self.sender, now=lambda: self.now, background=False)

    def start(self, pasted=f"Ravi, {P1}\nLakshmi {P2}", **more):
        return self.pre.create({"name": "Bidar", "tests": "pH,\n EC", "deadline": "2026-12-21", "pasted": pasted, "language": "en",
                                "agreed": True, **more})["batch_id"]

    def go(self, day, hour=10):
        self.now = datetime(2026, 12, day, hour, 0, tzinfo=IST)
        self.pre.run_due()

    def meta(self, value, secret="sec", number="555"):
        raw = json.dumps({"entry": [{"changes": [{"value": {"metadata": {"phone_number_id": number}, **value}}]}]}).encode()
        return self.pre.webhook(raw, "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest())

    def says(self, text, phone=P1, mid="m1"):
        return self.meta({"messages": [{"id": mid, "from": "91" + phone, "type": "text", "text": {"body": text}}]})

    def sends(self, media, data, phone=P1, mid="m1", kind="image"):
        self.sender.media[media] = data
        return self.meta({"messages": [{"id": mid, "from": "91" + phone, "type": kind, kind: {"id": media}}]})

    def status(self, bid, n=0):
        return sorted(self.pre.batch(bid)["members"], key=lambda m: m["phone"])[n]["status"]


@pytest.fixture
def w(tmp_path):
    return World(tmp_path)


# ---- the list --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw,ok", [("9000000001", 1), ("+91 90000 00001", 1), ("919000000001", 1), ("09000000001", 1), (9000000001.0, 1),
                                    (9000000001, 1), ("1234567890", 0), ("900000000", 0), ("90000000012", 0), (None, 0), ("", 0)])
def test_a_mobile_number_in_any_usual_form(raw, ok):
    assert mobile(raw) == (P1 if ok else "")


def test_pasted_numbers_with_or_without_names():
    farmers, problems = read_list(pasted=f"Ravi Kumar, {P1}\n+91 90000 00002 - Lakshmi\n\n9000000003, 9000000004\nno number\nRavi {P1}")
    assert [(f["name"], f["phone"]) for f in farmers] == [("Ravi Kumar", P1), ("Lakshmi", P2), ("", "9000000003"), ("", "9000000004")]
    assert len(problems) == 2 and "no valid" in problems[0] and "already in the list" in problems[1]
    assert not any(P1 in p for p in problems)


def xlsx(rows):
    wb, buf = openpyxl.Workbook(), io.BytesIO()
    for r in rows:
        wb.active.append(r)
    wb.save(buf)
    return buf.getvalue()


def test_an_excel_list_with_headings_anywhere_in_the_first_rows():
    data = xlsx([["Meeting list"], ["S.No", "Village Name", "Farmer Name", "Mobile Number", "Language", "Consent"],
                 [1, "Halbarga", "Ravi", 9000000001, "Hindi", "Yes"], [2, "Bidar", "Lakshmi", "90000 00002", "", "Yes"],
                 [3, "Bidar", "Anand", 9000000003, "", "No"], [4, "Bidar", "Suma", 12345, "", "Yes"]])
    farmers, problems = read_list(data, "list.xlsx", stopped={P2})
    assert farmers == [{"name": "Ravi", "phone": P1, "village": "Halbarga", "language": "hi"}]
    assert ["stop messages" in problems[0], "did not agree" in problems[1], "no valid" in problems[2]] == [True] * 3


def test_an_excel_list_without_headings_and_bad_files():
    assert read_list(xlsx([["Ravi", 9000000001], ["Suma", 9000000002]]), "a.xlsx")[0][1]["name"] == "Suma"
    for data, name in ((b"junk", "a.xlsx"), (b"x", "a.pdf"), (xlsx([["Ravi"]]), "a.xlsx")):
        with pytest.raises(ValueError):
            read_list(data, name)


def test_the_preview_never_shows_a_number(w):
    out = json.dumps(w.pre.preview({"pasted": f"Ravi {P1}"}))
    assert P1 not in out and "******0001" in out


@pytest.mark.parametrize("bad", [{"agreed": False}, {"name": ""}, {"tests": " "}, {"deadline": "2026-12-14"}, {"deadline": "x"},
                                 {"deadline": "2027-12-14"}, {"pasted": "nobody"}, {"file": "%%%"}])
def test_a_batch_needs_everything(w, bad):
    with pytest.raises(ValueError):
        w.start(**bad)
    assert w.sender.templates == []


# ---- messages and reminders --------------------------------------------------------------------------------------------
def test_the_reminder_days_are_the_ones_sai_asked_for():
    assert schedule(date(2026, 12, 14), date(2026, 12, 21)) == {
        date(2026, 12, 15): "day_1", date(2026, 12, 17): "day_3", date(2026, 12, 20): "day_before", date(2026, 12, 21): "last_day",
        date(2026, 12, 22): "overdue"}
    assert schedule(date(2026, 12, 14), date(2026, 12, 15)) == {date(2026, 12, 15): "last_day", date(2026, 12, 16): "overdue"}


def test_a_whole_week_each_message_once_and_only_to_those_still_missing(w):
    bid = w.start()
    assert (P1, "agrythm_soil_test_start", "en", ["Ravi", "pH, EC", "21 Dec 2026"]) in w.sender.templates
    assert len(w.sender.templates) == 2 and w.status(bid) == "Message sent"
    w.go(14, 12)
    assert len(w.sender.templates) == 2                      # nothing twice on the first day
    w.go(15); w.go(15, 11); w.go(16)
    assert len(w.sender.templates) == 4
    w.sends("a", JPG)                                        # the first farmer's report: no more reminders for him
    for day in (17, 18, 20, 21, 22, 23, 24, 30):
        w.go(day)
    later = w.sender.templates[4:]
    assert [t[0] for t in later] == [P2] * 4
    assert [t[1] for t in later] == ["agrythm_soil_test_reminder"] * 3 + ["agrythm_soil_test_overdue"]
    assert w.pre._batch(bid)["next_due"] == ""


def test_nothing_goes_out_at_night_and_a_missed_day_is_not_sent_late(w):
    w.now = datetime(2026, 12, 14, 21, 0, tzinfo=IST)
    w.start()
    w.go(15, 6)
    assert w.sender.templates == []
    w.go(15, 9)
    assert len(w.sender.templates) == 2                      # the first message, and no reminder on the same day
    w.go(18)                                                 # the server slept through day 3
    assert len(w.sender.templates) == 2
    w.go(23)                                                 # the last message may go a day or two late
    assert {t[1] for t in w.sender.templates[2:]} == {"agrythm_soil_test_overdue"}


def test_a_simulated_batch_never_sends_even_after_whatsapp_is_switched_on(tmp_path):
    w = World(tmp_path, live=False)
    bid = w.start()
    assert w.status(bid) == "Message sent" and w.pre.batch(bid)["simulated"] == 1
    w.pre.sender = Sender()
    w.go(15)
    assert w.pre.sender.templates == []


def test_stopping_a_batch_and_reminding_by_hand(w):
    bid = w.start()
    with pytest.raises(ValueError, match="already"):
        w.pre.remind(bid)                                    # they were all written to today
    assert len(w.sender.templates) == 2
    w.go(16)
    w.pre.remind(bid); w.pre.remind(bid)
    assert len(w.sender.templates) == 4                      # once a day
    w.pre.stop(bid)
    w.go(17)
    assert len(w.sender.templates) == 4
    with pytest.raises(ValueError):
        w.pre.remind(bid)


def test_a_message_that_failed_is_shown_and_can_be_tried_again(w):
    w.sender.fail = WhatsAppHTTPError("HTTP 400 (code 131026) not on WhatsApp")
    bid = w.start()
    assert w.status(bid) == "Not delivered" and "131026" in w.pre.batch(bid)["members"][0]["note"]
    w.go(15)
    w.sender.fail = None
    w.pre.retry(bid)
    assert len(w.sender.templates) == 2 and w.status(bid) == "Message sent"


def test_in_testing_every_message_goes_to_one_phone(tmp_path):
    w = World(tmp_path, GATE0_WHATSAPP_TEST_TO="9111111111")
    w.start()
    assert {t[0] for t in w.sender.templates} == {"9111111111"}


# ---- what farmers send -----------------------------------------------------------------------------------------------------
def test_only_meta_signed_messages_for_our_number_are_taken(w):
    bid = w.start()
    assert w.pre.webhook(b"{}", "") == 401 and w.says("hi") == 200
    assert w.meta({"messages": []}, secret="other") == 401
    assert w.status(bid) == "Replied"
    w.meta({"messages": [{"id": "x", "from": "91" + P2, "type": "text", "text": {"body": "hi"}}]}, number="999")
    assert w.status(bid, 1) == "Message sent"


def test_metas_check_of_our_address(w):
    q = {"hub.mode": ["subscribe"], "hub.verify_token": ["word"], "hub.challenge": ["12345"]}
    assert w.pre.verify(q) == "12345" and w.pre.verify({**q, "hub.verify_token": ["no"]}) is None
    assert w.pre.verify({**q, "hub.challenge": ["<script>"]}) is None and w.pre.verify({}) is None
    w.pre.verify_token = ""
    assert w.pre.verify({**q, "hub.verify_token": [""]}) is None


def test_a_report_is_saved_thanked_for_once_and_checked(w):
    bid = w.start()
    w.sends("a", JPG)
    assert w.sends("a", JPG) == 200                          # Meta sends the same message again
    w.sends("b", PDF, mid="m2", kind="document")
    w.pre.run_due()
    m = next(m for m in w.pre.batch(bid)["members"] if m["reports"])
    assert len(m["reports"]) == 2 and m["status"] == "Waiting for check"
    assert w.sender.texts == [(P1, TEXTS["en"]["thanks"])]
    assert w.pre.report(m["reports"][0]["report_id"]).data == JPG
    w.pre.check(m["reports"][0]["report_id"], False)
    assert w.status(bid) == "Waiting for check"                # the other one still counts
    w.pre.check(m["reports"][1]["report_id"], False)
    assert w.status(bid) == "Replied" and w.sender.texts[-1] == (P1, TEXTS["en"]["clear"])    # asked again at once
    w.go(15)
    assert len(w.sender.templates) == 4                      # not usable: he is reminded again
    w.pre.check(m["reports"][1]["report_id"], True)
    assert w.status(bid) == "Checked"


def test_a_download_that_fails_is_tried_again_and_a_wrong_file_is_not(w):
    bid = w.start()
    w.sends("a", WhatsAppHTTPError("HTTP 500"))
    assert w.status(bid) == "Replied"
    w.sender.media["a"] = JPG
    w.pre.run_due()
    assert w.status(bid) == "Waiting for check"
    w.sends("b", b"MZ a program", phone=P2, mid="m9", kind="document")
    w.pre.run_due()
    assert w.status(bid, 1) == "Replied"
    m = [m for m in w.pre.batch(bid)["members"] if m["phone"].endswith("02")][0]
    assert "not a photo" in m["said"] and m["last"]["direction"] == "out"     # our answer does not hide what he sent


@pytest.mark.parametrize("word", ["STOP", " stop. ", "बंद"])
def test_stop_means_stop_now_and_in_the_next_list(w, word):
    bid = w.start()
    w.says(word)
    assert w.status(bid) == "Stopped"
    w.go(15)
    assert [t[0] for t in w.sender.templates[2:]] == [P2]
    assert "stop" in w.pre.preview({"pasted": P1})["problems"][0]


def test_an_unknown_number_is_counted_not_kept(w):
    w.start()
    w.says("private words", phone="9888888888")
    assert w.pre.overview()["unknown"] == 1
    assert w.pre._rows("SELECT body FROM soil_messages WHERE member_id=''")[0]["body"] == ""


def test_delivery_news_only_moves_forward(w):
    w.start()
    for s in ("read", "delivered"):
        w.meta({"statuses": [{"id": "W1", "status": s}]})
    assert w.pre._rows("SELECT status FROM soil_messages WHERE provider_id='W1'")[0]["status"] == "read"
    w.meta({"statuses": [{"id": "W2", "status": "failed", "errors": [{"code": 131026, "title": "Undeliverable 919000000002"}]}]})
    assert w.pre._rows("SELECT note FROM soil_messages WHERE provider_id='W2'")[0]["note"] == "(code 131026) Undeliverable "


def test_a_typed_message_only_within_a_day_of_the_farmers_own(w):
    bid = w.start()
    mid = next(m["member_id"] for m in w.pre.batch(bid)["members"] if m["phone"].endswith("01"))
    with pytest.raises(ValueError):
        w.pre.reply(mid, "hello")
    w.says("where do I test?")
    w.pre.reply(mid, "At the KVK")
    assert w.sender.texts == [(P1, TEXTS["en"]["ask"]), (P1, "At the KVK")]
    w.now += timedelta(hours=25)
    with pytest.raises(ValueError):
        w.pre.reply(mid, "hello")


def test_a_report_added_by_hand_and_the_download(w):
    bid = w.start(pasted=f"=HYPERLINK(1) {P1}\nLakshmi {P2}")
    mid = next(m["member_id"] for m in w.pre.batch(bid)["members"] if m["name"] == "Lakshmi")
    w.pre.add_report(mid, base64.b64encode(PDF).decode())
    for bad in ("%%%", base64.b64encode(b"MZ").decode()):
        with pytest.raises(ValueError):
            w.pre.add_report(mid, bad)
    z = zipfile.ZipFile(io.BytesIO(w.pre.download(bid).data))
    report = next(n for n in z.namelist() if n.startswith("reports/Lakshmi_"))
    assert z.read(report) == PDF
    raw = z.read("farmers.xlsx")
    rows = list(openpyxl.load_workbook(io.BytesIO(raw)).active.iter_rows(values_only=True))
    assert len(rows) == 3 and P2 not in str(rows) and all(not str(r[0]).startswith("=") for r in rows)


# ---- wiring -----------------------------------------------------------------------------------------------------------------
def test_real_messages_need_the_switch_and_the_meta_settings():
    meta = {"META_WA_TOKEN": "t", "META_WA_PHONE_NUMBER_ID": "1"}
    assert make_sender({}) is None and make_sender(meta) is None and make_sender({"GATE0_WHATSAPP": "meta", **meta}) is None
    assert make_sender({"PREONBOARDING_WHATSAPP": "on"}) is None
    assert make_sender({"PREONBOARDING_WHATSAPP": "on", **meta}).phone_number_id == "1"


def test_every_language_has_every_message_with_the_same_blanks():
    for code in LANGUAGES:
        assert TEXTS[code].keys() == TEXTS["en"].keys()
        for kind, text in TEXTS[code].items():
            assert [f"{{{{{i}}}}}" in text for i in (1, 2, 3)] == [f"{{{{{i}}}}}" in TEXTS["en"][kind] for i in (1, 2, 3)]


def test_the_meta_sender():
    asked = []

    class R(io.BytesIO):
        pass
    answers = [b'{"messages":[{"id":"w1"}]}', b'{"messages":[{"id":"w2"}]}', b'{"url":"https://lookaside.fbsbx.com/x"}', JPG,
               b'{"url":"https://evil.example/x"}', b'{"url":"https://lookaside.fbsbx.com/x"}', b"x" * 11]

    def opener(req, timeout=None):
        asked.append(req)
        return R(answers[len(asked) - 1])
    s = MetaWhatsApp("tok", "555", opener=opener)
    assert s.send_template(P1, "n", "kn", ["a"]) == "w1" and s.send_text(P1, "hi") == "w2"
    body = json.loads(asked[0].data)
    assert body["to"] == "91" + P1 and body["template"]["language"] == {"code": "kn"}
    assert s.fetch_media("m", 100) == JPG
    with pytest.raises(WhatsAppHTTPError):
        s.fetch_media("m", 100)                              # our token never goes to another host
    with pytest.raises(ValueError):
        s.fetch_media("m", 10)


def test_the_pages_addresses_and_the_public_webhook(tmp_path, monkeypatch):
    monkeypatch.setenv("GATE0_API_TOKEN", "worker-token")
    from trust_ai_demo.server import MockTrustAI
    db = str(tmp_path / "t.db")
    service = DashboardService(db, dialler=MockDialler(), env={"GATE0_WEATHER": "mock"})
    mock, pre = MockTrustAI(db_target=db, env={}), PreOnboarding(db, env=ENV, sender=Sender(), background=False)
    mock.pre = pre
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service, {"*"}, token="worker-token", require_auth=True, mock=mock, pre=pre))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, body=None, bearer="", **headers):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", data=body if body is None or isinstance(body, bytes)
                                     else json.dumps(body).encode(), headers={"X-API-Token": "worker-token", **headers})
        if bearer:
            req.add_header("Authorization", "Bearer " + bearer)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    page, me = "/api/mock-trust-ai/api/pre-onboarding", create_session_token("admin")
    try:
        assert call(page)[0] == 401 and call(page, {"pasted": P1})[0] == 401
        assert call(page, bearer=me)[0] == 200 and call(page + "/NOPE", bearer=me)[0] == 404
        new = {"name": "B", "tests": "pH", "deadline": (datetime.now(IST).date() + timedelta(days=7)).isoformat(),
               "pasted": f"Ravi {P1}", "agreed": True}
        bid = json.loads(call(page, new, me)[1])["batch_id"]
        member = json.loads(call(f"{page}/{bid}", bearer=me)[1])["members"][0]["member_id"]
        big = base64.b64encode(JPG + b"0" * 3_000_000).decode()         # a phone photo is bigger than the usual limit
        code, out = call(f"{page}/members/{member}/report", {"file": big}, me)
        assert code == 201
        rid = json.loads(out)["report_id"]
        assert call(f"{page}/reports/{rid}")[0] == 401
        code, data = call(f"{page}/reports/{rid}", bearer=me)
        assert code == 200 and data.startswith(JPG)
        assert call(f"{page}/{bid}/download", bearer=me)[1][:2] == b"PK"
        hook = "/api/whatsapp/webhook"
        assert call(hook + "?hub.mode=subscribe&hub.verify_token=word&hub.challenge=77") == (200, b"77")
        assert call(hook + "?hub.mode=subscribe&hub.verify_token=no&hub.challenge=77")[0] == 403
        assert call(hook, b"{}")[0] == 401
        sig = "sha256=" + hmac.new(b"sec", b"{}", hashlib.sha256).hexdigest()
        assert call(hook, b"{}", **{"X-Hub-Signature-256": sig})[0] == 200
    finally:
        srv.shutdown()
        srv.server_close()


# ---- what a farmer may send instead of a photo -----------------------------------------------------------------------------
@pytest.mark.parametrize("text,out", [
    ("pH 6.5, N 240, P-18, K: 150", "pH 6.5, N 240, P 18, K 150"), ("Ph value is 7", "pH 7"), ("PH=6.8 EC 0.4 oc 0.52", "pH 6.8, EC 0.4, Organic carbon 0.52"),
    ("Nitrogen 240 kg, Phosphorus (kg) 18, potash 150", "N 240, P 18, K 150"), ("पीएच ६.५", "pH 6.5"), ("ಸಾರಜನಕ 240 ರಂಜಕ 18", "N 240, P 18"),
    ("I will send tomorrow", ""), ("I have 5 acres", ""), ("k 5", ""), ("call me at 9000000001", ""), ("pH 65", ""), ("plan 2 and then 3", ""),
    ("come at 5 pm, n 4 people", ""), ("", "")])
def test_soil_values_typed_as_text(text, out):
    from weathercall.preonboarding import soil_values
    assert soil_values(text) == out


def test_results_typed_as_text_pause_the_reminders_until_checked(w):
    bid = w.start()
    w.says("pH 6.5, N 240")
    m = [m for m in w.pre.batch(bid)["members"] if m["reports"]][0]
    assert m["status"] == "Waiting for check" and m["reports"][0]["found"] == "pH 6.5, N 240"
    assert w.sender.texts == [(P1, TEXTS["en"]["values"])]
    w.go(15)
    assert [t[0] for t in w.sender.templates[2:]] == [P2]
    assert w.pre.report(m["reports"][0]["report_id"]).data == b"pH 6.5, N 240"
    w.pre.check(m["reports"][0]["report_id"], False)
    w.go(17)
    assert sorted(t[0] for t in w.sender.templates[3:]) == [P1, P2]


def test_other_messages_get_one_answer_a_day_and_the_reminders_go_on(w):
    bid = w.start()
    w.says("I will send tomorrow"); w.says("ok?", mid="m2")
    assert w.sender.texts == [(P1, TEXTS["en"]["ask"])] and w.status(bid) == "Replied"
    w.go(15)
    assert len(w.sender.templates) == 4
    w.says("busy", mid="m3")
    assert len(w.sender.texts) == 2
    w.pre.stop(bid)
    w.go(16); w.says("hello", mid="m4")
    assert len(w.sender.texts) == 2                          # a stopped batch answers nobody


@pytest.mark.parametrize("kind", ["audio", "video", "sticker"])
def test_a_voice_note_or_video_is_asked_for_as_a_photo(w, kind):
    w.start()
    w.meta({"messages": [{"id": "m1", "from": "91" + P1, "type": kind, kind: {"id": "x"}}]})
    assert w.sender.texts == [(P1, TEXTS["en"]["clear"])]


def test_a_word_file_is_asked_for_again_and_a_thumbs_up_is_not_answered(w):
    bid = w.start()
    w.meta({"messages": [{"id": "m0", "from": "91" + P1, "type": "reaction", "reaction": {"emoji": "x"}}]})
    assert w.sender.texts == [] and w.status(bid) == "Message sent"
    w.sends("a", b"PK a word file", kind="document")
    assert w.sender.texts == [(P1, TEXTS["en"]["clear"])] and w.status(bid) == "Replied"


def test_nothing_is_answered_once_he_stopped_or_has_sent_a_report(w):
    w.start()
    w.says("STOP"); w.says("hello", mid="m2"); w.sends("a", JPG, mid="m3")
    assert w.sender.texts == []
    w.sends("b", JPG, phone=P2, mid="m4"); w.says("thanks", phone=P2, mid="m5")
    assert w.sender.texts == [(P2, TEXTS["en"]["thanks"])]


def test_not_usable_a_day_later_waits_for_the_next_reminder(w):
    bid = w.start()
    w.sends("a", JPG)
    rid = [m for m in w.pre.batch(bid)["members"] if m["reports"]][0]["reports"][0]["report_id"]
    w.go(15, 12)
    w.pre.check(rid, False)                                  # he wrote to us more than 24 hours ago: no free text allowed
    assert len(w.sender.texts) == 1
    w.go(17)
    assert P1 in [t[0] for t in w.sender.templates[3:]]


def test_a_farmers_reply_can_be_tried_in_a_simulated_batch_only(tmp_path):
    sim = World(tmp_path, live=False)
    bid = sim.start()
    mid = sim.pre.batch(bid)["members"][0]["member_id"]
    sim.pre.simulate(mid, "pH 6.5")
    assert sim.pre.batch(bid)["counts"] == {"Waiting for check": 1, "Message sent": 1}
    (tmp_path / "x").mkdir()
    real = World(tmp_path / "x")
    with pytest.raises(ValueError):
        real.pre.simulate(real.pre.batch(real.start())["members"][0]["member_id"], "pH 6.5")
