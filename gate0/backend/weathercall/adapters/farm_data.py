"""Agrythm Connect's own farmer data (ACK-104): farmers, farms with GPS, crop cycles, crop inputs, visits and advisories.

The Trust AI API is not available yet, so Connect keeps this data itself and can run now. When Trust AI connects, a
migration script maps Trust AI's tables onto these. Every table and column is described in docs/FARMER_DATA_MODEL.md
(a test checks the two agree).

The same tables live in SQLite (local work, tests) and in the Agrythm Connect Supabase (schema `agrythm`, row level
security on, like every other table). Only the farmer data reader (ACK-106) should read them; nothing else in Connect.

Safety: a farmer is a demo farmer unless marked real (is_demo starts at 1). A real calling run never includes demo
farmers. Phone numbers are stored because a call needs them, but never printed, logged or summarised.

Create the tables in a local file and print what is there (no farmer data is shown):
    python -m weathercall.adapters.farm_data                       (local file farm-data-local.db)
    python -m weathercall.adapters.farm_data --supabase            (GATE0_DATABASE_URL, only when the team says so)
"""
from __future__ import annotations

import argparse
import os
import pathlib
from datetime import datetime, timedelta, timezone

from .. import db

IST = timezone(timedelta(hours=5, minutes=30))
DOC_PATH = pathlib.Path(__file__).resolve().parents[3] / "docs" / "FARMER_DATA_MODEL.md"

_STAMPS = {"created_at": "TEXT", "updated_at": "TEXT"}

# table -> {column: SQLite type}. The first column is the primary key. Times are India time as text, like other tables.
COLUMNS: dict[str, dict[str, str]] = {
    "farmers": {
        "farmer_id": "TEXT PRIMARY KEY", "name": "TEXT", "phone": "TEXT", "language": "TEXT DEFAULT 'en'",
        "consent": "INT DEFAULT 0", "consent_on": "TEXT", "active": "INT DEFAULT 1", "is_demo": "INT NOT NULL DEFAULT 1",
        "state": "TEXT", "district": "TEXT", "taluk": "TEXT", "village": "TEXT",
        "agronomist": "TEXT", "fpo_operator": "TEXT", "source": "TEXT DEFAULT 'connect'", "source_id": "TEXT", **_STAMPS},
    "farms": {
        "farm_id": "TEXT PRIMARY KEY", "farmer_id": "TEXT", "survey_no": "TEXT", "hissa_no": "TEXT",
        "recorded_area_acres": "REAL", "area_acres": "REAL", "cultivated_acres": "REAL", "land_type": "TEXT",
        "soil_type": "TEXT", "irrigation_source": "TEXT", "irrigation_method": "TEXT", "lat": "REAL", "lon": "REAL",
        "weather_station_id": "TEXT", "source": "TEXT DEFAULT 'connect'", "source_id": "TEXT", **_STAMPS},
    "crop_cycles": {
        "cycle_id": "TEXT PRIMARY KEY", "farm_id": "TEXT", "farmer_id": "TEXT", "season": "TEXT", "crop": "TEXT",
        "variety": "TEXT", "establishment_method": "TEXT", "planned_planting_date": "TEXT",
        "actual_planting_date": "TEXT", "stage": "TEXT", "seed_treatment": "TEXT", "status": "TEXT DEFAULT 'active'",
        "source": "TEXT DEFAULT 'connect'", "source_id": "TEXT", **_STAMPS},
    "crop_inputs": {
        "input_id": "INTEGER PRIMARY KEY AUTOINCREMENT", "cycle_id": "TEXT", "kind": "TEXT", "product": "TEXT",
        "quantity": "REAL", "unit": "TEXT", "target": "TEXT", "applied_on": "TEXT", "note": "TEXT", **_STAMPS},
    "visits": {
        "visit_id": "TEXT PRIMARY KEY", "farmer_id": "TEXT", "farm_id": "TEXT", "cycle_id": "TEXT",
        "visited_by": "TEXT", "visited_on": "TEXT", "observation": "TEXT", "status": "TEXT DEFAULT 'planned'",
        "done_at": "TEXT", "source": "TEXT DEFAULT 'connect'", "source_id": "TEXT", **_STAMPS},
    "advisories": {
        "advisory_id": "TEXT PRIMARY KEY", "farmer_id": "TEXT", "cycle_id": "TEXT", "visit_id": "TEXT",
        "items": "TEXT", "notes": "TEXT", "status": "TEXT DEFAULT 'draft'", "version": "INT DEFAULT 1",
        # product: products and doses, bought at the FPO; custom: advice in plain words, no products (MoM 13 Dec 2026)
        "kind": "TEXT DEFAULT 'product'",
        # custom only: the approved translation when the farmer speaks another language than the advice was typed in, and
        # whether it is played one-way: the text is the whole call and nothing is asked (20 Dec 2026)
        "spoken": "TEXT", "one_way": "INT DEFAULT 0",
        "follow_up": "INT DEFAULT 0",       # custom only: call the farmer again to ask whether it was done (24 Dec 2026)
        "recommendation": "INT DEFAULT 0",  # product only: told as a recommendation, in a shorter call (user, 23 Dec 2026)
        "approved_by": "TEXT", "approved_on": "TEXT", "source": "TEXT DEFAULT 'connect'", "source_id": "TEXT", **_STAMPS},
}

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS farms_by_farmer ON farms(farmer_id)",
    "CREATE INDEX IF NOT EXISTS cycles_by_farmer ON crop_cycles(farmer_id)",
    "CREATE INDEX IF NOT EXISTS inputs_by_cycle ON crop_inputs(cycle_id)",
    "CREATE INDEX IF NOT EXISTS visits_by_farmer ON visits(farmer_id)",
    "CREATE INDEX IF NOT EXISTS advisories_by_farmer ON advisories(farmer_id)",
)


def _schema() -> str:
    parts = []
    for table, cols in COLUMNS.items():
        body = ", ".join(f"{c} {t}" for c, t in cols.items())
        parts.append(f"CREATE TABLE IF NOT EXISTS {table}({body})")
    return ";\n".join(parts + list(_INDEXES)) + ";"


SCHEMA = _schema()


def ensure_schema(conn) -> None:
    """Creates any missing table. Safe to run on every start."""
    conn.executescript(SCHEMA)
    for table, cols in COLUMNS.items():                  # tables made before a column was added get it now
        have = db.table_columns(conn, table)
        for col, kind in cols.items():
            if have and col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
    conn.commit()


def _key(table: str) -> str:
    return next(iter(COLUMNS[table]))


def _now() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S")


def upsert(conn, table: str, row: dict) -> None:
    """Adds a row, or updates the given columns of the row with the same key. Unknown tables or columns are refused."""
    if table not in COLUMNS:
        raise ValueError(f"unknown table {table!r}")
    unknown = set(row) - set(COLUMNS[table])
    if unknown:
        raise ValueError(f"unknown column(s) for {table}: {', '.join(sorted(unknown))}")
    key = _key(table)
    now = _now()
    data = {**row, "updated_at": now}
    data.setdefault("created_at", now)
    cols = list(data)
    marks = ", ".join("?" for _ in cols)
    sql = f"INSERT INTO {table}({', '.join(cols)}) VALUES ({marks})"
    if key in data:                                   # a crop input without an id is always a new row
        sets = ", ".join(f"{c}=excluded.{c}" for c in cols if c not in (key, "created_at"))
        sql += f" ON CONFLICT ({key}) DO UPDATE SET {sets}"
    conn.execute(sql, tuple(data[c] for c in cols))
    conn.commit()


def callable_farmer_ids(conn, include_demo: bool = False) -> list[str]:
    """Farmers who may be called: consented, active and with a phone. Demo farmers only when include_demo is set,
    which only the demo and test tools do. A real calling run uses the default and can never dial a demo farmer."""
    sql = ("SELECT farmer_id FROM farmers WHERE consent=1 AND active=1 AND phone IS NOT NULL AND phone<>''"
           + ("" if include_demo else " AND is_demo=0") + " ORDER BY farmer_id")
    return [r[0] for r in conn.execute(sql).fetchall()]


def summary(conn) -> str:
    """Row counts per table, plus how many farmers are demo. Never any farmer data."""
    lines = [f"{t}: {conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}" for t in COLUMNS]
    demo = conn.execute("SELECT COUNT(*) FROM farmers WHERE is_demo=1").fetchone()[0]
    return "\n".join(lines + [f"of which demo farmers: {demo}"])


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Create the farmer data tables and show row counts (no farmer data).")
    p.add_argument("--db", default="farm-data-local.db", help="SQLite file (default farm-data-local.db, not in git)")
    p.add_argument("--supabase", action="store_true", help="use GATE0_DATABASE_URL (the Agrythm Connect Supabase)")
    a = p.parse_args(argv)
    if a.supabase:
        url = os.environ.get("GATE0_DATABASE_URL", "").strip()
        if not db.is_postgres(url):
            print("GATE0_DATABASE_URL is not set to a Postgres address; nothing done.")
            return 1
        target, label = url, "Supabase (schema " + (os.environ.get("GATE0_DB_SCHEMA") or db.DEFAULT_SCHEMA) + ")"
    else:
        target, label = a.db, f"local file {a.db}"
    conn = db.connect(target)
    ensure_schema(conn)
    print(f"Farmer data tables ready in {label}:")
    print(summary(conn))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
