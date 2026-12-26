"""The INDEX sheet as it is since 26 Dec 2026: 'Farmer / Plot', the plot written behind the name, no links on the names, other row
numbers. Made-up farmers."""
import io
import sys
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_sheet_advisories import ready  # noqa: E402
from sheet_import import read_workbook  # noqa: E402

TABS = ["Meena Desai Zhd", "Kiran Patil Plot 1 Zaheerabad", "Kiran Patil Zahirabad 2nd Plot", "Mohana Desai Hokrana"]


def index(new: bool, rows, tabs=TABS):
    wb = openpyxl.Workbook()
    ix = wb.active
    ix.title = "INDEX"
    ix.append(["Sl No.", "Farmer / Plot" if new else "Farmer Name", "Survey No.", "Hissa No.", "Village", "Acres", "Phone No.", "Language"])
    for n, (name, village) in enumerate(rows, 1):
        ix.append([n, name, None, None, village, 1, None, "Telugu"])
    for n, t in enumerate([*tabs, "Harvest Plan"]):
        ws = wb.create_sheet(t)
        ws.append(["Watermelon"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


NEW = [("Kiran Patil \u2014 Plot 2", "Zaheerabad"), ("Meenaa Desai", "Zaheerabad"), ("Kiran Patil \u2014 Plot 1", "Zaheerabad"), ("Mohana Desai", "Hokrana"),
       ("Ravinder Desai", "Zaheerabad")]


def test_the_plot_is_taken_from_the_name_and_finds_its_own_sheet():
    got = [(p["name"], p["sheet"]) for p in read_workbook(index(True, NEW))]
    assert got == [("Kiran Patil", TABS[2]), ("Meenaa Desai", TABS[0]), ("Kiran Patil", TABS[1]), ("Mohana Desai", TABS[3]),
                   ("Ravinder Desai", "")]                                   # a shared surname is not enough


def test_two_sheets_that_fit_alike_are_left_for_a_person():
    got = read_workbook(index(True, [("Kiran Patil", "Zaheerabad")]))
    assert got[0]["sheet"] == "" and "no plot sheet found" in got[0]["problems"]
    assert read_workbook(index(True, [("Kiran Patil \u2014 Plot 3", "Zaheerabad")]))[0]["sheet"] == ""


def test_farmers_imported_from_the_old_index_are_found_again(tmp_path):
    a = ready(tmp_path)
    old = [("Meena Desai", "Zaheerabad"), ("Kiran Patil Plot 1", "Zaheerabad"), ("Kiran Patil Plot 2", "Zaheerabad"), ("Mohana Desai", "Hokrana")]
    ids = a.import_plots(read_workbook(index(False, old)))["farmer_ids"]
    a._exec("UPDATE farmers SET phone='9000000000' WHERE farmer_id LIKE 'TA-F%'")          # one test number on every farmer
    found = [p["known_id"] for p in a.find_imported(read_workbook(index(True, NEW)), guess=False)]
    assert found == [ids[2], ids[0], ids[1], ids[3], ""]
    again = a.import_plots(read_workbook(index(True, NEW[:4])))
    assert again["added"] == 0 and again["updated"] == 4
    a.close()
