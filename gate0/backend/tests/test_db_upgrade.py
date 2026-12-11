"""The live database is older than the code: the first start after a deploy must upgrade it, keep every row, and be safe to
repeat. CI runs the whole suite a second time on a real Postgres (GATE0_TEST_DATABASE_URL), the live kind of database:
on 11 Dec 2026 that run found two things SQLite never showed, each of which would have stopped the live server."""
from weathercall import db
from weathercall.adapters.dialers import MockDialler
from weathercall.service import DashboardService
from weathercall.visits import _SCHEMA, VisitCalls

# the tables as they stood in production on 11 Dec 2026, before the upgrade
OLD = """
CREATE TABLE visit_calls(event_id TEXT PRIMARY KEY, received_at TEXT, event_type TEXT, farmer_id TEXT, cycle_id TEXT,
  visit_id TEXT, agronomist TEXT, farmer_name TEXT, status TEXT, outcome TEXT, acknowledged TEXT, farmer_issue TEXT,
  callback_time TEXT, summary TEXT, next_action TEXT, call_id TEXT, duration_s INT, transcript TEXT, note TEXT,
  written_back TEXT, updated_at TEXT);
CREATE TABLE day_results(farmer_id TEXT, call_date TEXT, result TEXT, attempts INT, skip_reason TEXT,
  PRIMARY KEY(farmer_id, call_date));
CREATE TABLE dash_results(farmer_id TEXT, call_date TEXT, status TEXT, note TEXT, weather TEXT, attempt_id TEXT, mode TEXT,
  language TEXT, duration_s INT, call_summary TEXT, callback_time TEXT, understood_weather TEXT, stop_calls_requested TEXT,
  transcript TEXT, updated_at TEXT, PRIMARY KEY(farmer_id, call_date));
"""


def test_an_older_database_is_upgraded_on_start_and_keeps_its_rows(tmp_path):
    path = str(tmp_path / "old.db")
    conn = db.connect(path)
    conn.executescript(OLD)
    conn.execute("INSERT INTO dash_results(farmer_id, call_date, status, understood_weather) VALUES('F1','2026-12-01','answered','yes')")
    conn.execute("INSERT INTO visit_calls(event_id, farmer_id, status) VALUES('EV-OLD','F1','completed')")
    conn.commit()
    for _ in range(2):                                       # a second start changes nothing
        service = DashboardService(path, dialler=MockDialler(), env={"GATE0_WEATHER": "mock"})
        VisitCalls(service)
        assert {"understood", "spray", "packet", "source", "call_state"} <= db.table_columns(service.db, "visit_calls")
        assert service.db.execute("SELECT outcome FROM dash_results").fetchall() == [("Completed",)]
        assert service.db.execute("SELECT COUNT(*) FROM visit_calls").fetchone()[0] == 1
        assert service.db.execute("SELECT COUNT(*) FROM visit_retries").fetchone()[0] == 0


def test_a_semicolon_in_a_schema_comment_is_never_run_as_sql():
    import re
    assert any(";" in c for c in re.findall(r"--[^\n]*", _SCHEMA))        # it does happen, so it must be handled
    ran = []
    fake = db.PgConnection.__new__(db.PgConnection)
    fake.url, fake.schema, fake._run = "x", "comment_test", lambda sql, params=None: ran.append(sql)
    fake.executescript(_SCHEMA)
    for stmt in (s.strip() for s in ran[0].split(";")):
        assert stmt.startswith(("CREATE TABLE", "ALTER TABLE")), stmt[:60]
