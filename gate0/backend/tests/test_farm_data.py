"""ACK-104: Agrythm Connect's own farmer data model (farmers, farms with GPS, crop cycles, inputs, visits, advisories).

All data here is made up. Runs on SQLite, and on Postgres too when GATE0_TEST_DATABASE_URL is set.
"""
import json

import pytest

from weathercall import db
from weathercall.adapters import farm_data as fd

TABLES = ("farmers", "farms", "crop_cycles", "crop_inputs", "visits", "advisories")


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    fd.ensure_schema(c)
    return c


def add_farmer(conn, farmer_id, **over):
    row = {"farmer_id": farmer_id, "name": "Demo Farmer", "phone": "9000000001", "language": "kn", "consent": 1,
           "active": 1, "is_demo": 0, "village": "Halbarga", "district": "Bidar", "state": "Karnataka"}
    row.update(over)
    fd.upsert(conn, "farmers", row)


def test_every_table_is_created_with_its_documented_columns(conn):
    for table in TABLES:
        assert db.table_columns(conn, table) == set(fd.COLUMNS[table]), table


def test_schema_can_be_applied_twice(conn):
    fd.ensure_schema(conn)                      # the API runs it on every start
    assert db.table_columns(conn, "farmers")


def test_every_column_is_described_in_the_doc():
    doc = fd.DOC_PATH.read_text(encoding="utf-8")
    for table, cols in fd.COLUMNS.items():
        assert f"`{table}`" in doc, table
        for col in cols:
            assert f"`{col}`" in doc, f"{table}.{col} missing from {fd.DOC_PATH.name}"


def test_a_farmer_with_farm_crop_visit_and_advisory_round_trips(conn):
    add_farmer(conn, "F1")
    fd.upsert(conn, "farms", {"farm_id": "P1", "farmer_id": "F1", "area_acres": 2.5, "lat": 18.0412, "lon": 77.2063})
    fd.upsert(conn, "crop_cycles", {"cycle_id": "C1", "farm_id": "P1", "farmer_id": "F1", "crop": "Ginger", "status": "active"})
    fd.upsert(conn, "visits", {"visit_id": "V1", "farmer_id": "F1", "cycle_id": "C1", "visited_by": "Agronomist",
                               "status": "done", "observation": "Leaf spots near the drain"})
    items = [{"product": "Demo product", "dose": "2 g per litre", "method": "Spray", "timing": "Morning"}]
    fd.upsert(conn, "advisories", {"advisory_id": "A1", "farmer_id": "F1", "cycle_id": "C1", "visit_id": "V1",
                                   "items": json.dumps(items), "status": "approved", "version": 1})
    farm = conn.execute("SELECT lat, lon FROM farms WHERE farm_id=?", ("P1",)).fetchone()
    assert (round(farm[0], 4), round(farm[1], 4)) == (18.0412, 77.2063)
    rx = conn.execute("SELECT items, status FROM advisories WHERE advisory_id=?", ("A1",)).fetchone()
    assert json.loads(rx[0]) == items and rx[1] == "approved"


def test_upsert_updates_the_same_row(conn):
    add_farmer(conn, "F1", village="Old")
    add_farmer(conn, "F1", village="New")
    rows = conn.execute("SELECT village FROM farmers WHERE farmer_id=?", ("F1",)).fetchall()
    assert [r[0] for r in rows] == ["New"]


def test_upsert_rejects_an_unknown_column(conn):
    with pytest.raises(ValueError):
        fd.upsert(conn, "farmers", {"farmer_id": "F1", "nickname": "x"})
    with pytest.raises(ValueError):
        fd.upsert(conn, "not_a_table", {"x": 1})


def test_crop_inputs_get_their_own_id(conn):
    fd.upsert(conn, "crop_inputs", {"cycle_id": "C1", "kind": "basal", "product": "DAP", "quantity": 50, "unit": "kg/acre"})
    fd.upsert(conn, "crop_inputs", {"cycle_id": "C1", "kind": "spray", "product": "Demo fungicide"})
    ids = [r[0] for r in conn.execute("SELECT input_id FROM crop_inputs ORDER BY input_id")]
    assert len(ids) == 2 and ids[0] != ids[1]


def test_demo_farmers_are_never_in_a_real_calling_run(conn):
    add_farmer(conn, "REAL", is_demo=0)
    add_farmer(conn, "DEMO", is_demo=1)
    assert fd.callable_farmer_ids(conn) == ["REAL"]                     # the default is a real run
    assert fd.callable_farmer_ids(conn, include_demo=True) == ["DEMO", "REAL"]


def test_a_new_farmer_is_demo_unless_marked_real(conn):
    fd.upsert(conn, "farmers", {"farmer_id": "F9", "name": "Demo", "phone": "9000000009", "consent": 1, "active": 1})
    assert fd.callable_farmer_ids(conn) == []                           # safe default: is_demo starts at 1


def test_only_consented_active_farmers_with_a_phone_are_callable(conn):
    add_farmer(conn, "OK")
    add_farmer(conn, "NOCONSENT", consent=0)
    add_farmer(conn, "INACTIVE", active=0)
    add_farmer(conn, "NOPHONE", phone="")
    assert fd.callable_farmer_ids(conn) == ["OK"]


def test_phone_numbers_never_appear_in_a_table_summary(conn):
    add_farmer(conn, "F1", phone="9123456789")
    text = fd.summary(conn)
    assert "9123456789" not in text and "farmers: 1" in text
