"""One way to open the database.

Default: a SQLite file (local work and the test suite). When the target is a postgres:// URL (Supabase), the same SQL
runs on Postgres through PgConnection, which has the small part of the sqlite3 interface this code uses: execute,
executemany, executescript, commit, rollback, close, and cursors with fetchone, fetchall and rowcount.

Postgres notes
- The tables live in their own schema (GATE0_DB_SCHEMA, default "agrythm"), not in "public", because Supabase exposes
  "public" through its REST API. Row level security is also switched on for every table, so the public API keys see nothing.
- Autocommit is on: each statement is its own transaction, so one failed statement cannot poison the shared connection.
- The SQL written for SQLite is translated: ? placeholders, INSERT OR REPLACE and INSERT OR IGNORE, AUTOINCREMENT, REAL.
- GATE0_TEST_DATABASE_URL runs the test suite on Postgres: every SQLite path (or :memory:) is then mapped to its own
  throwaway schema, dropped at the end of the run (see tests/conftest.py).
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import threading
import uuid
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from .contracts import CallOutcome, parse_call_outcome

try:                                    # only needed when a postgres:// URL is used
    import psycopg
except ImportError:                     # pragma: no cover
    psycopg = None

DEFAULT_SCHEMA = "agrythm"

IntegrityError: tuple = (sqlite3.IntegrityError,) + ((psycopg.errors.IntegrityError,) if psycopg else ())
OperationalError: tuple = (sqlite3.OperationalError,) + (
    (psycopg.OperationalError, psycopg.errors.UndefinedTable) if psycopg else ())

_SCHEMA_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ready: set[tuple] = set()              # (url, schema, script hash) already created in this process
test_schemas: list[tuple[str, str]] = []  # (url, schema) created for a test run


def is_postgres(target) -> bool:
    return str(target).startswith(("postgres://", "postgresql://"))


# ---- SQL translation (pure, so it can be tested without a database) --------------------------------------------------
def qmarks(sql: str) -> str:
    """? placeholders become %s (outside quotes) and a literal % is doubled, as the Postgres driver wants."""
    out, quote = [], False
    for ch in sql:
        if ch == "'":
            quote = not quote
        if ch == "%":
            out.append("%%")
        elif ch == "?" and not quote:
            out.append("%s")
        else:
            out.append(ch)
    return "".join(out)


_OR_REPLACE = re.compile(r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\s*(?:\(([^)]*)\))?\s*VALUES\s*(\(.*\))\s*$", re.I | re.S)
_OR_IGNORE = re.compile(r"^(\s*INSERT)\s+OR\s+IGNORE(\s+INTO\s+.*)$", re.I | re.S)


def translate(sql: str, table_info=None) -> str:
    """SQLite SQL -> Postgres SQL. table_info(name) -> (columns, primary key columns), needed for INSERT OR REPLACE."""
    sql = re.sub(r"\browid\b", "ctid", sql)            # only ever a tie-break: the order the rows were written in
    m = _OR_REPLACE.match(sql)
    if m:
        table, cols_txt, values = m.group(1), m.group(2), m.group(3)
        all_cols, pk = table_info(table)
        n = values.count("?")
        cols = [c.strip() for c in cols_txt.split(",")] if cols_txt else all_cols[:n]
        sets = ", ".join(f"{c}=EXCLUDED.{c}" for c in cols if c not in pk)
        action = f"DO UPDATE SET {sets}" if sets else "DO NOTHING"
        return qmarks(f"INSERT INTO {table}({', '.join(cols)}) VALUES {values} ON CONFLICT ({', '.join(pk)}) {action}")
    m = _OR_IGNORE.match(sql)
    if m:
        return qmarks(f"{m.group(1)}{m.group(2)} ON CONFLICT DO NOTHING")
    return qmarks(sql)


def translate_ddl(sql: str) -> str:
    sql = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "BIGSERIAL PRIMARY KEY", sql, flags=re.I)
    sql = re.sub(r"\bBLOB\b", "BYTEA", sql, flags=re.I)
    sql = re.sub(r"\bREAL\b", "DOUBLE PRECISION", sql, flags=re.I)
    # byte order, so ISO timestamps compare as text. Only the type: a column may itself be called "text".
    sql = re.sub(r'(?<=[A-Za-z0-9_])(\s+)TEXT\b(?!\s+COLLATE)', r'\1TEXT COLLATE "C"', sql, flags=re.I)
    return sql


# ---- Postgres connection with the sqlite3-like surface -------------------------------------------------------------------
class _Link:
    """One real Postgres connection, shared by every PgConnection of one thread (the pooler allows few connections),
    and the schema it is currently pointed at. A lock keeps two threads from interleaving on it."""

    def __init__(self, url: str):
        self.url = url
        self.conn = None
        self.schema: str | None = None
        self.known: set[str] = set()
        self.lock = threading.RLock()

    def ensure(self) -> None:
        if self.conn is None or self.conn.closed:
            self.conn = psycopg.connect(self.url, autocommit=True, prepare_threshold=None, connect_timeout=15)
            self.schema, self.known = None, set()

    def use(self, schema: str) -> None:
        if self.schema == schema:
            return
        if schema not in self.known:
            self.conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
            self.known.add(schema)
        self.conn.execute(f'SET search_path TO "{schema}"')
        self.schema = schema


class PgConnection:
    def __init__(self, url: str, schema: str | None = None, link: _Link | None = None):
        if psycopg is None:
            raise RuntimeError("Postgres needs the psycopg package: pip install \"psycopg[binary]\"")
        parts = urlparse(url)
        query = dict(parse_qsl(parts.query))
        self.schema = schema or query.pop("schema", None) or os.environ.get("GATE0_DB_SCHEMA") or DEFAULT_SCHEMA
        if not _SCHEMA_NAME.match(self.schema):
            raise ValueError("the database schema name may only hold letters, digits and underscores")
        self.url = urlunparse(parts._replace(query=urlencode(query)))
        self._info: dict[str, tuple[list[str], list[str]]] = {}
        self.tables: set[str] = set()                 # tables seen to exist: not asked again
        self._link = link or _Link(self.url)
        with self._link.lock:
            self._link.ensure()
            self._link.use(self.schema)

    def _table_info(self, table: str) -> tuple[list[str], list[str]]:
        if table not in self._info:
            cols = [r[0] for r in self._run(
                "SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() "
                "AND table_name=%s ORDER BY ordinal_position", (table,)).fetchall()]
            pk = [r[0] for r in self._run(
                "SELECT kcu.column_name FROM information_schema.table_constraints tc "
                "JOIN information_schema.key_column_usage kcu ON tc.constraint_name=kcu.constraint_name "
                "AND tc.table_schema=kcu.table_schema WHERE tc.constraint_type='PRIMARY KEY' "
                "AND tc.table_schema=current_schema() AND tc.table_name=%s ORDER BY kcu.ordinal_position", (table,)).fetchall()]
            if not cols or not pk:
                raise sqlite3.OperationalError(f"no such table: {table}")
            self._info[table] = (cols, pk)
        return self._info[table]

    def _run(self, sql: str, params=None):
        link = self._link
        with link.lock:
            for attempt in (1, 2):
                try:
                    link.ensure()
                    link.use(self.schema)
                    return link.conn.execute(sql, params)
                except psycopg.OperationalError:
                    if attempt == 2 or link.conn is None or not link.conn.closed:
                        raise                         # the pooler dropped an idle connection: reconnect once

    def execute(self, sql: str, params=()):
        return self._run(translate(sql, self._table_info), params)

    def executemany(self, sql: str, seq) -> None:
        for params in seq:
            self.execute(sql, params)

    def executescript(self, script: str) -> None:
        key = (self.url, self.schema, hashlib.md5(script.encode()).hexdigest())
        if key in _ready:
            return
        statements, tables = [], []
        # comments go first: one that holds a ";" would otherwise be cut in two and its second half run as SQL
        for stmt in (s.strip() for s in re.sub(r"--[^\n]*", "", script).split(";")):
            if not stmt:
                continue
            statements.append(translate_ddl(stmt))
            m = re.search(r"^\s*CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(\w+)", stmt, re.I | re.M)   # also after a -- comment
            if m:
                tables.append(m.group(1))
        # Supabase serves tables through its REST API: lock them down. All in one round trip (the server is far away).
        statements += [f'ALTER TABLE "{t}" ENABLE ROW LEVEL SECURITY' for t in tables]
        self._run("; ".join(statements))
        _ready.add(key)

    def commit(self) -> None:                         # autocommit: nothing to do
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:                          # the real connection is shared and lives as long as its thread
        return None


def table_columns(conn, table: str) -> set[str]:
    if isinstance(conn, PgConnection):
        return {r[0] for r in conn._run("SELECT column_name FROM information_schema.columns WHERE table_schema="
                                        "current_schema() AND table_name=%s", (table,)).fetchall()}
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


_local = threading.local()


def _postgres(url: str, schema: str | None = None, fresh: bool = False) -> PgConnection:
    """A PgConnection for this thread: one real connection per thread and database, shared by every schema."""
    links = _local.__dict__.setdefault("links", {})
    link = links.get(url)
    if link is None:
        link = links[url] = _Link(url)
    cache = _local.__dict__.setdefault("conns", {})
    conn = None if fresh else cache.get((url, schema))
    if conn is None:
        conn = PgConnection(url, schema, link)
        cache[(url, schema)] = conn
    return conn


def own_connection(target):
    """A connection to Postgres that is not the calling thread's: it can be kept and used by every thread, and does not
    wait behind their queries. Opening one takes several trips to the database, so keep it. Anything else: connect()."""
    return PgConnection(str(target)) if is_postgres(target) else connect(target, check_same_thread=False)


def connect(target, check_same_thread: bool = True):
    """A SQLite file or :memory:, or Postgres for a postgres:// URL (a connection shared by the calling thread)."""
    target = str(target)
    test_url = os.environ.get("GATE0_TEST_DATABASE_URL", "")
    if test_url and not is_postgres(target):
        schema = "t_" + (uuid.uuid4().hex[:12] if target == ":memory:" else hashlib.md5(target.encode()).hexdigest()[:12])
        if (test_url, schema) not in test_schemas:
            test_schemas.append((test_url, schema))
        return _postgres(test_url, schema, fresh=target == ":memory:")
    if is_postgres(target):
        return _postgres(target)
    conn = sqlite3.connect(target, timeout=30.0, check_same_thread=check_same_thread)
    if target != ":memory:":
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.OperationalError:
            pass
    return conn


def drop_test_schemas() -> None:
    """Removes the throwaway schemas a Postgres test run created."""
    for url, schema in test_schemas:
        try:
            conn = psycopg.connect(url, autocommit=True, prepare_threshold=None, connect_timeout=15)
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            conn.close()
        except Exception:
            pass
    test_schemas.clear()


# ---- Standard call outcomes (ACK-75): exactly one outcome per finished conversation ------------------------------------
OUTCOME_VALUES = tuple(o.value for o in CallOutcome)
OUTCOME_SQL_LIST = ", ".join(f"'{v}'" for v in OUTCOME_VALUES)
OUTCOME_CHECK = f"CHECK (outcome IS NULL OR outcome IN ({OUTCOME_SQL_LIST}))"


def _table_exists(conn, table: str) -> bool:
    if isinstance(conn, PgConnection):
        if table not in conn.tables and conn._run(
            "SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema() AND table_name=%s",
            (table,),
        ).fetchone() is not None:
            conn.tables.add(table)
        return table in conn.tables
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def validate_outcome(outcome: CallOutcome | str | None) -> str | None:
    """Validate that a stored outcome is NULL (open) or one of the four CallOutcome values."""
    if outcome is None or outcome == "":
        return None
    return parse_call_outcome(outcome).value


def classify_call_outcome(
    status: str,
    understood_weather: str = "",
    stop_calls_requested: str = "",
    callback_time: str = "",
    *,
    has_callback: bool = False,
    follow_up_action: str = "",
    escalation_requested: bool = False,
    retry_pending: bool = False,
    live: bool = False,
) -> CallOutcome | None:
    """Shared outcome mapping for new writes and historical migration.

    Returns None while a conversation is still open (in flight or automatic retry pending).
    """
    if live or retry_pending:
        return None
    if escalation_requested or (stop_calls_requested or "").strip().lower() == "yes":
        return CallOutcome.HUMAN_ESCALATION
    if (callback_time or "").strip() or has_callback or (follow_up_action or "").strip():
        return CallOutcome.FOLLOW_UP_REQUIRED
    if (status or "").strip().lower() == "answered" and (understood_weather or "").strip().lower() == "yes":
        return CallOutcome.COMPLETED
    return CallOutcome.UNRESOLVED


def _has_outcome_check(conn, table: str) -> bool:
    if isinstance(conn, PgConnection):
        return conn._run(
            "SELECT 1 FROM pg_constraint c JOIN pg_class t ON c.conrelid=t.oid "
            "JOIN pg_namespace n ON t.relnamespace=n.oid "
            "WHERE n.nspname=current_schema() AND t.relname=%s AND c.contype='c' "
            "AND pg_get_constraintdef(c.oid) LIKE %s",
            (table, "%Human Escalation%"),
        ).fetchone() is not None
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    return bool(row and row[0] and "Human Escalation" in row[0] and "CHECK" in row[0].upper())


def _enforce_outcome_check(conn, table: str) -> None:
    """Ensure an existing conversation table enforces OUTCOME_CHECK, preserving rows, columns, and indexes."""
    if not _table_exists(conn, table) or "outcome" not in table_columns(conn, table) or _has_outcome_check(conn, table):
        return
    if isinstance(conn, PgConnection):
        conn.execute(f"ALTER TABLE {table} ADD CONSTRAINT {table}_outcome_check {OUTCOME_CHECK}")
        return
    ddl_row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if not ddl_row or not ddl_row[0]:
        return
    orig_ddl = ddl_row[0]
    tmp_table = f"_ack75_mig_{table}"
    new_ddl = re.sub(
        rf'(CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?)"?{re.escape(table)}"?\b',
        rf"\1{tmp_table}",
        orig_ddl,
        count=1,
        flags=re.I,
    )
    patched = re.sub(r"\b(outcome\s+TEXT)\b", rf"\1 {OUTCOME_CHECK}", new_ddl, count=1, flags=re.I)
    if patched == new_ddl:
        idx = new_ddl.rfind(")")
        if idx == -1:
            return
        patched = f"{new_ddl[:idx]}, {OUTCOME_CHECK}{new_ddl[idx:]}"
    indexes = [
        r[0]
        for r in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL",
            (table,),
        ).fetchall()
    ]
    cols = [f'"{r[1]}"' for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    col_list = ", ".join(cols)
    conn.commit()
    conn.execute(f"DROP TABLE IF EXISTS {tmp_table}")
    conn.execute(patched)
    conn.execute(f"INSERT INTO {tmp_table}({col_list}) SELECT {col_list} FROM {table}")
    conn.execute(f"DROP TABLE {table}")
    conn.execute(f"ALTER TABLE {tmp_table} RENAME TO {table}")
    for idx_sql in indexes:
        conn.execute(idx_sql)
    conn.commit()


def ensure_outcome_schema(conn) -> None:
    """Add constrained `outcome` columns to conversation tables if missing."""
    for table in ("day_results", "dash_results", "visit_calls"):
        if _table_exists(conn, table) and "outcome" not in table_columns(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN outcome TEXT {OUTCOME_CHECK}")
    conn.commit()


def migrate_call_outcomes(conn) -> dict[str, int]:
    """Backfill `outcome` for existing finished conversations; preserve valid outcomes and leave open ones empty."""
    ensure_outcome_schema(conn)

    active_retries: set[tuple[str, str]] = set()
    if _table_exists(conn, "dash_retries"):
        active_retries = {
            (r[0], r[1])
            for r in conn.execute(
                "SELECT farmer_id, call_date FROM dash_retries WHERE status IN ('pending', 'calling')"
            ).fetchall()
        }

    active_live: set[tuple[str, str]] = set()
    if _table_exists(conn, "dash_live"):
        active_live = {
            (r[0], r[1])
            for r in conn.execute("SELECT farmer_id, call_date FROM dash_live WHERE kind <> 'test'").fetchall()
        }

    callbacks: set[tuple[str, str]] = set()
    if _table_exists(conn, "dash_callbacks"):
        callbacks = {
            (r[0], r[1])
            for r in conn.execute("SELECT farmer_id, source_date FROM dash_callbacks").fetchall()
        }

    stops: set[tuple[str, str]] = set()
    if _table_exists(conn, "dash_stops"):
        stops = {
            (r[0], r[1])
            for r in conn.execute("SELECT farmer_id, call_date FROM dash_stops").fetchall()
        }

    migrated_dash = 0
    dash_outcomes: dict[tuple[str, str], str] = {}
    if _table_exists(conn, "dash_results"):
        for fid, day, st, und, stop, cb_txt, existing in conn.execute(
            "SELECT farmer_id, call_date, status, understood_weather, stop_calls_requested, callback_time, outcome "
            "FROM dash_results"
        ).fetchall():
            if existing in OUTCOME_VALUES:
                dash_outcomes[(fid, day)] = existing
                continue
            key = (fid, day)
            oc = classify_call_outcome(
                st or "",
                understood_weather=und or "",
                stop_calls_requested=stop or "",
                callback_time=cb_txt or "",
                has_callback=key in callbacks,
                escalation_requested=key in stops,
                retry_pending=key in active_retries,
                live=key in active_live,
            )
            if oc is not None:
                conn.execute(
                    "UPDATE dash_results SET outcome=? WHERE farmer_id=? AND call_date=?",
                    (oc.value, fid, day),
                )
                dash_outcomes[key] = oc.value
                migrated_dash += 1

    migrated_day = 0
    if _table_exists(conn, "day_results"):
        for fid, day, existing in conn.execute(
            "SELECT farmer_id, call_date, outcome FROM day_results"
        ).fetchall():
            if existing in OUTCOME_VALUES:
                continue
            key = (fid, day)
            if key in active_retries or key in active_live:
                continue
            # A standalone day_results row with no dash_results confirmation evidence has no completion evidence -> Unresolved
            oc_val = dash_outcomes.get(key, CallOutcome.UNRESOLVED.value)
            conn.execute(
                "UPDATE day_results SET outcome=? WHERE farmer_id=? AND call_date=?",
                (oc_val, fid, day),
            )
            migrated_day += 1

    migrated_visit = 0
    if _table_exists(conn, "visit_calls"):
        vcols = table_columns(conn, "visit_calls")
        ack_sel = "acknowledged" if "acknowledged" in vcols else "''"
        issue_sel = "farmer_issue" if "farmer_issue" in vcols else "''"
        cb_sel = "callback_time" if "callback_time" in vcols else "''"
        for eid, st, existing, ack, issue, cb_txt in conn.execute(
            f"SELECT event_id, status, outcome, {ack_sel}, {issue_sel}, {cb_sel} FROM visit_calls"
        ).fetchall():
            st_norm = (st or "").strip().lower()
            if st_norm in ("received", "calling"):
                continue
            if existing in OUTCOME_VALUES:
                continue
            oc = classify_call_outcome(
                "answered" if st_norm == "completed" else st_norm,
                understood_weather="yes" if (ack or "").strip().lower() == "yes" else "",
                callback_time=cb_txt or "",
                escalation_requested=bool((issue or "").strip()),
                live=False,
            )
            if oc is not None:
                conn.execute("UPDATE visit_calls SET outcome=? WHERE event_id=?", (oc.value, eid))
                migrated_visit += 1

    conn.commit()
    for table in ("day_results", "dash_results", "visit_calls"):
        _enforce_outcome_check(conn, table)
    return {"dash_results": migrated_dash, "day_results": migrated_day, "visit_calls": migrated_visit}
