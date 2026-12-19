"""Adding, deleting and changing agronomists (user, 19 Dec 2026). Made-up names only."""
import sys
from pathlib import Path

import pytest

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T), str(HERE_T.parent)]
from server import route_get, route_post  # noqa: E402
from test_mock_trust_ai import app  # noqa: E402

ADMIN = {"X-Mock-Role": "admin"}


def names(a):
    return a.role_options()["agronomists"]


def test_add_an_agronomist_who_has_no_farmer_yet(tmp_path):
    a = app(tmp_path)
    code, out = route_post(a, "/api/agronomists", {"name": "  Asha   Rao "}, "", ADMIN)
    assert code == 201 and out["added"] == "Asha Rao" and "Asha Rao" in names(a)
    assert {"name": "Asha Rao", "farmers": 0} in route_get(a, "/api/agronomists")[1]["agronomists"]
    for bad in ("asha rao", "", "Asha 98765", "x" * 61):                    # already there, empty, digits, too long
        assert route_post(a, "/api/agronomists", {"name": bad}, "", ADMIN)[0] == 400
    a.close()


def test_delete_needs_somebody_for_their_farmers(tmp_path):
    a = app(tmp_path)
    a.add_agronomist("Asha Rao")
    theirs = [f["farmer_id"] for f in a.summaries() if f["agronomist"] == "Vikram Kulkarni"]
    assert len(theirs) == 2
    for to in ("", "Nobody Known", "Vikram Kulkarni"):
        code, out = route_post(a, "/api/agronomists/delete", {"name": "Vikram Kulkarni", "move_to": to}, "", ADMIN)
        assert code == 400 and "looks after 2 farmers" in out["error"]
    code, out = route_post(a, "/api/agronomists/delete", {"name": "Vikram Kulkarni", "move_to": "asha rao"}, "", ADMIN)
    assert code == 200 and out["moved"] == 2 and "Vikram Kulkarni" not in names(a)
    assert {f["agronomist"] for f in a.summaries() if f["farmer_id"] in theirs} == {"Asha Rao"}
    assert route_post(a, "/api/agronomists/delete", {"name": "Vikram Kulkarni"}, "", ADMIN)[0] == 404
    a.close()


def test_one_without_farmers_is_deleted_at_once_and_stays_away_after_a_restart(tmp_path):
    a = app(tmp_path)
    a.add_agronomist("Asha Rao")
    assert route_post(a, "/api/agronomists/delete", {"name": "Asha Rao"}, "", ADMIN)[1]["moved"] == 0
    a.add_agronomist("Ravi Patil")
    a.close()
    b = app(tmp_path)
    assert "Asha Rao" not in names(b) and "Ravi Patil" in names(b)
    b.close()


def test_several_farmers_change_agronomist_at_once(tmp_path):
    a = app(tmp_path)
    a.add_agronomist("Asha Rao")
    ids = [f["farmer_id"] for f in a.summaries()]
    code, out = route_post(a, "/api/farmers/reassign", {"farmer_ids": [*ids, "TA-F999"], "agronomist": "Asha Rao"}, "", ADMIN)
    assert code == 200 and out["count"] == len(ids) and {f["agronomist"] for f in a.summaries()} == {"Asha Rao"}
    assert "Kavya Hegde" in names(a)                                        # her last farmer moved: still on the list
    assert route_post(a, "/api/farmers/reassign", {"farmer_ids": ids, "agronomist": "Nobody"}, "", ADMIN)[0] == 400
    assert route_post(a, "/api/farmers/reassign", {"farmer_ids": [], "agronomist": "Asha Rao"}, "", ADMIN)[0] == 400
    a.close()


@pytest.mark.parametrize("role", ["agronomist", "fpo"])
def test_only_the_admin_may(tmp_path, role):
    a = app(tmp_path)
    h = {"X-Mock-Role": role, "X-Mock-Actor": "Kavya Hegde"}
    for path, body in (("/api/agronomists", {"name": "Asha Rao"}), ("/api/agronomists/delete", {"name": "Kavya Hegde"}),
                       ("/api/farmers/reassign", {"farmer_ids": ["TA-F001"], "agronomist": "Kavya Hegde"})):
        assert route_post(a, path, body, "", h)[0] == 403
    a.close()


def test_a_farmer_added_by_hand_gets_the_agronomist_chosen_never_a_made_up_one(tmp_path):
    a = app(tmp_path)
    a.add_agronomist("Asha Rao")
    for given, want in (("Asha Rao", "Asha Rao"), ("", "")):
        fid = route_post(a, "/api/farmers", {"name": "Bala", "village": "Hokrana B", "agronomist": given}, "", ADMIN)[1]["farmer_id"]
        assert a._record(fid)["team"]["agronomist"] == want
    a.close()
