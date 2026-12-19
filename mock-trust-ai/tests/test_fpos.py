"""Adding, deleting and changing FPOs (user, 19 Dec 2026). Made-up names only."""
import sys
from pathlib import Path

import pytest

HERE_T = Path(__file__).resolve()
BACKEND_T = HERE_T.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(BACKEND_T / "trust_ai_demo"), str(BACKEND_T), str(HERE_T.parent)]
from server import route_get, route_post  # noqa: E402
from test_mock_trust_ai import app  # noqa: E402

ADMIN = {"X-Mock-Role": "admin"}


def post(a, path, **body):
    return route_post(a, path, body, "", ADMIN)


def fpo_of(a):
    return {f["farmer_id"]: f["fpo_operator"] for f in a.summaries()}


def test_add_an_fpo_with_the_email_for_its_bills(tmp_path):
    a = app(tmp_path)
    assert post(a, "/api/fpos", name=" Bidar  FPO ", email="bills@example.com")[0] == 201
    assert {"name": "Bidar FPO", "farmers": 0, "email": "bills@example.com"} in route_get(a, "/api/fpos", "", ADMIN)[1]["fpos"]
    assert "Bidar FPO" in a.role_options()["fpo_operators"]
    for body in ({"name": "bidar fpo"}, {"name": ""}, {"name": "x" * 61}, {"name": "Call 9876500001"}, {"name": "New FPO", "email": "not an email"}):
        assert post(a, "/api/fpos", **body)[0] == 400
    assert "New FPO" not in a.role_options()["fpo_operators"]
    a.close()


def test_the_first_fpo_can_be_deleted_and_stays_away(tmp_path):
    a = app(tmp_path)
    had = [fid for fid, f in fpo_of(a).items() if f == "Basavaraj K"]
    code, out = post(a, "/api/fpos/delete", name="Basavaraj K")
    assert code == 400 and f"serves {len(had)} farmers" in out["error"]
    code, out = post(a, "/api/fpos/delete", name="Basavaraj K", no_fpo=True)
    assert code == 200 and out["moved"] == len(had) and all(fpo_of(a)[f] == "" for f in had)
    a.close()
    b = app(tmp_path)
    assert "Basavaraj K" not in b.role_options()["fpo_operators"]
    with pytest.raises(ValueError, match="add an FPO first"):
        b.set_farmer_fpo(had[0], fpo_available=True)                       # never a made-up one
    b.close()


def test_the_farmers_and_their_open_work_go_to_another_fpo(tmp_path):
    a = app(tmp_path)
    post(a, "/api/fpos", name="Bidar FPO")
    had = [fid for fid, f in fpo_of(a).items() if f == "Basavaraj K"]
    a.save_advisory(had[0], [{"product": "Neem oil", "dose": "3 ml per litre"}])
    a.approve_advisory(had[0], approved_by="Kavya Hegde")
    assert a.notifications(role="fpo", actor="Basavaraj K")["unread_count"] == 1
    assert post(a, "/api/fpos/delete", name="Basavaraj K", move_to="bidar fpo")[1]["moved"] == len(had)
    assert {fpo_of(a)[f] for f in had} == {"Bidar FPO"}
    told = {n["farmer_id"] for n in a.notifications(role="fpo", actor="Bidar FPO")["items"]}
    assert had[0] in told and told <= set(had)                             # also one whose advisory was approved before
    assert a.notifications(role="fpo", actor="Basavaraj K")["unread_count"] == 0
    a.close()


def test_chosen_farmers_get_another_fpo_or_none(tmp_path):
    a = app(tmp_path)
    post(a, "/api/fpos", name="Bidar FPO")
    ids = list(fpo_of(a))
    assert post(a, "/api/farmers/set-fpo", farmer_ids=[*ids, "TA-F999"], fpo="Bidar FPO")[1]["count"] == len(ids)
    assert set(fpo_of(a).values()) == {"Bidar FPO"} and "Basavaraj K" in a.role_options()["fpo_operators"]
    assert post(a, "/api/farmers/set-fpo", farmer_ids=ids[:1], fpo="")[1]["fpo"] == "" and fpo_of(a)[ids[0]] == ""
    for body in ({"farmer_ids": ids, "fpo": "Nobody"}, {"farmer_ids": [], "fpo": ""}, {"farmer_ids": ids}):
        assert post(a, "/api/farmers/set-fpo", **body)[0] == 400
    a.close()


@pytest.mark.parametrize("role", ["agronomist", "fpo"])
def test_only_the_admin_may(tmp_path, role):
    a = app(tmp_path)
    h = {"X-Mock-Role": role, "X-Mock-Actor": "Basavaraj K"}
    for path, body in (("/api/fpos", {"name": "X Y"}), ("/api/fpos/delete", {"name": "Basavaraj K"}),
                       ("/api/farmers/set-fpo", {"farmer_ids": ["TA-F001"], "fpo": ""})):
        assert route_post(a, path, body, "", h)[0] == 403
    a.close()


def test_importing_again_keeps_who_was_chosen_here(tmp_path):
    from test_sheet_import import BEFORE, read_workbook, season
    a = app(tmp_path)
    ids = a.import_plots(read_workbook(season(BEFORE)), "Chetan Dabke", "Basavaraj K")["farmer_ids"]
    a.add_agronomist("Asha Rao")
    a.reassign_farmers(ids[:1], "Asha Rao")
    a.set_fpo_for(ids[1:2], "")
    a.import_plots(read_workbook(season(BEFORE)), "Chetan Dabke", "Basavaraj K")
    team = lambda i: (a._record(ids[i])["team"]["agronomist"], a._record(ids[i])["team"]["fpo_operator"])        # noqa: E731
    assert team(0) == ("Asha Rao", "Basavaraj K") and team(1) == ("Chetan Dabke", "") and team(2) == ("Chetan Dabke", "Basavaraj K")
    a.close()
