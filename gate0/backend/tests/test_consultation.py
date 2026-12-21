"""Farmer consultation: plans, the question during a call, the month's count, the agronomist, and who may do what.
Gemini and Sarvam are fakes; every farmer, name and number is made up."""
import io
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer

import pytest

from test_callback_in import Dial as LineDial, T0 as LINE_T0
from test_visit_calls import Dial as VisitDial, FakeTrustAI, context, event, make as make_visits
from weathercall import db
from weathercall.adapters import farm_data as fd
from weathercall.adapters.farm_data_reader import FarmDataReader
from weathercall.adapters.mailer import RecordingMailer
from weathercall import consultation
from weathercall.consultation import IST, Consultations, ConsultationError, ask_gemini, plan_month
from weathercall.consultation_text import SAY, needs_agronomist, unsafe_answer
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.server import create_session_token, make_handler, start_consultation
from weathercall.service import DashboardService
from weathercall.visits import VisitCalls

CSV = ("Farmer ID,Farmer Name,Mobile Number,Village,District,State,Preferred Calling Language,Call Consent,Active,Email\n"
       "OWN1,Devi T,9000000001,Testpur,Bidar,Karnataka,Kannada,Yes,Yes,\n"
       "OWN2,Gopal Test,9000000005,Testpur,Bidar,Karnataka,Hindi,Yes,Yes,\n")
NOW = datetime(2026, 12, 19, 10, 0, tzinfo=IST)
SEED_Q = "Which tomato variety should I sow in January?"
ANSWERS = {"en": "Choose a variety that sells well near you.", "hi": "अपने बाज़ार में बिकने वाली किस्म चुनें।",
           "kn": "ನಿಮ್ಮ ಮಾರುಕಟ್ಟೆಯಲ್ಲಿ ಮಾರಾಟವಾಗುವ ತಳಿ ಆರಿಸಿ.", "te": "మీ మార్కెట్‌లో అమ్ముడయ్యే రకం ఎంచుకోండి."}


class Clock:
    def __init__(self, at=NOW):
        self.at = at

    def __call__(self):
        return self.at


class Gemini:
    """Stands in for Gemini: answers in the language asked for, and remembers what it was told."""

    def __init__(self, fail=None, **over):
        self.asked, self.fail, self.over = [], fail, over

    def __call__(self, question, ctx, lang):
        self.asked.append((question, ctx, lang))
        if self.fail:
            raise self.fail
        return {"risk": "safe", "reason": "", "answer": ANSWERS[lang], "summary": "Asked about varieties.", "model": "gemini-3.5-flash-lite",
                "input_tokens": 400, "output_tokens": 100, "cost_usd": 0.00037, **self.over}


def farmer(path, fid, name, phone="", agronomist="Asha Rao", language="en", **over):
    conn = db.connect(str(path))
    fd.ensure_schema(conn)
    fd.upsert(conn, "farmers", {"farmer_id": fid, "name": name, "phone": phone, "language": language, "consent": 1, "active": 1, "is_demo": 0,
                                "village": "Testpur", "district": "Bidar", "state": "Karnataka", "agronomist": agronomist, **over})
    fd.upsert(conn, "farms", {"farm_id": f"P-{fid}", "farmer_id": fid, "soil_type": "Red loam", "area_acres": 2})
    fd.upsert(conn, "crop_cycles", {"cycle_id": f"C-{fid}", "farm_id": f"P-{fid}", "farmer_id": fid, "crop": "Tomato", "status": "active"})


@pytest.fixture
def setup(tmp_path):
    made = []

    def go(gemini=None, clock=None, env=None):
        path = tmp_path / "c.db"
        farmer(path, "F1", "Devi Test", "9000000001")
        farmer(path, "F2", "Ravi Test", "9000000002", agronomist="Imran Test", language="kn")
        c = Consultations(str(path), FarmDataReader(str(path), include_demo=True), now=clock or Clock(), gemini=gemini or Gemini(),
                          env={"GATE0_AGENT_TOOL_TOKEN": "tool-token", "SARVAM_CONSULTATION_TOOL": "on", **(env or {})})
        c.path = path
        made.append(c)
        return c
    yield go
    for c in made:
        c.close()


# ---- plans ---------------------------------------------------------------------------------------------------------------
def test_the_plans_are_the_agreed_ones_and_a_changed_plan_stays_changed(setup):
    c = setup()
    assert [(p["name"], p["price_inr"], p["consultations"]) for p in c.plans()] == [("Starter", 100, 10), ("Standard", 150, 18), ("Pro", 250, 35)]
    c._do("UPDATE consult_plans SET price_inr=120 WHERE plan_id='starter'")
    assert setup().plans()[0]["price_inr"] == 120


def test_a_plan_is_given_changed_and_removed_and_who_did_it_is_kept(setup):
    c = setup()
    assert c.usage("F1")["plan_id"] == ""
    assert c.set_plan("F1", "starter", "boss")["limit"] == 10
    c.ask("F1", SEED_Q)
    up = c.set_plan("F1", "pro", "boss")
    assert (up["limit"], up["used"]) == (35, 1)                              # what was used in the month stays used
    assert c.subscribers()[0]["farmer_id"] == "F1" and c.subscribers()[1]["plan_id"] == ""
    assert c.set_plan("F1", "", "boss")["plan_id"] == ""
    assert [(r["old_plan"], r["new_plan"], r["who"]) for r in c._rows("SELECT * FROM consult_plan_log")].count(("pro", "", "boss")) == 1
    with pytest.raises(ValueError):
        c.set_plan("F1", "gold")
    with pytest.raises(KeyError):
        c.set_plan("NOBODY", "pro")


def test_a_plan_month_runs_from_the_day_it_started():
    start = datetime(2026, 1, 31, 9, 0, tzinfo=IST)
    assert [d.date().isoformat() for d in plan_month(start, datetime(2026, 2, 10, tzinfo=IST))] == ["2026-01-31", "2026-02-28"]
    assert [d.date().isoformat() for d in plan_month(start, datetime(2026, 3, 1, tzinfo=IST))] == ["2026-02-28", "2026-03-31"]
    assert plan_month(start, start)[0] == start


def test_two_plots_of_one_farmer_share_one_plan_and_one_count(setup):
    c = setup()
    farmer(c.path, "F9", "Devi Test", "9000000001")
    c.set_plan("F1", "starter")
    assert c.ask("F9", SEED_Q)["status"] == "answered"
    assert c.usage("F1")["used"] == c.usage("F9")["used"] == 1 and len(c.subscribers()) == 2
    c.farmer_removed("F1")                                                    # one plot's record deleted: the plan stays
    conn = db.connect(str(c.path))
    conn.execute("DELETE FROM farmers WHERE farmer_id='F1'")
    conn.commit()
    assert c.usage("F9")["plan_id"] == "starter"
    c.farmer_removed("F9")
    assert c._rows("SELECT * FROM consult_subscriptions") == []


# ---- what the farmer hears -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", ["en", "hi", "kn", "te"])
def test_no_plan_the_plans_are_explained_in_every_language_without_gemini(setup, lang):
    g = Gemini()
    c = setup(g)
    out = c.ask("F1", SEED_Q, lang)
    assert out["status"] == "no_plan" and g.asked == [] and out["language"] == lang
    assert all(x in out["say"] for x in ("Starter", "100", "10", "Standard", "150", "18", "Pro", "250", "35"))
    assert out["say"].startswith(SAY[lang]["no_plan"].split("{")[0]) and c.usage("F1")["used"] == 0


@pytest.mark.parametrize("lang", ["en", "hi", "kn", "te"])
def test_with_a_plan_gemini_answers_in_the_farmers_language(setup, lang):
    g = Gemini()
    c = setup(g)
    c.set_plan("F1", "starter")
    out = c.ask("F1", SEED_Q, {"en": "English", "hi": "Hindi", "kn": "kn-IN", "te": "Telugu"}[lang])
    assert (out["status"], out["say"]) == ("answered", ANSWERS[lang]) and c.usage("F1")["used"] == 1
    told = json.dumps(g.asked[0], ensure_ascii=False)
    assert "Tomato" in told and "Red loam" in told
    assert not any(x in told for x in ("Devi", "9000000001", "F1"))           # Gemini never gets who is asking


def test_the_language_comes_from_the_words_or_the_farmer_when_the_agent_does_not_say(setup):
    c = setup()
    c.set_plan("F1", "starter")
    assert c.ask("F1", "ಯಾವ ತಳಿ ಒಳ್ಳೆಯದು?")["language"] == "kn"
    c.set_plan("F2", "starter")
    assert c.ask("F2", "yava tali olleyadu?")["language"] == "kn"


def test_at_the_limit_a_bigger_plan_is_offered_and_gemini_is_not_asked(setup):
    g, clock = Gemini(), Clock()
    c = setup(g, clock)
    c.set_plan("F1", "starter")
    for n in range(10):
        assert c.ask("F1", SEED_Q, call_id=f"call-{n}")["status"] == "answered"
    assert c.ask("F1", "And which spacing?", call_id="call-9")["status"] == "answered"       # still on a call that counted
    asked = len(g.asked)
    out = c.ask("F1", SEED_Q, call_id="call-10")
    assert out["status"] == "limit" and len(g.asked) == asked
    assert "Standard" in out["say"] and "18" in out["say"] and "19 January" in out["say"]
    assert c.usage("F1") | {"used": 10, "left": 0} == c.usage("F1")
    c.set_plan("F1", "standard")                                             # the bigger plan works at once
    assert c.ask("F1", SEED_Q, call_id="call-11")["status"] == "answered" and c.usage("F1")["left"] == 7
    clock.at = datetime(2027, 1, 19, 10, 0, tzinfo=IST)                       # a new month of the plan
    assert c.usage("F1")["used"] == 0


def test_the_biggest_plan_at_its_limit_offers_no_other_plan(setup):
    c = setup()
    c.set_plan("F1", "pro")
    c._do("UPDATE consult_plans SET consultations=1 WHERE plan_id='pro'")
    c._do("DELETE FROM consult_plans WHERE plan_id<>'pro'")
    c.ask("F1", SEED_Q, call_id="a")
    say = c.ask("F1", SEED_Q, call_id="b")["say"]
    assert "move to" not in say and "19 January" in say


# ---- risky questions ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("q", [
    "How much mancozeb per litre?", "What dose of pesticide should I use?", "My tomato leaves are turning yellow", "How do I treat leaf curl?",
    "कौन सी दवा डालूं?", "पत्तों पर धब्बे हैं", "कीड़े लग गए हैं", "ಟೊಮೆಟೊ ಎಲೆ ಹಳದಿ ಆಗಿದೆ", "ಯಾವ ಔಷಧಿ ಸಿಂಪಡಿಸಬೇಕು?", "మిరప ఆకులకు మచ్చలు వచ్చాయి", "ఏ మందు వాడాలి?"])
def test_risky_questions_go_to_the_agronomist_without_gemini(setup, q):
    g, told = Gemini(), []
    c = setup(g)
    c.tell_team = lambda *a: told.append(a) or 1
    c.set_plan("F1", "starter")
    out = c.ask("F1", q)
    assert out["status"] == "agronomist" and g.asked == [] and out["say"] == SAY[out["language"]]["agronomist"]
    assert len(told) == 1 and told[0][1] == "F1" and told[0][3] == "Asha Rao"
    d = c.detail(out["consultation_id"])
    assert d["review"] == "to_review" and d["counted"] and d["team_told"] == 1


@pytest.mark.parametrize("q", [SEED_Q, "How many kg of onion seed per acre?", "which seed is disease resistant", "When should I sow red gram?", "गेहूं की बुवाई कब करें?", "सड़क के पास खेत है, क्या बोऊं?",
                               "ಈರುಳ್ಳಿ ಬಿತ್ತನೆಗೆ ಸರಿಯಾದ ಸಮಯ ಯಾವುದು?", "మిరప ఎప్పుడు నాటాలి?", "వర్షం ముందు ఏ పంట వేయాలి?"])
def test_crop_seed_and_planning_questions_are_not_held_back(q):
    assert not needs_agronomist(q)


@pytest.mark.parametrize("text,bad", [
    ("Mix 2 ml per litre of water.", True), ("Use Mancozeb on the leaves.", True), ("Treat the seed with 5 grams per kg.", True),
    ("Apply 50 kg urea per acre.", True), ("एक एकड़ में 50 किलो यूरिया डालें।", True), ("ಲೀಟರ್ ನೀರಿಗೆ 2 ಮಿಲಿ ಹಾಕಿ.", True), ("లీటరుకు 2 గ్రాములు కలపండి.", True),
    ("Sow 25 kg of seed per acre.", False), ("Grow ragi or red gram on your 10 acres.", False), ("Bengal gram needs little water.", False),
    ("Spray green gram with 2 grams per litre.", True), ("500 grams of seed is enough for one acre.", False), ("Give 20 litres of water per plant.", False),
    ("ಎಕರೆಗೆ 4 ಕೆಜಿ ಬೀಜ ಸಾಕು.", False), *((a, False) for a in ANSWERS.values())])
def test_an_answer_with_an_amount_or_a_pesticide_is_never_spoken(text, bad):
    assert bool(unsafe_answer(text)) == bad


def test_a_risky_gemini_answer_is_held_back_and_shown_to_the_agronomist_only_as_a_draft(setup):
    c = setup(Gemini(answer="Give 50 kg urea per acre."))
    c.set_plan("F1", "starter")
    out = c.ask("F1", "What should I do after sowing?")
    assert out["status"] == "agronomist" and "urea" not in out["say"]
    q = c.detail(out["consultation_id"])["asked"][0]
    assert q["draft"] == "Give 50 kg urea per acre." and "amount of a fertiliser" in q["reason"]


def test_when_gemini_is_not_sure_the_agronomist_gets_it(setup):
    c = setup(Gemini(risk="agronomist", answer="", reason="missing soil test"))
    c.set_plan("F1", "starter")
    out = c.ask("F1", SEED_Q)
    assert out["status"] == "agronomist" and c.detail(out["consultation_id"])["asked"][0]["reason"] == "Gemini: missing soil test"


# ---- things that go wrong --------------------------------------------------------------------------------------------------
def test_gemini_failing_gives_a_next_step_goes_to_the_agronomist_and_costs_the_farmer_nothing(setup):
    for exc in (ConsultationError("Gemini answered with an error (503)"), ValueError("secret detail")):
        c = setup(Gemini(fail=exc))
        c.set_plan("F1", "starter")
        out = c.ask("F1", SEED_Q, "hi", call_id=str(type(exc)))
        assert out["status"] == "failed" and out["say"] == SAY["hi"]["failed"] and c.usage("F1")["used"] == 0
        d = c.detail(out["consultation_id"])
        assert d["review"] == "to_review" and "secret detail" not in json.dumps(d)


class Web:
    """Google's side of the request."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        r = self.replies.pop(0)
        if isinstance(r, int):
            raise urllib.error.HTTPError(req.full_url, r, "no", {}, io.BytesIO(b"{}"))
        if isinstance(r, Exception):
            raise r
        return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": r}]}}],
                                      "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100, "thoughtsTokenCount": 100}}).encode())


def test_the_gemini_request_hides_the_key_counts_the_cost_and_tries_a_second_model():
    good = json.dumps({"risk": "safe", "answer": ANSWERS["en"], "summary": "s"})
    web = Web(503, good)
    got = ask_gemini(SEED_Q, {}, "en", env={"GEMINI_API_KEY": "k-123"}, opener=web)
    assert got["answer"] == ANSWERS["en"] and got["model"] == "gemini-3.1-flash-lite" and got["cost_usd"] == pytest.approx(0.00055)
    assert all("k-123" not in r.full_url and r.get_header("X-goog-api-key") == "k-123" for r in web.requests)


def test_gemini_is_told_to_answer_what_to_grow_also_when_the_soil_is_not_known():
    web = Web(json.dumps({"risk": "safe", "answer": ANSWERS["en"], "summary": "s"}))
    ask_gemini("I have 10 acres, what can I grow?", {}, "en", env={"GEMINI_API_KEY": "k"}, opener=web)     # the farmer's question, 19 Dec 2026
    assert "even when his soil or water is not known" in web.requests[0].data.decode()


def test_a_busy_gemini_is_asked_three_times_within_what_sarvam_waits():
    good = json.dumps({"risk": "safe", "answer": ANSWERS["en"], "summary": "s"})       # a real call, 19 Dec 2026: the one second model was too slow
    web = Web(503, TimeoutError(), good)
    assert ask_gemini(SEED_Q, {}, "en", env={"GEMINI_API_KEY": "k-123"}, opener=web)["answer"] == ANSWERS["en"]
    assert [r.full_url.split("models/")[1].split(":")[0] for r in web.requests] == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]
    assert consultation.GEMINI_TRIES * consultation.GEMINI_TIMEOUT_S + 2 < 25


@pytest.mark.parametrize("replies,why", [((401,), "(401)"), ((503, TimeoutError(), 429), r"(503); then Gemini could not be reached (TimeoutError); then Gemini answered with an error (429)"),
                                         (("not json", "{}", "[]"), "could not be read"),
                                         ((json.dumps({"risk": "safe", "answer": ANSWERS["hi"]}),) * 3, "another language")])
def test_a_gemini_answer_that_cannot_be_used_is_an_error_without_secrets(replies, why):
    with pytest.raises(ConsultationError) as e:
        ask_gemini(SEED_Q, {}, "en", env={"GEMINI_API_KEY": "k-123"}, opener=Web(*replies))
    assert why in str(e.value) and "k-123" not in str(e.value)
    with pytest.raises(ConsultationError, match="not set up"):
        ask_gemini(SEED_Q, {}, "en", env={}, opener=Web())


def test_sarvam_failing_loses_nothing_and_the_transcript_is_asked_for_again(setup):
    clock = Clock()
    c = setup(clock=clock)
    c.set_plan("F1", "starter")
    cid = c.ask("F1", SEED_Q)["consultation_id"]
    assert c.detail(cid)["record"] == "waiting"

    def broken(*_):
        raise ConnectionError("x")
    assert c.call_ended(["F1"], "20261219/a", clock.at + timedelta(minutes=1), 60, broken) == cid
    d = c.detail(cid)
    assert d["transcript"] == [] and d["asked"][0]["said"] == ANSWERS["en"] and d["record"] == "here" and c.usage("F1")["used"] == 1
    c.outputs_of = broken
    clock.at += timedelta(minutes=11)
    assert c.fill_missing() == 0
    c.outputs_of = lambda a: {"call_summary": "He asked about seeds.", "transcript": [{"speaker": "Farmer", "text": "call 9000000001"}]}
    assert c.fill_missing() == 0                                              # not asked again at once
    clock.at += timedelta(minutes=11)
    assert c.fill_missing() == 1
    d = c.detail(cid)
    assert d["summary"] == "He asked about seeds." and "9000000001" not in json.dumps(d["transcript"])
    c.recording_of = broken
    with pytest.raises(RuntimeError, match="try again"):
        c.recording(cid)


def test_a_call_sarvam_never_reports_says_so(setup):
    clock = Clock()
    c = setup(clock=clock)
    cid = c.ask("F1", SEED_Q)["consultation_id"]
    clock.at += timedelta(hours=2)
    assert c.detail(cid)["record"] == "missing"


# ---- once, whatever is repeated ---------------------------------------------------------------------------------------------
def test_one_call_is_one_consultation_and_counts_once_however_often_anything_is_sent(setup):
    g = Gemini()
    c = setup(g)
    c.set_plan("F1", "starter")
    first = c.ask("F1", SEED_Q)
    assert c.ask("F1", "  which tomato variety should I sow in january? ") == first and len(g.asked) == 1    # asked twice by Sarvam
    c.ask("F1", "And what spacing?")
    out = {"call_summary": "s", "transcript": [{"speaker": "Farmer", "text": "q"}]}
    for _ in range(3):
        assert c.call_ended(["F1"], "20261219/a", NOW + timedelta(minutes=2), 90, out) == first["consultation_id"]
    assert len(c.calls()) == 1 and c.calls()[0]["questions"] == 2 and c.usage("F1")["used"] == 1
    second = c.ask("F1", SEED_Q)                                             # he rings again: a new call
    assert second["consultation_id"] != first["consultation_id"] and c.usage("F1")["used"] == 2


def test_the_same_question_sent_twice_at_the_same_moment_is_asked_once(setup):
    class Slow(Gemini):
        def __call__(self, *a):
            threading.Event().wait(0.3)
            return super().__call__(*a)
    g, got = Slow(), []
    c = setup(g)
    c.set_plan("F1", "starter")
    ts = [threading.Thread(target=lambda: got.append(c.ask("F1", SEED_Q, call_id="x"))) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(g.asked) == 1 and len(got) == 4 and all(x == got[0] for x in got) and c.usage("F1")["used"] == 1


def test_a_call_cannot_ask_without_end(setup):
    g = Gemini()
    c = setup(g)
    c.set_plan("F1", "starter")
    got = [c.ask("F1", f"Question number {n}?", call_id="a")["status"] for n in range(22)]
    assert got == ["answered"] * 20 + ["unavailable"] * 2 and len(g.asked) == 20


def test_a_call_with_no_question_or_of_somebody_else_adds_nothing(setup):
    c = setup()
    asked = []
    assert c.call_ended(["F1"], "20261219/a", NOW, 60, lambda: asked.append(1)) == "" and not asked
    c.ask("F1", SEED_Q)
    assert c.call_ended(["F2"], "20261219/b", NOW, 60, {}) == ""
    assert c.call_ended(["F1"], "20261219/c", NOW + timedelta(hours=5), 60, {}) == ""              # another call, later


def test_the_cost_is_gemini_and_the_call_and_nothing_for_a_simulated_call(setup):
    c = setup()
    c.set_plan("F1", "starter")
    cid = c.ask("F1", SEED_Q)["consultation_id"]
    c.call_ended(["F1"], "20261219/a", NOW, 90, {})
    cost = c.detail(cid)["cost"]
    assert cost["gemini_inr"] == pytest.approx(0.0333) and cost["call_inr"] == pytest.approx(2 * 3.5 + 3 * 0.2)
    sim = c.ask("F1", SEED_Q)["consultation_id"]
    c.call_ended(["F1"], "mock-1", NOW, 90, {})
    assert c.detail(sim)["simulated"] and c.detail(sim)["cost"]["call_inr"] == 0 and not c.detail(sim)["recording"]


# ---- the agronomist ---------------------------------------------------------------------------------------------------------
def test_the_agronomists_answer_is_kept_once_and_the_farmer_gets_the_message(setup):
    c, sent = setup(), []
    c.tell_farmer = lambda *a: sent.append(a) or ("sent", "")
    c.set_plan("F1", "starter")
    cid = c.ask("F1", "How do I treat leaf curl?")["consultation_id"]
    assert c.overview()["to_review"] == 1
    for bad in (("answer", "", "", "Asha Rao"), ("answer", "Remove the plants.", "", ""), ("done", "", "", ""),
                ("answer", "ring 9000000001", "", "Asha Rao"), ("other", "x", "x", "x")):
        with pytest.raises(ValueError):
            c.review(cid, *bad, "boss")
    d = c.review(cid, "answer", "Remove the curled plants.", "", "Asha Rao", "boss")
    assert d["review"] == "reviewed" and d["reviewed_by"] == "Asha Rao (entered by boss)" and d["farmer_told"] == "sent by email"
    assert len(sent) == 1 and "Remove the curled plants." in sent[0][2] and c.overview()["to_review"] == 0
    with pytest.raises(RuntimeError):
        c.review(cid, "done", "", "again", "", "boss")


def test_the_agent_tool_wants_a_signed_reference_that_is_not_old(setup):
    clock = Clock()
    c = setup(clock=clock)
    ref = c.ref("F1")
    body = {"consult_ref": ref, "question": SEED_Q, "language": "English"}
    for bad in ("", "F1", "F2" + ref[2:], ref[:-1] + ("0" if ref[-1] != "0" else "1")):
        assert c.agent_tool({**body, "consult_ref": bad})[0] == 404
    assert c.agent_tool(body)[1]["status"] == "no_plan"
    assert c.agent_tool({**body, "question": " "})[1]["status"] == "again"
    farmer(c.path, "F1", "Devi Test", "9000000001", consent=0)
    assert c.agent_tool(body)[1]["status"] == "unavailable"
    clock.at += timedelta(days=1)
    assert c.agent_tool(body)[0] == 200                                        # yesterday's list, if today's did not reach the line
    clock.at += timedelta(days=1)
    assert c.agent_tool(body)[0] == 404 and c.agent_tool({**body, "consult_ref": c.ref("F1")})[0] == 200
    assert setup(env={"GATE0_AGENT_TOOL_TOKEN": "another"}).agent_tool({**body, "consult_ref": c.ref("F1")})[0] == 404
    assert setup(env={"GATE0_AGENT_TOOL_TOKEN": ""}).agent_tool(body)[0] == 503
    assert setup(env={"SARVAM_CONSULTATION_TOOL": ""}).ref("F1") == ""          # the agent does not know the variable yet


# ---- with Agrythm Connect around it --------------------------------------------------------------------------------------------
TOOL = {"GATE0_AGENT_TOOL_TOKEN": "tool-token", "SARVAM_CONSULTATION_TOOL": "on"}


def test_a_farmer_who_rings_is_known_to_the_line_and_the_call_is_added_to_the_consultation(tmp_path):
    path, dial, clock = str(tmp_path / "c.db"), LineDial(), Clock(LINE_T0)
    farmer(path, "F1", "Devi Test", "9000000001")
    farmer(path, "F8", "Devi Test", "9000000001")                             # her second plot: the same number
    s = DashboardService(path, dialler=dial, env={"GATE0_WEATHER": "mock"}, now=clock, mailer=RecordingMailer())
    s.async_inbound = False
    v = VisitCalls(s, env={}, dialler=dial, trust_ai=FakeTrustAI(), background=False)
    c = start_consultation(s, v, path, path, TOOL, gemini=Gemini(), now=clock)
    make_handler(s, {"*"}, visits=v)                                          # ties the line to the plans
    assert dial.pushed("F1") is None
    c.set_plan("F1", "starter")
    ref = dial.pushed("F1")["variables"]["consult_ref"]
    assert s._get_setting("inbound_consult") == "on"                          # the whole list goes again once it is switched on
    s.dialler.pushes.clear()
    c.set_plan("F1", "standard")
    assert dial.pushed("F1")["variables"]["consult_ref"] == ref               # at once, though nothing else changed today
    c.set_plan("F8", "starter")                                               # both records on the line now
    clock.at += timedelta(minutes=5)
    cid = c.agent_tool({"consult_ref": ref, "question": SEED_Q})[1]["consultation_id"]
    dial.inbound_out["transcript"] = [{"speaker": "Farmer", "text": SEED_Q}]
    clock.at += timedelta(minutes=2)
    dial.calls_in.append(("0001", ProviderCallResult(AttemptStatus.ANSWERED, provider_call_id="IN-7", duration_s=100), clock.at))
    s.sync_inbound()
    s.sync_inbound()
    d = c.detail(cid)
    assert d["record"] == "here" and d["duration_s"] == 100 and d["transcript"][0]["text"] == SEED_Q and c.usage("F8")["used"] == 1
    c.close()


def test_a_call_we_make_carries_the_reference_and_its_record_comes_back(tmp_path):
    class Asks(VisitDial):
        def place(self, phone, language_name, variables):
            self.heard = c.agent_tool({"consult_ref": variables["consult_ref"], "question": SEED_Q})[1]
            return super().place(phone, language_name, variables)
    path, dial = str(tmp_path / "v.db"), Asks()
    farmer(path, "TA-F001", "Devi Test", "9000000001")
    clock = Clock(datetime(2026, 12, 2, 12, 0, tzinfo=IST))
    v = make_visits(tmp_path, dial, FakeTrustAI(context()), now=clock)
    c = start_consultation(v._service, v, path, path, TOOL, gemini=Gemini(), now=clock)
    v.handle_event(*event())
    d = c.detail(dial.heard["consultation_id"])
    assert dial.heard["status"] == "no_plan" and d["record"] == "here" and d["summary"] == "The farmer thanked us."
    c.close()


def test_the_agronomist_gets_the_escalation_email_once(tmp_path):
    path = str(tmp_path / "v.db")
    farmer(path, "F1", "Devi Test", "9000000001")
    v = make_visits(tmp_path, VisitDial())
    s = v._service
    s.app_settings.background = False
    s.app_settings.save({"contacts": [{"name": "Asha Rao", "email": "asha@example.org", "gets": "own"}], "notify_on": True}, by="boss")
    c = start_consultation(s, v, path, path, TOOL, gemini=Gemini())
    c.set_plan("F1", "starter")
    c.ask("F1", "How do I treat leaf curl?", call_id="a")
    c.ask("F1", "Which dose?", call_id="a")
    s.app_settings.deliver()
    assert [m[0] for m in s.mailer.sent] == ["asha@example.org"]
    assert "leaf curl" in s.mailer.sent[0][2] and "9000000001" not in str(s.mailer.sent)
    c.close()


@pytest.fixture
def api(tmp_path):
    path = str(tmp_path / "v.db")
    farmer(path, "F1", "Devi Test", "9000000001")
    v = make_visits(tmp_path, VisitDial())
    fd.upsert(db.connect(path), "farmers", {"farmer_id": "TA-F001", "name": "Demo Farmer", "is_demo": 1})
    v._service.import_csv(CSV)                                                # the dashboard's own farmers: F1 and F2 of another list
    c = start_consultation(v._service, v, path, path, TOOL, gemini=Gemini())
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(v._service, {"*"}, token="T", require_auth=True, visits=v))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, body=None, session="ops_manager", method=None):
        head = {"X-API-Token": "T"}                                           # the Cloudflare Worker adds the API token
        if session:
            head["Authorization"] = f"Bearer {create_session_token('boss', role=session)}"
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api{path}", headers=head, method=method,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if "json" in r.headers["Content-Type"] else raw)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    call.c = c
    yield call
    srv.shutdown()
    srv.server_close()
    c.close()


def test_the_page_lists_every_real_farmer_once_and_no_demo_farmer(api):
    rows = api("/consultation/subscriptions")[1]["farmers"]
    assert sorted((r["name"], len(r["farmer_ids"])) for r in rows) == [("Devi Test", 2), ("Gopal Test", 1)]
    assert "900000000" not in json.dumps(rows)                                # no phone numbers
    assert {r["blocked"] for r in rows} == {""}
    for change, why in (({"active": False}, "inactive"), ({"active": True, "call_consent": False}, "no_consent")):      # the page warns
        api("/farmers/OWN2", change, method="PUT")
        assert next(r for r in api("/consultation/subscriptions")[1]["farmers"] if r["farmer_id"] == "OWN2")["blocked"] == why


def test_a_plan_is_not_given_to_a_farmer_who_could_not_use_it(api):
    """Found on a real call, 19 Dec 2026: an inactive farmer with a plan heard that the number is not registered."""
    plan = {"farmer_id": "OWN2", "plan_id": "starter"}
    api("/farmers/OWN2", {"active": False}, method="PUT")
    code, out = api("/consultation/subscriptions", plan)
    assert code == 400 and "inactive" in out["error"] and api("/consultation/usage?farmer_id=OWN2")[1]["plan"] == ""
    assert api("/consultation/subscriptions", {**plan, "activate": True})[1]["plan"] == "Starter"          # in one step
    assert next(f for f in api("/farmers")[1] if f["farmer_id"] == "OWN2")["active"] == "Yes"
    api("/farmers/OWN2", {"call_consent": False}, method="PUT")
    assert "not agreed" in api("/consultation/subscriptions", {**plan, "plan_id": "pro", "activate": True})[1]["error"]     # never assumed
    assert api("/consultation/subscriptions/remove", plan)[0] == 200                                       # removing always works
    fd.upsert(db.connect(api.c.target), "farmers", {"farmer_id": "F1", "active": 0})
    assert "Trust AI" in api("/consultation/subscriptions", {"farmer_id": "F1", "plan_id": "pro", "activate": True})[1]["error"]


def test_anyone_signed_in_gives_plans_and_nobody_else_sees_anything(api):
    plan = {"farmer_id": "F1", "plan_id": "starter"}
    for path in ("overview", "calls", "subscriptions"):
        assert api(f"/consultation/{path}", session="")[0] == 401             # the API token alone is a stranger's too
        assert api(f"/consultation/{path}", session="operator")[0] == 200
    assert api("/consultation/subscriptions", plan, session="")[0] == 401
    assert api("/consultation/subscriptions/remove", plan, session="")[0] == 401
    assert api("/consultation/subscriptions", plan, session="operator")[1]["plan"] == "Starter"
    assert api.c._one("SELECT who FROM consult_plan_log")["who"] == "boss"
    assert api("/consultation/usage?farmer_id=OWN1")[1]["limit"] == 10        # the same number in the dashboard's own list
    assert api("/consultation/subscriptions", {"farmer_id": "F1", "plan_id": "gold"})[0] == 400
    assert api("/consultation/subscriptions", {"farmer_id": "NOBODY", "plan_id": "pro"})[0] == 404
    assert api("/consultation/subscriptions/remove", plan)[1]["plan"] == ""


def test_the_agent_asks_over_http_and_the_dashboard_shows_it(api):
    body = {"consult_ref": api.c.ref("F1"), "question": "How do I treat leaf curl?", "language": "Kannada"}
    api("/consultation/subscriptions", {"farmer_id": "F1", "plan_id": "starter"})
    assert api("/agent/consultation", {**body, "consult_ref": "F1.20261219.0"}, session="")[0] == 404
    code, out = api("/agent/consultation", body, session="")
    assert code == 200 and out["say"] == SAY["kn"]["agronomist"]
    cid = out["consultation_id"]
    api.c.call_ended(["F1"], "20261219/a", api.c.now(), 30, {})
    api.c.recording_of = lambda a: b"RIFFsound"
    assert api(f"/consultation/calls/{cid}/recording") == (200, b"RIFFsound")
    assert api(f"/consultation/calls/{cid}/recording", session="operator")[0] == 403
    assert not api(f"/consultation/calls/{cid}", session="operator")[1]["can_download"]
    answer = {"action": "answer", "answer": "Remove the plants.", "agronomist": "Asha Rao"}
    assert api(f"/consultation/calls/{cid}/review", answer, session="")[0] == 401
    assert api(f"/consultation/calls/{cid}/review", answer, session="operator")[1]["review"] == "reviewed"
    assert api(f"/consultation/calls/{cid}/review", answer)[0] == 409
    over = api("/consultation/overview")[1]
    assert (over["subscribers"], over["month"], over["to_review"], over["ready"]["agent"]) == (1, 1, 0, True)
    assert api("/consultation/calls/NOPE")[0] == 404 and api("/consultation/nothing")[0] == 404


def test_deleting_a_farmer_ends_the_plan_and_keeps_the_history(api):
    api("/consultation/subscriptions", {"farmer_id": "OWN2", "plan_id": "starter"})
    api.c.ask("OWN2", SEED_Q)
    assert api("/farmers/OWN2", method="DELETE")[0] == 200
    assert api.c._rows("SELECT * FROM consult_subscriptions") == [] and len(api("/consultation/calls")[1]["calls"]) == 1
    api("/consultation/subscriptions", {"farmer_id": "F1", "plan_id": "pro"})
    assert api("/farmers/F1/cancel-waiting", {})[0] == 200                     # Trust AI says so when a farmer is deleted there
    assert api.c._one("SELECT farmer_id FROM consult_subscriptions")["farmer_id"] == "OWN1"      # the same number's other record
