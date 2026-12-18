"""The field notes MCP server: JSON-RPC over stdio, tools over the demo's HTTP API, phones masked."""
import io
import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_mock_trust_ai import app  # noqa: E402
import mcp_server as M  # noqa: E402
from server import route_get, route_post  # noqa: E402


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def wire(a, calls=None):
    """An opener that answers the MCP server's HTTP with the real Mock Trust AI routes, in process."""
    def opener(req, timeout=None):
        u = urllib.parse.urlsplit(req.full_url)
        if u.port == 8000:
            return Resp(json.dumps(calls or []).encode())
        hdrs = {k: v for k, v in req.header_items()}
        if req.get_method() == "GET":
            code, body = route_get(a, u.path, "", hdrs, {})
        else:
            code, body = route_post(a, u.path, json.loads(req.data or b"{}"), "", hdrs)
        if code >= 400:
            raise M.ApiError(f"{code}: {body}")
        return Resp(json.dumps(body, default=str).encode())
    return M.Field(opener=opener)


def call(field, tool, **args):
    out = M.handle(field, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})
    return out["result"]


def test_handshake_and_tool_list():
    f = M.Field(opener=lambda *a, **k: None)
    init = M.handle(f, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["capabilities"] == {"tools": {}}
    assert M.handle(f, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    names = [t["name"] for t in M.handle(f, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]]
    assert names == ["list_farmers", "get_farmer", "list_calls", "record_visit", "save_advisory", "approve_advisory",
                     "add_farmer", "edit_farmer"]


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
