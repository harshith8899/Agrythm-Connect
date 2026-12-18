"""The field notes MCP server: JSON-RPC over stdio, tools over the demo's HTTP API, phones masked."""
import io
import json
import sys
import urllib.error
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_mock_trust_ai import app  # noqa: E402
import mcp_server as M  # noqa: E402
from server import route_get, route_post  # noqa: E402


class FakeConnect:
    """Agrythm Connect's API as the tool sees it: a sign-in, the reads, and every write recorded."""
    def __init__(self, calls=None):
        self.calls = calls or []
        self.posted, self.logins, self.expire_once = [], 0, False
        self.settings = {"evening_call": "", "call_mode": "immediate", "attempts": 3}
        self.audio = {"C-REAL": b"RIFF....WAVEfmt "}

    def answer(self, method, path, body, auth):
        if path == "/api/auth/login":
            self.logins += 1
            return 200, {"token": f"T{self.logins}"}, "application/json"
        if not auth.startswith("Bearer T") or self.expire_once:
            self.expire_once = False
            return 401, {"error": "unauthorized"}, "application/json"
        if method == "POST":
            self.posted.append((path, body))
            if path == "/api/settings":
                self.settings.update(body["changes"])
                return 200, {"values": self.settings}, "application/json"
            return 200, {"ok": True, "path": path}, "application/json"
        if path == "/api/calls":
            return 200, self.calls, "application/json"
        if path.endswith("/recording"):
            cid = urllib.parse.unquote(path.split("/")[3])
            if cid in self.audio:
                return 200, self.audio[cid], "audio/wav"
            return 200, {"available": False, "reason": "Simulated call — no live audio recording."}, "application/json"
        if path.endswith("/translation"):
            return 200, [{"speaker": "Agent", "text": "Hello"}], "application/json"
        if path.startswith("/api/calls/"):
            return 200, {"call_id": path.split("/")[3], "transcript": [{"speaker": "Farmer", "text": "Houdu"}],
                         "call_packet": {"phone": "9876543210"}}, "application/json"
        if path.startswith("/api/cases/owners"):
            return 200, [{"owner": "Chetan Dabke", "role": "agronomist"}], "application/json"
        if path.startswith("/api/cases"):
            return 200, [{"case_id": "ESC-1", "farmer_id": "TA-F010", "call_state": "S12", "assigned_owner": "Chetan Dabke",
                          "escalation_reason": "asked about the price"},
                         {"case_id": "EV-2", "farmer_id": "TA-F010", "call_state": "S04"}], "application/json"
        if path.endswith("/call-options"):
            return 200, {"visit_acknowledgement": {"why": "No field visit recorded yet"}, "prescription": {"why": ""}}, \
                "application/json"
        if path == "/api/settings":
            return 200, {"values": self.settings, "history": []}, "application/json"
        if path in ("/api/messages", "/api/alerts"):
            return 200, [{"farmer_id": "TA-F010", "channel": "email", "status": "sent"}], "application/json"
        return 200, {"ok": True}, "application/json"


class Resp(io.BytesIO):
    def __init__(self, data=b"", kind="application/json"):
        super().__init__(data)
        self.headers = {"Content-Type": kind}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def wire(a, calls=None, connect=None):
    """An opener that answers the MCP server's HTTP: the real Mock Trust AI routes in process, and a FakeConnect."""
    connect = connect or FakeConnect(calls)

    def opener(req, timeout=None):
        u = urllib.parse.urlsplit(req.full_url)
        hdrs = {k: v for k, v in req.header_items()}
        body = json.loads(req.data or b"{}") if req.data else {}
        if u.port == 8000:
            code, out, kind = connect.answer(req.get_method(), u.path, body, hdrs.get("Authorization", ""))
            if code >= 400:
                raise urllib.error.HTTPError(req.full_url, code, "no", {}, io.BytesIO(json.dumps(out).encode()))
            return Resp(out if isinstance(out, bytes) else json.dumps(out).encode(), kind)
        if req.get_method() == "GET":
            code, out = route_get(a, u.path, "", hdrs, {})
        else:
            code, out = route_post(a, u.path, body, "", hdrs)
        if code >= 400:
            raise M.ApiError(f"{code}: {out}")
        return Resp(json.dumps(out, default=str).encode())
    f = M.Field(opener=opener)
    f.user, f.password, f.session, f.token = "demo", "test-only", "", ""
    f.recordings = Path(a.target).parent / "recordings"            # the test's own folder, never the real one
    f.connect_fake = connect
    return f


def call(field, tool, **args):
    out = M.handle(field, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
    return out["result"]


def test_handshake_and_tool_list():
    f = M.Field(opener=lambda *a, **k: None)
    init = M.handle(f, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["capabilities"] == {"tools": {}}
    assert M.handle(f, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    names = [t["name"] for t in M.handle(f, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]]
    assert names[:8] == ["list_farmers", "get_farmer", "list_calls", "get_call", "get_recording", "list_escalations",
                         "list_messages", "list_alerts"]
    assert {"add_farmer", "edit_farmer", "change_settings", "set_calls_real", "call_now", "cancel_calls", "stop_calls",
            "update_escalation", "mark_products_ready", "remove_farmer", "import_farmers"} <= set(names)
    assert all(hasattr(M.Field, n) for n in names)


def sc(out):
    return out["structuredContent"]


def test_read_and_write_through_the_demo_with_phones_masked(tmp_path):
    a = app(tmp_path)
    f = wire(a, calls=[{"event_id": "EV-1", "farmer_id": "x", "status": "completed", "summary": "Call 9876543210 back"}])
    farmers = sc(call(f, "list_farmers"))["farmers"]
    assert farmers and "9876543210" not in json.dumps(farmers)
    fid = farmers[0]["farmer_id"]
    assert sc(call(f, "get_farmer", farmer_id=fid))
    first = sc(call(f, "record_visit", farmer=fid, observations="Leaf spots on a few plants"))
    assert first["status"] == "needs_confirmation" and "Leaf spots" in first["ask_the_person"]
    assert sc(call(f, "record_visit", farmer=fid, observations="Leaf spots on a few plants", confirmed=True)).get("status") \
        not in ("needs_answer", "needs_confirmation")
    assert "isError" not in call(f, "save_advisory", farmer=fid, kind="custom", advice="Stop watering for two days.",
                                 confirmed=True)
    assert "isError" not in call(f, "approve_advisory", farmer=fid, confirmed=True)
    calls = sc(call(f, "list_calls", farmer_id="x"))["calls"]
    assert calls[0]["summary"] == "Call ******3210 back"


def test_it_asks_which_farmer_and_what_was_seen_and_changes_nothing(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    before = json.dumps(sc(call(f, "list_farmers")), sort_keys=True)
    q = sc(call(f, "record_visit", observations="leaf spots"))           # "the observation is leaf spots": which farm?
    assert q["status"] == "needs_answer" and "Which farmer" in q["ask_the_person"] and q["options"]
    q = sc(call(f, "record_visit", farmer="nobody-like-this", observations="leaf spots"))
    assert q["status"] == "needs_answer" and "No farmer" in q["ask_the_person"]
    fid = sc(call(f, "list_farmers"))["farmers"][0]["farmer_id"]
    assert sc(call(f, "record_visit", farmer=fid))["ask_the_person"].startswith("What did you see")
    assert sc(call(f, "save_advisory", farmer=fid))["status"] == "needs_answer"                 # custom or product?
    assert sc(call(f, "save_advisory", farmer=fid, kind="product", steps=[{"product": "Mancozeb"}]))["status"] == "needs_answer"
    assert sc(call(f, "approve_advisory", farmer=fid))["status"] == "needs_confirmation"
    assert json.dumps(sc(call(f, "list_farmers")), sort_keys=True) == before                   # nothing changed


def test_two_plots_of_one_name_ask_which_plot():
    rows = [{"farmer_id": "A", "name": "Ravi", "village": "Halbarga", "plot": "190/8"},
            {"farmer_id": "B", "name": "Ravi", "village": "Halbarga", "plot": "190/7"}]
    f = M.Field(opener=lambda req, timeout=None: Resp(json.dumps(rows).encode()))
    q = sc(call(f, "record_visit", farmer="Ravi", observations="Leaf spots"))
    assert q["status"] == "needs_answer" and "Which plot" in q["ask_the_person"] and len(q["options"]) == 2
    assert sc(call(f, "record_visit", farmer="Ravi 190/7", observations="Leaf spots"))["status"] == "needs_confirmation"


def test_the_web_transport_needs_the_secret(monkeypatch):
    import threading, urllib.request, urllib.error
    from http.server import ThreadingHTTPServer
    started = {}
    real = ThreadingHTTPServer.__init__

    def grab(self, addr, h):
        real(self, ("127.0.0.1", 0), h)
        started["srv"] = self
    monkeypatch.setattr(ThreadingHTTPServer, "__init__", grab)
    secret = "s" * 30
    threading.Thread(target=M.serve_http, args=(M.Field(opener=lambda *a, **k: None), 0, secret), daemon=True).start()
    while "srv" not in started:
        pass
    port = started["srv"].server_address[1]
    post = lambda path, body: urllib.request.urlopen(urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}))
    ok = json.loads(post(f"/mcp/{secret}", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).read())
    assert len(ok["result"]["tools"]) == len(M.TOOLS)
    try:
        post("/mcp/wrong", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert False
    except urllib.error.HTTPError as e:
        assert e.code == 404
    started["srv"].shutdown()


def test_errors_come_back_as_tool_errors(tmp_path):
    f = wire(app(tmp_path))
    assert M.handle(f, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "nope"}})["error"]


def test_approval_is_in_the_name_of_the_plots_agronomist_not_the_tool(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    rec = sc(call(f, "list_farmers"))["farmers"][0]
    fid = rec["farmer_id"]
    call(f, "save_advisory", farmer=fid, kind="custom", advice="Drain the standing water today.", confirmed=True)
    call(f, "approve_advisory", farmer=fid, confirmed=True)
    adv = sc(call(f, "get_farmer", farmer_id=fid))
    assert "Field assistant" not in json.dumps(adv)
    assert rec["agronomist"] and rec["agronomist"] in json.dumps(adv)


def test_add_farmer_asks_for_what_is_missing_reads_back_then_adds(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    before = sc(call(f, "list_farmers"))["count"]
    q = sc(call(f, "add_farmer", name="Ramesh Gowda"))
    assert q["status"] == "needs_answer" and "village" in q["ask_the_person"]
    q = sc(call(f, "add_farmer", name="Ramesh Gowda", village="Hokrana B"))
    assert q["status"] == "needs_answer" and "language" in q["ask_the_person"] and "Kannada" in q["options"]
    q = sc(call(f, "add_farmer", name="Ramesh Gowda", village="Hokrana B", language="Kannada", crop="Watermelon"))
    assert q["status"] == "needs_answer" and "agronomist" in q["ask_the_person"] and "Field assistant" not in q["options"]
    args = dict(name="Ramesh Gowda", village="Hokrana B", language="Kannada", crop="Watermelon",
                agronomist="Chetan Dabke", plot="45/2", phone="9876501234")
    r = call(f, "add_farmer", **args)
    back = sc(r)
    assert back["status"] == "needs_confirmation" and "plot 45/2" in back["ask_the_person"]
    assert "9876501234" not in json.dumps(r) and "******1234" in back["ask_the_person"]   # read back masked
    assert sc(call(f, "list_farmers"))["count"] == before                                   # nothing saved yet
    done = sc(call(f, "add_farmer", confirmed=True, **args))
    fid = done["added"]
    rec = a._record(fid)
    assert rec["name"] == "Ramesh Gowda" and rec["language"] == "kn" and rec["_phone"] == "9876501234"
    assert rec["crop_cycle"]["crop"] == "Watermelon" and rec["crop_cycle"]["variety"] == ""
    assert rec["team"]["agronomist"] == "Chetan Dabke"
    assert rec["land_record"]["survey_no"] == "45" and rec["land_record"]["hissa_no"] == "2"


def test_add_farmer_asks_before_adding_the_same_farmer_twice(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    args = dict(name="Ramesh Gowda", village="Hokrana B", language="kn", crop="Watermelon", agronomist="Chetan Dabke",
                plot="45/2", confirmed=True)
    sc(call(f, "add_farmer", **args))
    again = sc(call(f, "add_farmer", **{**args, "plot": "45/3"}))
    assert again["status"] == "needs_answer" and "another plot" in again["ask_the_person"]
    second = sc(call(f, "add_farmer", another_plot=True, **{**args, "plot": "45/3"}))
    assert second.get("added")


def test_edit_farmer_reads_back_and_changes_details_and_phone(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    fid = sc(call(f, "add_farmer", name="Ramesh Gowda", village="Hokrana B", language="kn", crop="Watermelon",
                  agronomist="Chetan Dabke", confirmed=True))["added"]
    q = sc(call(f, "edit_farmer", farmer=fid))
    assert q["status"] == "needs_answer" and "phone" in q["ask_the_person"]
    q = sc(call(f, "edit_farmer", farmer=fid, changes={"colour": "red"}))
    assert q["status"] == "needs_answer" and "colour" in q["ask_the_person"]
    changes = {"phone": "9876505678", "plot": "Sy 190/8", "language": "Hindi", "variety": "Sugar Baby"}
    r = call(f, "edit_farmer", farmer=fid, changes=changes)
    assert sc(r)["status"] == "needs_confirmation" and "9876505678" not in json.dumps(r)
    assert a._record(fid)["_phone"] == ""                                         # nothing changed before the yes
    sc(call(f, "edit_farmer", farmer=fid, changes=changes, confirmed=True))
    rec = a._record(fid)
    assert rec["_phone"] == "9876505678" and rec["language"] == "hi"
    assert rec["land_record"]["survey_no"] == "190" and rec["land_record"]["hissa_no"] == "8"
    assert rec["crop_cycle"]["variety"] == "Sugar Baby"


def test_calls_transcripts_in_english_and_recordings(tmp_path):
    a = app(tmp_path)
    f = wire(a, calls=[{"call_id": "C-REAL", "farmer_id": "TA-F010", "call_type": None, "call_date": "2026-12-18",
                        "summary": "ok", "phone_number": "+919876543210", "transcript": [{"speaker": "Agent", "text": "Hi"}]},
                       {"call_id": "C-SIM", "farmer_id": "TA-F011", "call_type": "Observation call",
                        "call_date": "2026-12-17", "summary": "ok"}])
    weather = sc(call(f, "list_calls", call_type="weather"))["calls"]
    assert [c["call_id"] for c in weather] == ["C-REAL"] and "transcript" not in weather[0]
    assert weather[0]["call_type"] == "Weather call"
    assert sc(call(f, "list_calls", date="2026-12-17"))["count"] == 1
    assert sc(call(f, "list_calls", farmer_id="TA-F010", with_transcript=True))["calls"][0]["transcript"]
    one = call(f, "get_call", call_id="C-REAL", in_english=True)
    assert sc(one)["transcript_english"] and "call_packet" not in sc(one) and "9876543210" not in json.dumps(one)
    rec = sc(call(f, "get_recording", call_id="C-REAL"))
    assert rec["available"] and Path(rec["saved_to"]).read_bytes().startswith(b"RIFF")
    assert str(tmp_path) in rec["saved_to"]
    sim = sc(call(f, "get_recording", call_id="C-SIM"))
    assert sim["available"] is False and "Simulated" in sim["reason"]


def test_signs_in_again_when_the_sign_in_ran_out(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    call(f, "list_alerts")
    f.connect_fake.expire_once = True
    assert "isError" not in call(f, "list_messages")
    assert f.connect_fake.logins == 2


def test_escalations_messages_settings_and_status(tmp_path):
    a = app(tmp_path)

    class Mode:
        real = False
        def status(self):
            return {"real": self.real}
        def set(self, real):
            self.real = real
            return {"real": real}
    a.demo_mode = Mode()
    f = wire(a)
    esc = sc(call(f, "list_escalations"))
    assert [e["case_id"] for e in esc["escalations"]] == ["ESC-1"]                # only the ones waiting for a person
    assert sc(call(f, "list_messages", farmer_id="TA-F010"))["count"] == 1
    assert sc(call(f, "get_settings"))["values"]["call_mode"] == "immediate"
    assert sc(call(f, "get_status"))["mode"] == {"real": False}


def test_settings_change_is_read_back_then_saved(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    q = sc(call(f, "change_settings", changes={"evening": "19:00"}))
    assert q["status"] == "needs_answer" and "evening_call" in q["options"]
    back = sc(call(f, "change_settings", changes={"evening_call": "19:00"}))
    assert back["status"] == "needs_confirmation" and "19:00" in back["ask_the_person"]
    assert f.connect_fake.settings["evening_call"] == ""
    done = sc(call(f, "change_settings", changes={"evening_call": "19:00"}, confirmed=True))
    assert done["saved"] == {"evening_call": "19:00"}


def test_real_calls_only_after_a_clear_yes(tmp_path):
    a = app(tmp_path)

    class Mode:
        real = False
        def status(self):
            return {"real": self.real}
        def set(self, real):
            self.real = real
            return {"real": real}
    a.demo_mode = Mode()
    f = wire(a)
    back = sc(call(f, "set_calls_real", real=True))
    assert back["status"] == "needs_confirmation" and "credits" in back["ask_the_person"] and a.demo_mode.real is False
    sc(call(f, "set_calls_real", real=True, confirmed=True))
    assert a.demo_mode.real is True
    fid = sc(call(f, "list_farmers"))["farmers"][0]["farmer_id"]
    back = sc(call(f, "call_now", farmer=fid, call_type="weather"))
    assert "REAL" in back["ask_the_person"] and not f.connect_fake.posted
    assert sc(call(f, "call_now", farmer=fid, call_type="visit"))["not_placed"] == "No field visit recorded yet"
    sc(call(f, "call_now", farmer=fid, call_type="advisory", confirmed=True))
    assert f.connect_fake.posted[-1] == (f"/api/farmers/{fid}/trust-ai-call", {"call_type": "prescription"})
    sc(call(f, "call_now", farmer=fid, call_type="weather", test=True, confirmed=True))
    assert f.connect_fake.posted[-1] == (f"/api/farmers/{fid}/call", {"mode": "test"})


def test_cancel_stop_and_escalation_actions(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    assert sc(call(f, "cancel_calls"))["status"] == "needs_answer"
    sc(call(f, "cancel_calls", all_waiting=True, reason="rain", confirmed=True))
    assert f.connect_fake.posted[-1][0] == "/api/queue/cancel-all"
    sc(call(f, "cancel_calls", call_id="EV-1", confirmed=True))
    assert f.connect_fake.posted[-1][0] == "/api/calls/EV-1/cancel"
    fid = sc(call(f, "list_farmers"))["farmers"][0]["farmer_id"]
    assert "Why" in sc(call(f, "stop_calls", farmer=fid))["ask_the_person"]
    sc(call(f, "stop_calls", farmer=fid, reason="farmer asked", confirmed=True))
    assert a._record(fid)["active"] is False
    sc(call(f, "stop_calls", farmer=fid, resume=True, confirmed=True))
    assert a._record(fid)["active"] is True and f.connect_fake.posted[-1][0] == f"/api/farmers/{fid}/resume"
    q = sc(call(f, "update_escalation", case_id="ESC-1", action="assign"))
    assert q["status"] == "needs_answer" and "Chetan Dabke" in q["options"]
    assert "What was done" in sc(call(f, "update_escalation", case_id="ESC-1", action="resolve"))["ask_the_person"]
    sc(call(f, "update_escalation", case_id="ESC-1", action="close", note="called him back", confirmed=True))
    assert f.connect_fake.posted[-1] == ("/api/cases/ESC-1/close", {"verified": True, "verification_note": "called him back"})


def test_products_ready_remove_and_import(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    fid = sc(call(f, "add_farmer", name="Ramesh Gowda", village="Hokrana B", language="kn", crop="Watermelon",
                  agronomist="Chetan Dabke", confirmed=True))["added"]
    assert "no FPO order" in sc(call(f, "mark_products_ready", farmer=fid))["not_done"]
    back = sc(call(f, "remove_farmer", farmer=fid))
    assert back["status"] == "needs_confirmation" and a._record(fid)
    sc(call(f, "remove_farmer", farmer=fid, confirmed=True))
    assert a._record(fid) is None
    q = sc(call(f, "import_farmers", file_path=str(tmp_path / "missing.xlsx"), agronomist="Chetan Dabke"))
    assert q["status"] == "needs_answer" and "No Excel workbook" in q["ask_the_person"]


def test_products_ready_after_the_advisory_is_approved(tmp_path):
    a = app(tmp_path)
    f = wire(a)
    fid = sc(call(f, "add_farmer", name="Ramesh Gowda", village="Hokrana B", language="kn", crop="Watermelon",
                  agronomist="Chetan Dabke", fpo_operator="Basavaraj K", confirmed=True))["added"]
    call(f, "save_advisory", farmer=fid, kind="product", steps=[{"product": "Neem oil", "dose": "3 ml per litre"}],
         confirmed=True)
    call(f, "approve_advisory", farmer=fid, confirmed=True)
    assert sc(call(f, "mark_products_ready", farmer=fid))["status"] == "needs_answer"          # the bill amount
    q = sc(call(f, "mark_products_ready", farmer=fid, bill_amount="1250"))
    assert "pick" in q["ask_the_person"]
    back = sc(call(f, "mark_products_ready", farmer=fid, bill_amount="1250", fulfilment="pickup"))
    assert back["status"] == "needs_confirmation" and "Rs 1250" in back["ask_the_person"]
    assert "isError" not in call(f, "mark_products_ready", farmer=fid, bill_amount="1250", fulfilment="pickup",
                                 confirmed=True)
    order = next(o for o in sc(call(f, "list_fpo_orders"))["orders"] if o["farmer_id"] == fid)
    assert "1250" in json.dumps(order)


def test_import_shows_the_plots_then_imports_after_the_yes(tmp_path):
    from test_sheet_import import workbook
    a = app(tmp_path)
    f = wire(a)
    book = tmp_path / "Watermelon.xlsx"
    book.write_bytes(workbook())
    before = sc(call(f, "list_farmers"))["count"]
    back = call(f, "import_farmers", file_path=str(book), agronomist="Chetan Dabke")
    assert sc(back)["status"] == "needs_confirmation" and sc(back)["plots"]
    assert sc(call(f, "list_farmers"))["count"] == before
    done = sc(call(f, "import_farmers", file_path=str(book), agronomist="Chetan Dabke", confirmed=True))
    assert done["added"] >= 1 and sc(call(f, "list_farmers"))["count"] == before + done["added"]


def test_visit_and_observation_both_find_the_observation_calls(tmp_path):
    f = wire(app(tmp_path), calls=[{"call_id": "A", "farmer_id": "F", "call_type": "Observation + Advisory call"},
                                   {"call_id": "B", "farmer_id": "F", "call_type": "Advisory call"}])
    for said in ("visit", "observation", "Visit acknowledgement"):
        assert [c["call_id"] for c in sc(call(f, "list_calls", call_type=said))["calls"]] == ["A"]
