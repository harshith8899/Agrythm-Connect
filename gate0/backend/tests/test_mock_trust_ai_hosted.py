"""The live Mock Trust AI (MOCK_TRUST_AI=on): inside the Agrythm Connect server, only for someone signed in, because its
buttons can ring real phones. (All data made up.)"""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from weathercall.adapters.dialers import MockDialler
from weathercall.server import MOCK_PREFIX, create_session_token, make_handler, mock_settings, start_mock
from weathercall.service import DashboardService
from weathercall.visits import VisitCalls


def test_it_is_off_unless_switched_on_and_never_beside_a_real_trust_ai():
    assert not mock_settings({}, 8000) and not mock_settings({"MOCK_TRUST_AI": "off"}, 8000)
    assert not mock_settings({"MOCK_TRUST_AI": "on", "TRUST_AI_BASE_URL": "https://trust-ai.example"}, 8000)
    env = {"MOCK_TRUST_AI": "on"}
    assert mock_settings(env, 8000) and env["TRUST_AI_BASE_URL"] == f"http://127.0.0.1:8000{MOCK_PREFIX}"
    assert len(env["TRUST_AI_TOKEN"]) > 20 and env["TRUST_AI_TOKEN"] != env["TRUST_AI_WEBHOOK_SECRET"]
    kept = {"MOCK_TRUST_AI": "on", "TRUST_AI_TOKEN": "mine", "TRUST_AI_WEBHOOK_SECRET": "s"}
    assert mock_settings(kept, 1) and kept["TRUST_AI_TOKEN"] == "mine"       # what the team set is kept


def test_it_never_stops_the_server_from_starting():
    assert start_mock("/no/such/folder/x.db", {}, 1, None) is None


@pytest.fixture(params=[True, False], ids=["on", "off"])
def api(tmp_path, monkeypatch, request):
    monkeypatch.setenv("GATE0_API_TOKEN", "worker-token")
    db = str(tmp_path / "t.db")
    env = {"GATE0_WEATHER": "mock", "TRUST_AI_BASE_URL": "http://127.0.0.1:9/x", "TRUST_AI_TOKEN": "tai", "TRUST_AI_WEBHOOK_SECRET": "sec"}
    service = DashboardService(db, dialler=MockDialler(), env=env)
    visits = VisitCalls(service)
    mock = start_mock(db, env, 9, visits.dialler) if request.param else None
    assert bool(mock) == request.param
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service, {"*"}, token="worker-token", require_auth=True,
                                                             visits=visits, mock=mock))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, bearer=None, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{MOCK_PREFIX}{path}",
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"X-API-Token": "worker-token"})       # as the Cloudflare Worker sends it
        if bearer:
            req.add_header("Authorization", "Bearer " + bearer)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    call.on = request.param
    yield call
    srv.shutdown()
    srv.server_close()


def test_only_someone_signed_in_gets_in(api):
    """The Worker adds the API token to every request, a stranger's too, so that token alone must not open this."""
    for bearer in (None, "worker-token", "forged.token", "tai"):
        assert api("/api/farmers", bearer)[0] == 401
        assert api("/api/farmers", bearer, {"name": "X", "village": "Y"})[0] == 401
        assert api("/api/farmers/TA-F001/visits", bearer, {})[0] == 401


def test_signed_in_the_page_works(api):
    me = create_session_token("admin")
    if not api.on:
        assert api("/api/farmers", me)[0] == 404
        return
    code, farmers = api("/api/farmers", me)
    assert code == 200 and len(farmers) == 3
    assert api("/api/farmers/TA-F001", me)[0] == 200 and api("/api/fpo/orders", me) == (200, [])
    assert api("/api/farmers/NOPE", me)[0] == 404
    assert api("/api/farmers/TA-F001/advisory/save", me, {"items": []})[0] == 400


def test_phone_numbers_are_read_only_with_the_trust_ai_token(api):
    me = create_session_token("admin")
    assert api("/api/v1/context/TA-F001", me)[0] == 401      # not even for someone signed in
    assert api("/api/v1/outcomes", me, {"farmer_id": "TA-F001", "event_id": "E"})[0] == 401
    assert api("/api/v1/context/TA-F001", "tai")[0] == (200 if api.on else 401)
