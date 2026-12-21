"""Agronomists through the Agrythm Connect server (user, 19 Dec 2026): both dashboards use it, administrators only."""
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "trust_ai_demo"))
from test_visit_calls import Clock, Dial, make as make_visits  # noqa: E402
from mock_trust_ai import MockTrustAI  # noqa: E402
from weathercall.server import create_session_token, make_handler, trust_ai_directory_rows  # noqa: E402


@pytest.fixture
def api(tmp_path):
    v = make_visits(tmp_path, Dial(), now=Clock())
    mock = MockTrustAI(db_target=str(tmp_path / "farm.db"), env={}, state_path=tmp_path / "none.json")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(v._service, {"*"}, token="T", require_auth=True, visits=v, mock=mock))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def call(path, body=None, role="ops_manager"):
        head = {"X-API-Token": "T", "Content-Type": "application/json", "X-Mock-Role": "admin"}
        if role:
            head["Authorization"] = f"Bearer {create_session_token('demo', role=role)}"
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/mock-trust-ai{path}",
                                     data=None if body is None else json.dumps(body).encode(), headers=head)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield call
    srv.shutdown()
    srv.server_close()


def test_an_administrator_adds_changes_and_deletes(api):
    assert api("/api/agronomists", {"name": "Asha Rao"})[0] == 201
    assert api("/api/farmers/reassign", {"farmer_ids": ["TA-F001"], "agronomist": "Asha Rao"})[1]["count"] == 1
    assert {"name": "Asha Rao", "farmers": 1} in api("/api/agronomists")[1]["agronomists"]
    assert api("/api/agronomists/delete", {"name": "Asha Rao"})[0] == 400                    # her farmer needs somebody
    assert api("/api/agronomists/delete", {"name": "Asha Rao", "move_to": "Kavya Hegde"})[1]["moved"] == 1


def test_an_administrator_adds_and_deletes_an_fpo(api):
    assert api("/api/fpos", {"name": "Bidar FPO", "email": ""})[0] == 201
    assert api("/api/farmers/set-fpo", {"farmer_ids": ["TA-F001"], "fpo": "Bidar FPO"})[1]["count"] == 1
    assert any(f["name"] == "Bidar FPO" and f["farmers"] == 1 for f in api("/api/fpos")[1]["fpos"])
    assert api("/api/fpos/delete", {"name": "Bidar FPO", "move_to": "", "no_fpo": True})[1]["moved"] == 1


def test_nobody_else_can_even_when_the_page_says_admin(api):
    for path, body in (("/api/agronomists", {"name": "X Y"}), ("/api/agronomists/delete", {"name": "Kavya Hegde"}),
                       ("/api/farmers/reassign", {"farmer_ids": ["TA-F001"], "agronomist": "Vikram Kulkarni"}),
                       ("/api/farmers/TA-F001/reassign", {"agronomist": "Vikram Kulkarni"}), ("/api/fpos", {"name": "X Y"}),
                       ("/api/fpos/delete", {"name": "Basavaraj K", "no_fpo": True}), ("/api/farmers/set-fpo", {"farmer_ids": ["TA-F001"], "fpo": ""})):
        assert api(path, body, role="agronomist")[0] == 403
        assert api(path, body, role=None)[0] == 401


def test_the_farmer_directory_says_who_looks_after_a_farmer():
    s = {"farmer_id": "TA-F010", "name": "Bala", "phone": "", "language": "Kannada", "village": "V", "district": "D",
         "consent": True, "active": True, "is_demo": False, "agronomist": "Asha Rao", "fpo": "Bidar FPO"}
    row = trust_ai_directory_rows([s], set())[0]
    assert (row["agronomist"], row["fpo"]) == ("Asha Rao", "Bidar FPO")
