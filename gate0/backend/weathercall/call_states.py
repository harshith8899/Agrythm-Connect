"""ACK-76 persistence, atomic state transitions, assignment, stop-call governance, and historical migration."""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from .contracts import CallOutcome, CallState, parse_call_state
from .db import (
    OUTCOME_VALUES,
    IntegrityError,
    OperationalError,
    PgConnection,
    _table_exists,
    migrate_call_outcomes,
    table_columns,
)
from .state_machine import (
    ConcurrencyConflictError,
    InvalidTransitionError,
    UnauthorizedTransitionError,
    validate_transition,
)

IST = timezone(timedelta(hours=5, minutes=30))

STATE_VALUES = tuple(s.value for s in CallState)
STATE_SQL_LIST = ", ".join(f"'{v}'" for v in STATE_VALUES)
CALL_STATE_CHECK = f"CHECK (call_state IN ({STATE_SQL_LIST}))"
CALL_STATE_NULLABLE_CHECK = f"CHECK (call_state IS NULL OR call_state IN ({STATE_SQL_LIST}))"

CALL_STATE_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS call_cases(
  case_id TEXT PRIMARY KEY,
  source_table TEXT NOT NULL DEFAULT 'dash_results',
  farmer_id TEXT NOT NULL DEFAULT '',
  call_date TEXT NOT NULL DEFAULT '',
  parent_case_id TEXT,
  record_kind TEXT NOT NULL DEFAULT 'weather',
  call_state TEXT NOT NULL {CALL_STATE_CHECK},
  version INT NOT NULL DEFAULT 1,
  assigned_owner TEXT NOT NULL DEFAULT '',
  assigned_role TEXT NOT NULL DEFAULT '',
  assignment_reason TEXT NOT NULL DEFAULT '',
  assigned_at TEXT NOT NULL DEFAULT '',
  escalation_reason TEXT NOT NULL DEFAULT '',
  fallback_status TEXT NOT NULL DEFAULT '',
  fallback_channel TEXT NOT NULL DEFAULT '',
  fallback_error TEXT NOT NULL DEFAULT '',
  resolution_note TEXT NOT NULL DEFAULT '',
  resolved_by TEXT NOT NULL DEFAULT '',
  resolved_at TEXT NOT NULL DEFAULT '',
  verification_note TEXT NOT NULL DEFAULT '',
  verified_by TEXT NOT NULL DEFAULT '',
  verified_at TEXT NOT NULL DEFAULT '',
  reopen_reason TEXT NOT NULL DEFAULT '',
  cancelled_reason TEXT NOT NULL DEFAULT '',
  cancelled_by TEXT NOT NULL DEFAULT '',
  cancelled_at TEXT NOT NULL DEFAULT '',
  pending_retry_at TEXT NOT NULL DEFAULT '',
  pending_callback_at TEXT NOT NULL DEFAULT '',
  last_event_id TEXT NOT NULL DEFAULT '',
  last_event_ts TEXT NOT NULL DEFAULT '',
  last_attempt_no INT NOT NULL DEFAULT 0,
  migration_flag TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS call_state_history(
  history_id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL,
  record_status TEXT NOT NULL CHECK (record_status IN ('accepted', 'rejected', 'ignored', 'migrated')),
  previous_state TEXT CHECK (previous_state IS NULL OR previous_state IN ({STATE_SQL_LIST})),
  new_state TEXT CHECK (new_state IS NULL OR new_state IN ({STATE_SQL_LIST})),
  requested_state TEXT CHECK (requested_state IS NULL OR requested_state IN ({STATE_SQL_LIST})),
  transition_at TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  actor_id TEXT NOT NULL DEFAULT '',
  actor_role TEXT NOT NULL DEFAULT '',
  event_source TEXT NOT NULL DEFAULT '',
  provider_event_id TEXT NOT NULL DEFAULT '',
  correlation_id TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS case_assignment_history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_id TEXT NOT NULL,
  previous_owner TEXT NOT NULL DEFAULT '',
  new_owner TEXT NOT NULL DEFAULT '',
  new_role TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  changed_by TEXT NOT NULL DEFAULT '',
  changed_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS stop_call_requests(
  request_id TEXT PRIMARY KEY,
  farmer_id TEXT NOT NULL,
  case_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending_approval', 'approved', 'resumed')),
  requested_at TEXT NOT NULL DEFAULT '',
  requested_by TEXT NOT NULL DEFAULT 'farmer',
  suspended_at TEXT NOT NULL DEFAULT '',
  approved_by TEXT NOT NULL DEFAULT '',
  approved_at TEXT NOT NULL DEFAULT '',
  approval_note TEXT NOT NULL DEFAULT '',
  resumed_by TEXT NOT NULL DEFAULT '',
  resumed_at TEXT NOT NULL DEFAULT '',
  resume_reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS processed_call_events(
  dedup_key TEXT PRIMARY KEY,
  case_id TEXT NOT NULL,
  event_source TEXT NOT NULL DEFAULT '',
  event_ts TEXT NOT NULL DEFAULT '',
  attempt_no INT NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'applied',
  note TEXT NOT NULL DEFAULT '',
  recorded_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_call_cases_state ON call_cases(call_state);
CREATE INDEX IF NOT EXISTS idx_call_cases_owner ON call_cases(assigned_owner);
CREATE INDEX IF NOT EXISTS idx_call_cases_farmer ON call_cases(farmer_id, call_date);
CREATE INDEX IF NOT EXISTS idx_call_cases_parent ON call_cases(parent_case_id);
CREATE INDEX IF NOT EXISTS idx_call_history_case ON call_state_history(case_id, transition_at);
CREATE INDEX IF NOT EXISTS idx_call_history_event ON call_state_history(provider_event_id);
CREATE INDEX IF NOT EXISTS idx_processed_events_case ON processed_call_events(case_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_stop_requests_farmer ON stop_call_requests(farmer_id, status);
"""


def _install_sqlite_append_only_triggers(conn) -> None:
    if isinstance(conn, PgConnection):
        return
    conn.executescript(
        """
        CREATE TRIGGER IF NOT EXISTS trg_call_state_history_no_update
        BEFORE UPDATE ON call_state_history
        BEGIN
          SELECT RAISE(ABORT, 'call_state_history is append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS trg_call_state_history_no_delete
        BEFORE DELETE ON call_state_history
        BEGIN
          SELECT RAISE(ABORT, 'call_state_history is append-only');
        END;
        """
    )


def ensure_call_state_schema(conn) -> None:
    """Create ACK-76 state/history/ownership/stop tables, indexes, constraints, and triggers."""
    conn.executescript(CALL_STATE_SCHEMA)
    for table in ("dash_results", "day_results", "visit_calls", "dash_callbacks"):
        if _table_exists(conn, table) and "call_state" not in table_columns(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN call_state TEXT {CALL_STATE_NULLABLE_CHECK}")
    _install_sqlite_append_only_triggers(conn)
    conn.commit()


def callback_case_id(farmer_id: str, due_at: str) -> str:
    return f"CB-{farmer_id}-{due_at}"


def _parse_iso(ts: str) -> datetime | None:
    if not (ts or "").strip():
        return None
    try:
        dt = datetime.fromisoformat(ts.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        return dt
    except ValueError:
        return None


@dataclass(frozen=True)
class TransitionResult:
    applied: bool
    status: str          # accepted | ignored
    case_id: str
    previous_state: CallState | None
    current_state: CallState
    version: int
    history_id: str = ""
    reason: str = ""


class CallStateStore:
    """Centralized transactional manager for call states, history, assignment, and governance."""

    def __init__(self, conn, lock, now_fn: Callable[[], datetime] | None = None, farm_reader=None):
        self.db = conn
        self.lock = lock
        self._now = now_fn or (lambda: datetime.now(IST))
        self.farm_reader = farm_reader
        self.on_escalation = None                    # told about every case handed to a person (app_settings.py)
        ensure_call_state_schema(self.db)

    def _stamp(self) -> str:
        return self._now().isoformat(timespec="seconds")

    # -- low-level append-only history insert (kept isolated for testability & strict immutability) ---------------
    def _insert_history_row(
        self,
        *,
        history_id: str,
        case_id: str,
        record_status: str,
        previous_state: str | None,
        new_state: str | None,
        requested_state: str | None,
        transition_at: str,
        reason: str,
        actor_id: str,
        actor_role: str,
        event_source: str,
        provider_event_id: str,
        correlation_id: str,
    ) -> None:
        self.db.execute(
            "INSERT INTO call_state_history("
            "history_id, case_id, record_status, previous_state, new_state, requested_state, "
            "transition_at, reason, actor_id, actor_role, event_source, provider_event_id, correlation_id"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                history_id,
                case_id,
                record_status,
                previous_state,
                new_state,
                requested_state,
                transition_at,
                (reason or "")[:300],
                (actor_id or "")[:80],
                (actor_role or "")[:40],
                (event_source or "")[:80],
                (provider_event_id or "")[:120],
                (correlation_id or "")[:120],
            ),
        )

    def _sync_backing_state(self, case_id: str, source_table: str, farmer_id: str, call_date: str, state: str, pending_cb: str = "") -> None:
        try:
            if source_table == "dash_results" and _table_exists(self.db, "dash_results"):
                self.db.execute(
                    "UPDATE dash_results SET call_state=? WHERE farmer_id=? AND call_date=?",
                    (state, farmer_id, call_date),
                )
            elif source_table == "visit_calls" and _table_exists(self.db, "visit_calls"):
                self.db.execute("UPDATE visit_calls SET call_state=? WHERE event_id=?", (state, case_id))
            elif source_table == "dash_callbacks" and _table_exists(self.db, "dash_callbacks") and pending_cb:
                self.db.execute(
                    "UPDATE dash_callbacks SET call_state=? WHERE farmer_id=? AND due_at=?",
                    (state, farmer_id, pending_cb),
                )
        except OperationalError:
            pass

    # -- ownership resolution (Decision 9) ---------------------------------------------------------------------------
    def resolve_auto_owner(
        self,
        farmer_id: str,
        escalation_kind: str = "ops",
        agronomist_hint: str = "",
    ) -> tuple[str, str, str]:
        """Resolve an eligible owner from existing farmer/regional/ops metadata without inventing fake owners.

        Returns (assigned_owner, assigned_role, assignment_reason).
        """
        agro = (agronomist_hint or "").strip()
        fpo = ""
        district = ""
        state = ""
        if self.farm_reader is not None:
            try:
                for row in (self.farm_reader.summaries() or ()):
                    if str(row.get("farmer_id") or "") == farmer_id:
                        agro = agro or str(row.get("agronomist") or "").strip()
                        fpo = str(row.get("fpo_operator") or "").strip()
                        district = str(row.get("district") or "").strip()
                        state = str(row.get("state") or "").strip()
                        break
            except Exception:
                pass
        if not district and _table_exists(self.db, "dash_farmers"):
            try:
                r = self.db.execute(
                    "SELECT district, state FROM dash_farmers WHERE farmer_id=?", (farmer_id,)
                ).fetchone()
                if r:
                    district = (r[0] or "").strip()
                    state = (r[1] or "").strip()
            except OperationalError:
                pass

        if agro:
            return agro, "agronomist", f"Auto-assigned to farmer's agronomist ({agro})"

        if _table_exists(self.db, "dash_settings"):
            try:
                regional_raw = self.db.execute(
                    "SELECT value FROM dash_settings WHERE key='regional_owners'"
                ).fetchone()
                if regional_raw and regional_raw[0]:
                    regional = json.loads(regional_raw[0])
                    if isinstance(regional, dict):
                        for key in (district, state, "default"):
                            if key and str(regional.get(key) or "").strip():
                                owner = str(regional[key]).strip()
                                role = "agronomist" if escalation_kind == "agronomy" else "ops_manager"
                                return owner, role, f"Auto-assigned by regional rule ({key})"
                ops_raw = self.db.execute(
                    "SELECT value FROM dash_settings WHERE key='default_ops_owner'"
                ).fetchone()
                if ops_raw and (ops_raw[0] or "").strip():
                    owner = ops_raw[0].strip()
                    return owner, "ops_manager", "Auto-assigned to configured Operations owner"
            except (OperationalError, ValueError):
                pass

        if escalation_kind == "agronomy" and fpo:
            return fpo, "fpo_operator", f"Auto-assigned to FPO operator ({fpo})"
        return "", "", "No eligible owner configured; placed in unassigned queue"

    def eligible_owners(self) -> list[dict]:
        """List configured eligible owners from regional rules, settings, farmer records, and existing cases."""
        found: dict[str, str] = {}
        if self.farm_reader is not None:
            try:
                for row in (self.farm_reader.summaries() or ()):
                    agro = str(row.get("agronomist") or "").strip()
                    fpo = str(row.get("fpo_operator") or "").strip()
                    if agro:
                        found.setdefault(agro, "agronomist")
                    if fpo:
                        found.setdefault(fpo, "fpo_operator")
            except Exception:
                pass
        if _table_exists(self.db, "dash_settings"):
            try:
                r = self.db.execute("SELECT value FROM dash_settings WHERE key='default_ops_owner'").fetchone()
                if r and (r[0] or "").strip():
                    found.setdefault(r[0].strip(), "ops_manager")
                reg = self.db.execute("SELECT value FROM dash_settings WHERE key='regional_owners'").fetchone()
                if reg and reg[0]:
                    data = json.loads(reg[0])
                    if isinstance(data, dict):
                        for v in data.values():
                            if str(v or "").strip():
                                found.setdefault(str(v).strip(), "ops_manager")
                elig = self.db.execute("SELECT value FROM dash_settings WHERE key='eligible_owners'").fetchone()
                if elig and elig[0]:
                    data = json.loads(elig[0])
                    if isinstance(data, list):
                        for item in data:
                            if isinstance(item, dict) and (item.get("owner") or "").strip():
                                found[item["owner"].strip()] = str(item.get("role") or "ops_manager")
                            elif isinstance(item, str) and item.strip():
                                found.setdefault(item.strip(), "ops_manager")
            except (OperationalError, ValueError):
                pass
        for owner, role in self.db.execute(
            "SELECT DISTINCT assigned_owner, assigned_role FROM call_cases WHERE assigned_owner <> ''"
        ).fetchall():
            found.setdefault(owner, role or "ops_manager")
        return [{"owner": k, "role": v} for k, v in sorted(found.items())]

    # -- case creation & transitions ---------------------------------------------------------------------------------
    def ensure_case(
        self,
        case_id: str,
        *,
        source_table: str = "dash_results",
        farmer_id: str = "",
        call_date: str = "",
        parent_case_id: str | None = None,
        record_kind: str = "weather",
        initial_state: CallState | str = CallState.SCHEDULED,
        reason: str = "case_created",
        actor_id: str = "system",
        actor_role: str = "system",
        event_source: str = "service",
        provider_event_id: str = "",
        correlation_id: str = "",
        pending_retry_at: str = "",
        pending_callback_at: str = "",
        assigned_owner: str = "",
        assigned_role: str = "",
        at: str | None = None,
    ) -> tuple[bool, CallState]:
        """Create a tracked call_cases row if missing, writing its initial accepted history atomically."""
        st = parse_call_state(initial_state)
        stamp = at or self._stamp()
        with self.lock:
            existing = self.db.execute(
                "SELECT call_state FROM call_cases WHERE case_id=?", (case_id,)
            ).fetchone()
            if existing:
                return False, parse_call_state(existing[0])
            hid = uuid.uuid4().hex
            try:
                self.db.execute(
                    "INSERT INTO call_cases("
                    "case_id, source_table, farmer_id, call_date, parent_case_id, record_kind, "
                    "call_state, version, assigned_owner, assigned_role, pending_retry_at, pending_callback_at, "
                    "last_event_id, last_event_ts, created_at, updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        case_id,
                        source_table,
                        farmer_id,
                        call_date,
                        parent_case_id,
                        record_kind,
                        st.value,
                        1,
                        assigned_owner,
                        assigned_role,
                        pending_retry_at,
                        pending_callback_at,
                        provider_event_id,
                        stamp if provider_event_id else "",
                        stamp,
                        stamp,
                    ),
                )
                self._sync_backing_state(case_id, source_table, farmer_id, call_date, st.value, pending_callback_at)
                self._insert_history_row(
                    history_id=hid,
                    case_id=case_id,
                    record_status="accepted",
                    previous_state=None,
                    new_state=st.value,
                    requested_state=st.value,
                    transition_at=stamp,
                    reason=reason,
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_source=event_source,
                    provider_event_id=provider_event_id,
                    correlation_id=correlation_id or case_id,
                )
                if provider_event_id:
                    self.db.execute(
                        "INSERT OR IGNORE INTO processed_call_events("
                        "dedup_key, case_id, event_source, event_ts, attempt_no, status, note, recorded_at"
                        ") VALUES(?,?,?,?,?,?,?,?)",
                        (
                            f"{case_id}:{event_source}:{provider_event_id}",
                            case_id,
                            event_source,
                            stamp,
                            0,
                            "applied",
                            reason,
                            stamp,
                        ),
                    )
                self.db.commit()
                return True, st
            except Exception:
                try:
                    self.db.rollback()
                except Exception:
                    pass
                raise

    def record_ignored_event(
        self,
        case_id: str,
        *,
        reason: str,
        actor_id: str = "system",
        actor_role: str = "telephony",
        event_source: str = "webhook",
        provider_event_id: str = "",
        requested_state: CallState | str | None = None,
    ) -> str:
        """Append an 'ignored' audit entry without modifying current state."""
        req = parse_call_state(requested_state) if requested_state else None
        with self.lock:
            row = self.db.execute("SELECT call_state FROM call_cases WHERE case_id=?", (case_id,)).fetchone()
            if not row:
                return ""
            current = parse_call_state(row[0])
            return self._record_audit_only(
                case_id=case_id,
                record_status="ignored",
                previous_state=current,
                requested_state=req,
                reason=reason,
                actor_id=actor_id,
                actor_role=actor_role,
                event_source=event_source,
                provider_event_id=provider_event_id,
                correlation_id=case_id,
            )

    def _record_audit_only(
        self,
        *,
        case_id: str,
        record_status: str,
        previous_state: CallState,
        requested_state: CallState | None,
        reason: str,
        actor_id: str,
        actor_role: str,
        event_source: str,
        provider_event_id: str,
        correlation_id: str,
        dedup_key: str = "",
        attempt_no: int = 0,
        event_ts: str = "",
    ) -> str:
        stamp = self._stamp()
        hid = uuid.uuid4().hex
        self._insert_history_row(
            history_id=hid,
            case_id=case_id,
            record_status=record_status,
            previous_state=previous_state.value,
            new_state=None,
            requested_state=requested_state.value if requested_state else None,
            transition_at=stamp,
            reason=reason,
            actor_id=actor_id,
            actor_role=actor_role,
            event_source=event_source,
            provider_event_id=provider_event_id,
            correlation_id=correlation_id,
        )
        if dedup_key and record_status == "ignored":
            self.db.execute(
                "INSERT OR IGNORE INTO processed_call_events("
                "dedup_key, case_id, event_source, event_ts, attempt_no, status, note, recorded_at"
                ") VALUES(?,?,?,?,?,?,?,?)",
                (dedup_key, case_id, event_source, event_ts or stamp, attempt_no, "ignored", reason[:120], stamp),
            )
        self.db.commit()
        return hid

    def transition(
        self,
        case_id: str,
        target_state: CallState | str,
        *,
        reason: str,
        actor_id: str = "system",
        actor_role: str = "system",
        event_source: str = "service",
        provider_event_id: str = "",
        dedup_key: str = "",
        correlation_id: str = "",
        event_ts: str = "",
        attempt_no: int | None = None,
        is_provider_event: bool = False,
        expected_version: int | None = None,
        expected_state: CallState | str | None = None,
        verified: bool = False,
        updates: dict | None = None,
        on_commit_in_tx: Callable[[], None] | None = None,
    ) -> TransitionResult:
        """Load, deduplicate, validate, atomically update state + history + optional side tables."""
        target = parse_call_state(target_state)
        stamp = self._stamp()
        eff_dedup = dedup_key or (f"{case_id}:{event_source}:{provider_event_id}" if provider_event_id else "")

        with self.lock:
            row = self.db.execute(
                "SELECT call_state, version, source_table, farmer_id, call_date, assigned_owner, "
                "last_event_ts, last_attempt_no, pending_callback_at "
                "FROM call_cases WHERE case_id=?",
                (case_id,),
            ).fetchone()
            if not row:
                raise KeyError(f"Unknown call case: {case_id}")
            current = parse_call_state(row[0])
            version = int(row[1])
            source_table, farmer_id, call_date = row[2], row[3], row[4]
            assigned_owner = row[5] or ""
            last_event_ts = row[6] or ""
            last_attempt_no = int(row[7] or 0)
            pending_cb = row[8] or ""

            # 1. Duplicate provider event check
            if eff_dedup:
                seen = self.db.execute(
                    "SELECT 1 FROM processed_call_events WHERE dedup_key=?", (eff_dedup,)
                ).fetchone()
                if seen is not None:
                    hid = self._record_audit_only(
                        case_id=case_id,
                        record_status="ignored",
                        previous_state=current,
                        requested_state=target,
                        reason=f"duplicate event ({eff_dedup})",
                        actor_id=actor_id,
                        actor_role=actor_role,
                        event_source=event_source,
                        provider_event_id=provider_event_id,
                        correlation_id=correlation_id or case_id,
                    )
                    return TransitionResult(
                        applied=False,
                        status="ignored",
                        case_id=case_id,
                        previous_state=current,
                        current_state=current,
                        version=version,
                        history_id=hid,
                        reason="duplicate_event",
                    )

            # 2. Outdated/delayed provider event check
            ev_dt = _parse_iso(event_ts)
            last_dt = _parse_iso(last_event_ts)
            if attempt_no is not None and attempt_no < last_attempt_no:
                hid = self._record_audit_only(
                    case_id=case_id,
                    record_status="ignored",
                    previous_state=current,
                    requested_state=target,
                    reason=f"outdated attempt_no {attempt_no} < {last_attempt_no}",
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_source=event_source,
                    provider_event_id=provider_event_id,
                    correlation_id=correlation_id or case_id,
                    dedup_key=eff_dedup,
                    attempt_no=attempt_no,
                    event_ts=event_ts,
                )
                return TransitionResult(
                    applied=False,
                    status="ignored",
                    case_id=case_id,
                    previous_state=current,
                    current_state=current,
                    version=version,
                    history_id=hid,
                    reason="outdated_attempt",
                )
            if ev_dt is not None and last_dt is not None and ev_dt < last_dt:
                hid = self._record_audit_only(
                    case_id=case_id,
                    record_status="ignored",
                    previous_state=current,
                    requested_state=target,
                    reason=f"delayed event timestamp ({event_ts} < {last_event_ts})",
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_source=event_source,
                    provider_event_id=provider_event_id,
                    correlation_id=correlation_id or case_id,
                    dedup_key=eff_dedup,
                    attempt_no=attempt_no or 0,
                    event_ts=event_ts,
                )
                return TransitionResult(
                    applied=False,
                    status="ignored",
                    case_id=case_id,
                    previous_state=current,
                    current_state=current,
                    version=version,
                    history_id=hid,
                    reason="delayed_event",
                )
            if is_provider_event and current in (
                CallState.COMPLETED,
                CallState.CLOSED,
                CallState.RESOLVED,
                CallState.AWAITING_HUMAN,
                CallState.HUMAN_ESCALATION,
            ) and target in (CallState.SCHEDULED, CallState.CALLING, CallState.NO_ANSWER, CallState.RETRY_SCHEDULED, CallState.NETWORK_INTERRUPTED):
                hid = self._record_audit_only(
                    case_id=case_id,
                    record_status="ignored",
                    previous_state=current,
                    requested_state=target,
                    reason=f"delayed provider event {target.value} ignored in {current.value}",
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_source=event_source,
                    provider_event_id=provider_event_id,
                    correlation_id=correlation_id or case_id,
                    dedup_key=eff_dedup,
                    attempt_no=attempt_no or 0,
                    event_ts=event_ts,
                )
                return TransitionResult(
                    applied=False,
                    status="ignored",
                    case_id=case_id,
                    previous_state=current,
                    current_state=current,
                    version=version,
                    history_id=hid,
                    reason="stale_state_event",
                )

            # 3. Optimistic concurrency check
            if expected_version is not None and version != expected_version:
                self._record_audit_only(
                    case_id=case_id,
                    record_status="rejected",
                    previous_state=current,
                    requested_state=target,
                    reason=f"concurrency version mismatch (expected {expected_version}, actual {version})",
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_source=event_source,
                    provider_event_id=provider_event_id,
                    correlation_id=correlation_id or case_id,
                )
                raise ConcurrencyConflictError(
                    f"Case {case_id} version changed (expected {expected_version}, got {version})."
                )
            if expected_state is not None and current != parse_call_state(expected_state):
                exp = parse_call_state(expected_state)
                self._record_audit_only(
                    case_id=case_id,
                    record_status="rejected",
                    previous_state=current,
                    requested_state=target,
                    reason=f"concurrency state mismatch (expected {exp.value}, actual {current.value})",
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_source=event_source,
                    provider_event_id=provider_event_id,
                    correlation_id=correlation_id or case_id,
                )
                raise ConcurrencyConflictError(
                    f"Case {case_id} state changed (expected {exp.value}, got {current.value})."
                )

            # 4. Validate against centralized matrix (no admin bypass allowed)
            try:
                validate_transition(
                    current,
                    target,
                    actor_id=actor_id,
                    actor_role=actor_role,
                    assigned_owner=assigned_owner,
                    note=reason,
                    verified=verified,
                )
            except (InvalidTransitionError, UnauthorizedTransitionError) as exc:
                self._record_audit_only(
                    case_id=case_id,
                    record_status="rejected",
                    previous_state=current,
                    requested_state=target,
                    reason=str(exc),
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_source=event_source,
                    provider_event_id=provider_event_id,
                    correlation_id=correlation_id or case_id,
                )
                raise

            # 5. Atomic update + append-only history + dedup marker + backing sync
            fields: dict[str, object] = {
                "call_state": target.value,
                "updated_at": stamp,
            }
            if provider_event_id:
                fields["last_event_id"] = provider_event_id
            if event_ts or provider_event_id:
                cand = event_ts or stamp
                if not last_dt or (_parse_iso(cand) or stamp) >= last_dt:
                    fields["last_event_ts"] = cand
            if attempt_no is not None and attempt_no >= last_attempt_no:
                fields["last_attempt_no"] = attempt_no
            if updates:
                fields.update(updates)

            set_clause = ", ".join(f"{k}=?" for k in fields)
            hid = uuid.uuid4().hex
            try:
                cur = self.db.execute(
                    f"UPDATE call_cases SET {set_clause}, version=version+1 "
                    "WHERE case_id=? AND version=? AND call_state=?",
                    (*fields.values(), case_id, version, current.value),
                )
                if cur.rowcount != 1:
                    self.db.rollback()
                    raise ConcurrencyConflictError(f"Concurrent update detected for case {case_id}.")

                eff_cb = str(fields.get("pending_callback_at", pending_cb) or pending_cb)
                self._sync_backing_state(case_id, source_table, farmer_id, call_date, target.value, eff_cb)
                self._insert_history_row(
                    history_id=hid,
                    case_id=case_id,
                    record_status="accepted",
                    previous_state=current.value,
                    new_state=target.value,
                    requested_state=target.value,
                    transition_at=stamp,
                    reason=reason,
                    actor_id=actor_id,
                    actor_role=actor_role,
                    event_source=event_source,
                    provider_event_id=provider_event_id,
                    correlation_id=correlation_id or case_id,
                )
                if eff_dedup:
                    self.db.execute(
                        "INSERT INTO processed_call_events("
                        "dedup_key, case_id, event_source, event_ts, attempt_no, status, note, recorded_at"
                        ") VALUES(?,?,?,?,?,?,?,?)",
                        (eff_dedup, case_id, event_source, event_ts or stamp, attempt_no or 0, "applied", reason[:120], stamp),
                    )
                if on_commit_in_tx is not None:
                    on_commit_in_tx()
                self.db.commit()
            except ConcurrencyConflictError:
                raise
            except Exception:
                try:
                    self.db.rollback()
                except Exception:
                    pass
                raise

        return TransitionResult(
            applied=True,
            status="accepted",
            case_id=case_id,
            previous_state=current,
            current_state=target,
            version=version + 1,
            history_id=hid,
            reason=reason,
        )

    # -- high-level domain actions (Decisions 3-11) ------------------------------------------------------------------
    def route_to_awaiting_human(
        self,
        case_id: str,
        *,
        escalation_kind: str = "ops",
        reason: str = "",
        agronomist_hint: str = "",
        actor_id: str = "system",
        actor_role: str = "system",
        event_source: str = "escalation",
        provider_event_id: str = "",
        fallback_status: str = "",
        fallback_channel: str = "",
        fallback_error: str = "",
    ) -> TransitionResult:
        """Route S11 Human Escalation (or S05/S07/S08/S09) to S12 Awaiting Human with auto-assignment."""
        with self.lock:
            row = self.db.execute(
                "SELECT call_state, farmer_id, assigned_owner FROM call_cases WHERE case_id=?", (case_id,)
            ).fetchone()
            if not row:
                raise KeyError(case_id)
            cur_state = parse_call_state(row[0])
            farmer_id = row[1]
            existing_owner = row[2] or ""
            if existing_owner:
                owner, role, assign_reason = existing_owner, "", "Preserved existing owner"
            else:
                owner, role, assign_reason = self.resolve_auto_owner(
                    farmer_id, escalation_kind=escalation_kind, agronomist_hint=agronomist_hint
                )
        stamp = self._stamp()
        updates = {
            "escalation_reason": (reason or "")[:300],
            "assigned_owner": owner,
            "assigned_role": role,
            "assignment_reason": assign_reason,
            "assigned_at": stamp,
        }
        if fallback_status:
            updates["fallback_status"] = fallback_status
        if fallback_channel:
            updates["fallback_channel"] = fallback_channel
        if fallback_error:
            updates["fallback_error"] = fallback_error[:300]

        def _record_assign():
            self.db.execute(
                "INSERT INTO case_assignment_history(case_id, previous_owner, new_owner, new_role, reason, changed_by, changed_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (case_id, existing_owner, owner, role, assign_reason, actor_id, stamp),
            )

        res = self.transition(
            case_id,
            CallState.AWAITING_HUMAN,
            reason=reason or assign_reason,
            actor_id=actor_id,
            actor_role=actor_role,
            event_source=event_source,
            provider_event_id=provider_event_id,
            updates=updates,
            on_commit_in_tx=_record_assign if not existing_owner else None,
        )
        if res.applied and self.on_escalation is not None:
            self.on_escalation(res.history_id or f"{case_id}:{stamp}", farmer_id, escalation_kind, reason or assign_reason, owner)
        return res

    def assign_case(
        self,
        case_id: str,
        new_owner: str,
        *,
        actor_id: str,
        actor_role: str,
        reason: str,
        new_role: str = "ops_manager",
        enforce_eligible_list: bool = False,
    ) -> dict:
        """Decision 10: Only authorized Operations managers may manually assign/reassign without changing state."""
        if (actor_role or "").strip().lower() != "ops_manager":
            raise UnauthorizedTransitionError("Only Operations managers may assign or reassign cases.")
        owner_clean = (new_owner or "").strip()
        if not owner_clean:
            raise InvalidTransitionError("New owner is required for reassignment.")
        if not (reason or "").strip():
            raise InvalidTransitionError("Reassignment reason is required.")
        if enforce_eligible_list:
            elig = {e["owner"] for e in self.eligible_owners()}
            if owner_clean not in elig:
                raise InvalidTransitionError(f"{owner_clean!r} is not an eligible owner.")
        stamp = self._stamp()
        with self.lock:
            row = self.db.execute(
                "SELECT call_state, version, assigned_owner FROM call_cases WHERE case_id=?", (case_id,)
            ).fetchone()
            if not row:
                raise KeyError(case_id)
            cur_state = parse_call_state(row[0])
            if cur_state is CallState.CLOSED:
                raise InvalidTransitionError("Cannot reassign a Closed (S14) case.")
            version, prev_owner = int(row[1]), row[2] or ""
            if not new_role:
                found = {e["owner"]: e["role"] for e in self.eligible_owners()}
                new_role = found.get(owner_clean, "ops_manager")
            try:
                cur = self.db.execute(
                    "UPDATE call_cases SET assigned_owner=?, assigned_role=?, assignment_reason=?, assigned_at=?, "
                    "updated_at=?, version=version+1 WHERE case_id=? AND version=?",
                    (owner_clean, new_role, reason.strip()[:300], stamp, stamp, case_id, version),
                )
                if cur.rowcount != 1:
                    self.db.rollback()
                    raise ConcurrencyConflictError(f"Concurrent update on case {case_id}")
                self.db.execute(
                    "INSERT INTO case_assignment_history("
                    "case_id, previous_owner, new_owner, new_role, reason, changed_by, changed_at"
                    ") VALUES(?,?,?,?,?,?,?)",
                    (case_id, prev_owner, owner_clean, new_role, reason.strip()[:300], actor_id, stamp),
                )
                self.db.commit()
            except Exception:
                try:
                    self.db.rollback()
                except Exception:
                    pass
                raise
        return self.get_case(case_id)

    def resolve_case(
        self,
        case_id: str,
        *,
        actor_id: str,
        actor_role: str,
        resolution_note: str,
        expected_version: int | None = None,
    ) -> TransitionResult:
        """Decision 3: Strictly only assigned_owner may move S12 -> S13 with mandatory resolution_note."""
        stamp = self._stamp()
        note = (resolution_note or "").strip()
        return self.transition(
            case_id,
            CallState.RESOLVED,
            reason=note,
            actor_id=actor_id,
            actor_role=actor_role,
            event_source="dashboard",
            expected_version=expected_version,
            updates={"resolution_note": note[:500], "resolved_by": actor_id, "resolved_at": stamp},
        )

    def close_case(
        self,
        case_id: str,
        *,
        actor_id: str,
        actor_role: str,
        verified: bool = False,
        verification_note: str = "",
        expected_version: int | None = None,
    ) -> TransitionResult:
        """Decision 4: Strictly only assigned_owner may close S13 -> S14 after explicit final verification."""
        stamp = self._stamp()
        vnote = (verification_note or "").strip() or "Final verification passed"
        return self.transition(
            case_id,
            CallState.CLOSED,
            reason=vnote,
            actor_id=actor_id,
            actor_role=actor_role,
            event_source="dashboard",
            verified=bool(verified),
            expected_version=expected_version,
            updates={"verification_note": vnote[:500], "verified_by": actor_id, "verified_at": stamp},
        )

    def reopen_case(
        self,
        case_id: str,
        *,
        actor_id: str,
        actor_role: str,
        reopen_reason: str,
        expected_version: int | None = None,
    ) -> TransitionResult:
        """Decision 5: S13 -> S12 keeping same case ID and entire history, with mandatory reason."""
        note = (reopen_reason or "").strip()
        return self.transition(
            case_id,
            CallState.AWAITING_HUMAN,
            reason=note,
            actor_id=actor_id,
            actor_role=actor_role,
            event_source="dashboard",
            expected_version=expected_version,
            updates={"reopen_reason": note[:500]},
        )

    def close_unresolved(
        self,
        case_id: str,
        *,
        actor_id: str,
        actor_role: str,
        reason: str,
    ) -> TransitionResult:
        """Allow Operations to close an S09 Fallback Sent case with documented reason."""
        return self.transition(
            case_id,
            CallState.CLOSED,
            reason=(reason or "").strip(),
            actor_id=actor_id,
            actor_role=actor_role,
            event_source="dashboard",
        )

    def create_callback_case(
        self,
        *,
        parent_case_id: str,
        farmer_id: str,
        source_date: str,
        due_at: str,
        reason: str = "farmer_requested_callback",
        actor_id: str = "system",
    ) -> str:
        """Decision 6: Create a separate linked S01 Scheduled callback record preserving relationship."""
        cid = callback_case_id(farmer_id, due_at)
        self.ensure_case(
            cid,
            source_table="dash_callbacks",
            farmer_id=farmer_id,
            call_date=due_at[:10],
            parent_case_id=parent_case_id,
            record_kind="callback",
            initial_state=CallState.SCHEDULED,
            reason=reason,
            actor_id=actor_id,
            actor_role="system",
            event_source="callback_scheduler",
            correlation_id=parent_case_id,
            pending_callback_at=due_at,
        )
        return cid

    def cancel_callback(
        self,
        case_id: str,
        *,
        actor_id: str,
        actor_role: str,
        reason: str,
    ) -> TransitionResult:
        """Decision 7: Cancel ONLY the scheduled callback (S01 -> S14), preserving original call & outcome."""
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise InvalidTransitionError("Cancellation reason is required.")
        with self.lock:
            row = self.db.execute(
                "SELECT record_kind, farmer_id, pending_callback_at FROM call_cases WHERE case_id=?",
                (case_id,),
            ).fetchone()
            if not row:
                raise KeyError(case_id)
            if row[0] != "callback":
                raise InvalidTransitionError("Only scheduled callback records may be cancelled via callback cancellation.")
            farmer_id, due_at = row[1], row[2] or ""
        stamp = self._stamp()

        def _mark_cb():
            if due_at and _table_exists(self.db, "dash_callbacks"):
                self.db.execute(
                    "UPDATE dash_callbacks SET status='cancelled', note=?, call_state=?, updated_at=? "
                    "WHERE farmer_id=? AND due_at=?",
                    (f"cancelled by {actor_id}: {clean_reason}"[:200], CallState.CLOSED.value, stamp, farmer_id, due_at),
                )

        return self.transition(
            case_id,
            CallState.CLOSED,
            reason=f"callback_cancelled: {clean_reason}",
            actor_id=actor_id,
            actor_role=actor_role,
            event_source="callback_cancellation",
            updates={"cancelled_reason": clean_reason[:300], "cancelled_by": actor_id, "cancelled_at": stamp},
            on_commit_in_tx=_mark_cb,
        )

    # -- Stop-call suspension & approval (Decisions 8 & 11) ----------------------------------------------------------
    def register_stop_request(self, farmer_id: str, case_id: str, *, requested_by: str = "farmer") -> str:
        """Decision 11: Immediately suspend automated calls & pending callbacks while Operations approval is pending."""
        stamp = self._stamp()
        with self.lock:
            existing = self.db.execute(
                "SELECT request_id, status FROM stop_call_requests WHERE farmer_id=? AND status IN ('pending_approval', 'approved')",
                (farmer_id,),
            ).fetchone()
            if existing:
                req_id = existing[0]
            else:
                req_id = "STOP-" + uuid.uuid4().hex[:12].upper()
                self.db.execute(
                    "INSERT INTO stop_call_requests("
                    "request_id, farmer_id, case_id, status, requested_at, requested_by, suspended_at"
                    ") VALUES(?,?,?,?,?,?,?)",
                    (req_id, farmer_id, case_id, "pending_approval", stamp, requested_by, stamp),
                )
            if _table_exists(self.db, "dash_paused"):
                self.db.execute("INSERT OR IGNORE INTO dash_paused(farmer_id, since) VALUES(?,?)", (farmer_id, stamp))
            if _table_exists(self.db, "dash_retries"):
                self.db.execute(
                    "UPDATE dash_retries SET status='suppressed', note='suspended pending stop-call approval' "
                    "WHERE farmer_id=? AND status='pending'",
                    (farmer_id,),
                )
            pending_cbs = []
            if _table_exists(self.db, "dash_callbacks"):
                pending_cbs = self.db.execute(
                    "SELECT due_at FROM dash_callbacks WHERE farmer_id=? AND status='pending'", (farmer_id,)
                ).fetchall()
                self.db.execute(
                    "UPDATE dash_callbacks SET status='cancelled', call_state='S14', note='suspended on stop-call request', updated_at=? "
                    "WHERE farmer_id=? AND status='pending'",
                    (stamp, farmer_id),
                )
            self.db.commit()
        for (due_at,) in pending_cbs:
            cb_id = callback_case_id(farmer_id, due_at)
            try:
                cur_row = self.db.execute("SELECT call_state FROM call_cases WHERE case_id=?", (cb_id,)).fetchone()
                if cur_row and cur_row[0] == CallState.SCHEDULED.value:
                    self.transition(
                        cb_id,
                        CallState.CLOSED,
                        reason="stop_suppressed: suspended on farmer stop-call request",
                        actor_id="system",
                        actor_role="system",
                        event_source="stop_suspension",
                        updates={"cancelled_reason": "stop-call request received", "cancelled_by": "system", "cancelled_at": stamp},
                    )
            except Exception:
                pass
        return req_id

    def approve_stop_request(
        self,
        farmer_id: str,
        *,
        actor_id: str,
        actor_role: str,
        approval_note: str = "",
        case_id: str = "",
    ) -> dict:
        """Decision 8: Operations approval applies permanent call suppression and records audit trail."""
        if (actor_role or "").strip().lower() not in ("ops_manager", "operator"):
            raise UnauthorizedTransitionError("Only Operations may approve permanent stop-call suppression.")
        stamp = self._stamp()
        note = (approval_note or "").strip() or "Approved permanent call suppression"
        with self.lock:
            row = self.db.execute(
                "SELECT request_id, case_id, status FROM stop_call_requests "
                "WHERE farmer_id=? AND (?='' OR case_id=?) AND status IN ('pending_approval', 'approved') "
                "ORDER BY requested_at DESC LIMIT 1",
                (farmer_id, case_id, case_id),
            ).fetchone()
            if not row:
                raise KeyError(f"No pending stop-call request for farmer {farmer_id}")
            req_id, linked_case_id, status = row
            if status == "pending_approval":
                self.db.execute(
                    "UPDATE stop_call_requests SET status='approved', approved_by=?, approved_at=?, approval_note=? "
                    "WHERE request_id=?",
                    (actor_id, stamp, note[:300], req_id),
                )
            if _table_exists(self.db, "dash_paused"):
                self.db.execute("INSERT OR IGNORE INTO dash_paused(farmer_id, since) VALUES(?,?)", (farmer_id, stamp))
            if _table_exists(self.db, "dash_farmers"):
                self.db.execute("UPDATE dash_farmers SET consent=0 WHERE farmer_id=?", (farmer_id,))
            self.db.commit()
        return {
            "request_id": req_id,
            "farmer_id": farmer_id,
            "case_id": linked_case_id,
            "status": "approved",
            "approved_by": actor_id,
            "approved_at": stamp,
            "approval_note": note,
        }

    def resume_calls(
        self,
        farmer_id: str,
        *,
        actor_id: str,
        actor_role: str,
        reason: str,
    ) -> dict:
        """Decision 11: Documented authorized resume required to lift stop-call suspension."""
        if (actor_role or "").strip().lower() != "ops_manager":
            raise UnauthorizedTransitionError("Only Operations managers may lift call suspension.")
        clean_reason = (reason or "").strip()
        if not clean_reason:
            raise InvalidTransitionError("A documented reason is required to resume calls.")
        stamp = self._stamp()
        with self.lock:
            self.db.execute(
                "UPDATE stop_call_requests SET status='resumed', resumed_by=?, resumed_at=?, resume_reason=? "
                "WHERE farmer_id=? AND status IN ('pending_approval', 'approved')",
                (actor_id, stamp, clean_reason[:300], farmer_id),
            )
            if _table_exists(self.db, "dash_paused"):
                self.db.execute("DELETE FROM dash_paused WHERE farmer_id=?", (farmer_id,))
            self.db.commit()
        return {"farmer_id": farmer_id, "status": "resumed", "resumed_by": actor_id, "resumed_at": stamp, "reason": clean_reason}

    def is_suspended(self, farmer_id: str) -> bool:
        with self.lock:
            try:
                if _table_exists(self.db, "stop_call_requests"):
                    r = self.db.execute(
                        "SELECT 1 FROM stop_call_requests WHERE farmer_id=? AND status IN ('pending_approval', 'approved')",
                        (farmer_id,),
                    ).fetchone()
                    if r is not None:
                        return True
                if _table_exists(self.db, "dash_paused"):
                    return self.db.execute("SELECT 1 FROM dash_paused WHERE farmer_id=?", (farmer_id,)).fetchone() is not None
            except OperationalError:
                pass
        return False

    # -- read / query helpers ----------------------------------------------------------------------------------------
    def _case_from_row(self, r) -> dict:
        st = parse_call_state(r[6])
        return {
            "case_id": r[0],
            "source_table": r[1],
            "farmer_id": r[2],
            "call_date": r[3],
            "parent_case_id": r[4],
            "record_kind": r[5],
            "call_state": st.value,
            "call_state_label": st.label,
            "call_state_display": st.display,
            "version": r[7],
            "assigned_owner": r[8] or "",
            "assigned_role": r[9] or "",
            "assignment_reason": r[10] or "",
            "assigned_at": r[11] or "",
            "escalation_reason": r[12] or "",
            "fallback_status": r[13] or "",
            "fallback_channel": r[14] or "",
            "fallback_error": r[15] or "",
            "resolution_note": r[16] or "",
            "resolved_by": r[17] or "",
            "resolved_at": r[18] or "",
            "verification_note": r[19] or "",
            "verified_by": r[20] or "",
            "verified_at": r[21] or "",
            "reopen_reason": r[22] or "",
            "cancelled_reason": r[23] or "",
            "cancelled_by": r[24] or "",
            "cancelled_at": r[25] or "",
            "pending_retry_at": r[26] or "",
            "pending_callback_at": r[27] or "",
            "last_event_id": r[28] or "",
            "last_event_ts": r[29] or "",
            "last_attempt_no": r[30] or 0,
            "migration_flag": r[31] or "",
            "created_at": r[32] or "",
            "updated_at": r[33] or "",
        }

    _CASE_COLS = (
        "case_id, source_table, farmer_id, call_date, parent_case_id, record_kind, "
        "call_state, version, assigned_owner, assigned_role, assignment_reason, assigned_at, "
        "escalation_reason, fallback_status, fallback_channel, fallback_error, "
        "resolution_note, resolved_by, resolved_at, verification_note, verified_by, verified_at, "
        "reopen_reason, cancelled_reason, cancelled_by, cancelled_at, pending_retry_at, pending_callback_at, "
        "last_event_id, last_event_ts, last_attempt_no, migration_flag, created_at, updated_at"
    )

    def _advisory_escalation_map(self, case_id: str | None = None) -> dict[str, list[dict]]:
        if not _table_exists(self.db, "advisory_escalations"):
            return {}
        cols = (
            "escalation_id", "case_id", "event_id", "decision_id", "idempotency_key",
            "guardrail_decision", "rule_ids", "reason", "farmer_question", "call_id",
            "transcript_ref", "farmer_id", "field_id", "farm_context",
            "assigned_owner", "assigned_role", "alert_sent", "email_status", "post_call_audit", "created_at",
        )
        sql = f"SELECT {', '.join(cols)} FROM advisory_escalations"
        params: tuple = ()
        if case_id is not None:
            sql += " WHERE case_id=?"
            params = (case_id,)
        sql += " ORDER BY escalation_id ASC"
        out: dict[str, list[dict]] = {}
        for row in self.db.execute(sql, params).fetchall():
            item = dict(zip(cols, row))
            item["alert_sent"] = bool(item["alert_sent"])
            item["post_call_audit"] = bool(item["post_call_audit"])
            for jkey in ("rule_ids", "farm_context"):
                try:
                    item[jkey] = json.loads(item[jkey] or ("[]" if jkey == "rule_ids" else "{}"))
                except (ValueError, TypeError):
                    item[jkey] = [] if jkey == "rule_ids" else {}
            out.setdefault(item["case_id"], []).append(item)
        return out

    def get_case(self, case_id: str) -> dict | None:
        with self.lock:
            row = self.db.execute(f"SELECT {self._CASE_COLS} FROM call_cases WHERE case_id=?", (case_id,)).fetchone()
            if not row:
                return None
            case = self._case_from_row(row)
            linked = [
                self._case_from_row(r)
                for r in self.db.execute(
                    f"SELECT {self._CASE_COLS} FROM call_cases WHERE parent_case_id=? ORDER BY created_at DESC",
                    (case_id,),
                ).fetchall()
            ]
            sr = None
            if _table_exists(self.db, "stop_call_requests"):
                sr = self.db.execute(
                    "SELECT request_id, status, requested_at, requested_by, suspended_at, approved_by, approved_at, approval_note "
                    "FROM stop_call_requests WHERE case_id=? ORDER BY requested_at DESC LIMIT 1",
                    (case_id,),
                ).fetchone()
            esc_items = self._advisory_escalation_map(case_id).get(case_id, [])
        case["history"] = self.history(case_id)
        case["assignment_history"] = self.assignment_history(case_id)
        case["linked_callbacks"] = linked
        case["advisory_escalations"] = esc_items
        if esc_items:
            case["escalation_detail"] = esc_items[-1]
        if sr:
            case["stop_request"] = dict(
                zip(
                    ("request_id", "status", "requested_at", "requested_by", "suspended_at", "approved_by", "approved_at", "approval_note"),
                    sr,
                )
            )
        return case

    def history(self, case_id: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT history_id, case_id, record_status, previous_state, new_state, requested_state, "
                "transition_at, reason, actor_id, actor_role, event_source, provider_event_id, correlation_id "
                "FROM call_state_history WHERE case_id=? ORDER BY rowid ASC",
                (case_id,),
            ).fetchall()
        out = []
        for r in rows:
            prev_s = parse_call_state(r[3]) if r[3] else None
            new_s = parse_call_state(r[4]) if r[4] else None
            req_s = parse_call_state(r[5]) if r[5] else None
            out.append(
                {
                    "history_id": r[0],
                    "case_id": r[1],
                    "record_status": r[2],
                    "previous_state": prev_s.value if prev_s else None,
                    "previous_state_display": prev_s.display if prev_s else None,
                    "new_state": new_s.value if new_s else None,
                    "new_state_display": new_s.display if new_s else None,
                    "requested_state": req_s.value if req_s else None,
                    "transition_at": r[6],
                    "reason": r[7],
                    "actor_id": r[8],
                    "actor_role": r[9],
                    "event_source": r[10],
                    "provider_event_id": r[11],
                    "correlation_id": r[12],
                }
            )
        return out

    def assignment_history(self, case_id: str) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT id, case_id, previous_owner, new_owner, new_role, reason, changed_by, changed_at "
                "FROM case_assignment_history WHERE case_id=? ORDER BY id ASC",
                (case_id,),
            ).fetchall()
        keys = ("id", "case_id", "previous_owner", "new_owner", "new_role", "reason", "changed_by", "changed_at")
        return [dict(zip(keys, r)) for r in rows]

    def list_cases(
        self,
        *,
        states: list[str] | None = None,
        owner: str | None = None,
        unassigned_only: bool = False,
        farmer_id: str | None = None,
        queue: str | None = None,
    ) -> list[dict]:
        """List call_cases with optional filtering by state, owner, unassigned, or unresolved/awaiting queues."""
        clauses, params = [], []
        if queue == "unresolved":
            clauses.append("call_state IN ('S05','S07','S08','S09')")
        elif queue == "awaiting_human":
            clauses.append("call_state IN ('S10','S11','S12','S13')")
        elif queue == "actionable":
            clauses.append("call_state IN ('S05','S07','S08','S09','S10','S11','S12','S13')")
        if states:
            parsed = [parse_call_state(s).value for s in states]
            clauses.append(f"call_state IN ({','.join('?' * len(parsed))})")
            params.extend(parsed)
        if unassigned_only:
            clauses.append("assigned_owner = ''")
        elif owner is not None:
            clauses.append("assigned_owner = ?")
            params.append(owner.strip())
        if farmer_id:
            clauses.append("farmer_id = ?")
            params.append(farmer_id.strip())
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        outcomes_map: dict[str, str | None] = {}
        stop_map: dict[str, str] = {}
        farmer_names: dict[str, str] = {}
        with self.lock:
            rows = self.db.execute(
                f"SELECT {self._CASE_COLS} FROM call_cases{where} ORDER BY updated_at DESC, case_id ASC",
                tuple(params),
            ).fetchall()
            cases = [self._case_from_row(r) for r in rows]
            if not cases:
                return cases
            if _table_exists(self.db, "dash_results"):
                for fid, day, oc in self.db.execute("SELECT farmer_id, call_date, outcome FROM dash_results").fetchall():
                    outcomes_map[f"{fid}-{day}"] = oc
            if _table_exists(self.db, "visit_calls"):
                for eid, oc in self.db.execute("SELECT event_id, outcome FROM visit_calls").fetchall():
                    outcomes_map[eid] = oc
            if _table_exists(self.db, "stop_call_requests"):
                for cid, st in self.db.execute("SELECT case_id, status FROM stop_call_requests").fetchall():
                    stop_map[cid] = st
            if _table_exists(self.db, "dash_farmers"):
                try:
                    for fid, name in self.db.execute("SELECT farmer_id, name FROM dash_farmers").fetchall():
                        farmer_names.setdefault(fid, name or f"Farmer {fid}")
                except OperationalError:
                    pass
            esc_map = self._advisory_escalation_map()
        if self.farm_reader is not None:
            try:
                for row in (self.farm_reader.summaries() or ()):
                    fid = str(row.get("farmer_id") or "")
                    if fid and fid not in farmer_names:
                        farmer_names[fid] = str(row.get("name") or row.get("farmer_name") or f"Farmer {fid}")
            except Exception:
                pass
        for c in cases:
            c["outcome"] = outcomes_map.get(c["case_id"]) or ""
            c["farmer_name"] = farmer_names.get(c["farmer_id"], f"Farmer {c['farmer_id']}")
            c["stop_request_status"] = stop_map.get(c["case_id"], "")
            esc_items = esc_map.get(c["case_id"], [])
            if esc_items:
                c["advisory_escalations"] = esc_items
                c["escalation_detail"] = esc_items[-1]
        return cases


# ---- Historical migration (Decision 15) ------------------------------------------------------------------------------
def migrate_call_states(conn, now: datetime | None = None) -> dict:
    """Populate ACK-76 call_cases and initial 'migrated' history from pre-existing records.

    Preserves existing ACK-75 outcomes, retry/callback records, and does not fabricate intermediate transitions.
    Safe to rerun idempotently. Returns counts + any ambiguous records flagged for review.
    """
    migrate_call_outcomes(conn)
    ensure_call_state_schema(conn)
    stamp = (now or datetime.now(IST)).isoformat(timespec="seconds")
    migrated = 0
    ambiguous: list[dict] = []

    existing_cases = {r[0] for r in conn.execute("SELECT case_id FROM call_cases").fetchall()}

    retries_by_key: dict[tuple[str, str], list[tuple]] = {}
    if _table_exists(conn, "dash_retries"):
        for fid, day, ano, due_at, st, note in conn.execute(
            "SELECT farmer_id, call_date, attempt_no, due_at, status, note FROM dash_retries ORDER BY attempt_no"
        ).fetchall():
            retries_by_key.setdefault((fid, day), []).append((ano, due_at, st, note))

    live_by_key: dict[tuple[str, str], tuple] = {}
    if _table_exists(conn, "dash_live"):
        for fid, day, kind, ano, st, since in conn.execute(
            "SELECT farmer_id, call_date, kind, attempt_no, state, since FROM dash_live WHERE kind <> 'test'"
        ).fetchall():
            live_by_key[(fid, day)] = (kind, ano, st, since)

    callbacks_by_source: dict[tuple[str, str], list[tuple]] = {}
    if _table_exists(conn, "dash_callbacks"):
        for fid, due_at, src, st, note, aid, und, req_txt, updated in conn.execute(
            "SELECT farmer_id, due_at, source_date, status, note, attempt_id, understood_weather, requested_text, updated_at "
            "FROM dash_callbacks"
        ).fetchall():
            callbacks_by_source.setdefault((fid, src), []).append((due_at, st, note, aid, und, req_txt, updated))

    messages_by_key: dict[tuple[str, str, str], tuple] = {}
    if _table_exists(conn, "dash_messages"):
        for fid, day, kind, channel, st, note in conn.execute(
            "SELECT farmer_id, call_date, kind, channel, status, note FROM dash_messages"
        ).fetchall():
            messages_by_key[(fid, day, kind)] = (channel, st, note)

    stops_set: set[tuple[str, str]] = set()
    if _table_exists(conn, "dash_stops"):
        stops_set = {(r[0], r[1]) for r in conn.execute("SELECT farmer_id, call_date FROM dash_stops").fetchall()}

    store = CallStateStore(conn, lock=type("_NoLock", (), {"__enter__": lambda s: None, "__exit__": lambda s, *a: None})())

    def _insert_migrated(
        *,
        case_id: str,
        source_table: str,
        farmer_id: str,
        call_date: str,
        parent_case_id: str | None,
        record_kind: str,
        state: CallState,
        reason: str,
        ts: str,
        pending_retry_at: str = "",
        pending_callback_at: str = "",
        assigned_owner: str = "",
        assigned_role: str = "",
        assignment_reason: str = "",
        escalation_reason: str = "",
        fallback_status: str = "",
        fallback_channel: str = "",
        fallback_error: str = "",
        migration_flag: str = "",
    ) -> None:
        nonlocal migrated
        if case_id in existing_cases:
            return
        use_ts = (ts or "").strip() or stamp
        hid = f"MIG-{uuid.uuid4().hex[:20]}"
        conn.execute(
            "INSERT INTO call_cases("
            "case_id, source_table, farmer_id, call_date, parent_case_id, record_kind, call_state, version, "
            "assigned_owner, assigned_role, assignment_reason, assigned_at, escalation_reason, "
            "fallback_status, fallback_channel, fallback_error, pending_retry_at, pending_callback_at, "
            "migration_flag, created_at, updated_at"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                case_id, source_table, farmer_id, call_date, parent_case_id, record_kind, state.value, 1,
                assigned_owner, assigned_role, assignment_reason, use_ts if assigned_owner or assignment_reason else "",
                escalation_reason, fallback_status, fallback_channel, fallback_error,
                pending_retry_at, pending_callback_at, migration_flag, use_ts, use_ts,
            ),
        )
        store._sync_backing_state(case_id, source_table, farmer_id, call_date, state.value, pending_callback_at)
        store._insert_history_row(
            history_id=hid,
            case_id=case_id,
            record_status="migrated",
            previous_state=None,
            new_state=state.value,
            requested_state=state.value,
            transition_at=use_ts,
            reason=reason,
            actor_id="migration",
            actor_role="system",
            event_source="historical_migration",
            provider_event_id="",
            correlation_id=case_id,
        )
        existing_cases.add(case_id)
        migrated += 1
        if migration_flag == "ambiguous":
            ambiguous.append({"case_id": case_id, "source_table": source_table, "assigned_state": state.value, "reason": reason})

    # 1. Active dash_live rows that do not yet have a dash_results row
    dash_keys: set[tuple[str, str]] = set()
    if _table_exists(conn, "dash_results"):
        for (fid, day, st, note, attempt_id, cb_txt, und, stop, updated, oc) in conn.execute(
            "SELECT farmer_id, call_date, status, note, attempt_id, callback_time, understood_weather, "
            "stop_calls_requested, updated_at, outcome FROM dash_results"
        ).fetchall():
            dash_keys.add((fid, day))
            case_id = f"{fid}-{day}"
            st_norm = (st or "").strip().lower()
            und_norm = (und or "").strip().lower()
            stop_norm = (stop or "").strip().lower()
            retries = retries_by_key.get((fid, day), [])
            pending_rt = next((r for r in retries if r[2] == "pending"), None)
            calling_rt = next((r for r in retries if r[2] == "calling"), None)
            live = live_by_key.get((fid, day))
            cbs = callbacks_by_source.get((fid, day), [])
            msg = messages_by_key.get((fid, day, "missed"))

            mflag = ""
            mreason = f"historical_migration from dash_results status={st_norm or 'empty'} outcome={oc or 'NULL'}"
            owner, role, a_reason, esc_reason = "", "", "", ""
            fb_status, fb_chan, fb_err, p_retry = "", "", "", ""

            if live:
                lkind, _, lstate, _ = live
                if lstate == "calling":
                    state = CallState.CALLING
                elif lstate == "reading":
                    state = CallState.CONNECTED
                elif lkind == "retry":
                    state = CallState.RETRY_SCHEDULED
                else:
                    state = CallState.SCHEDULED
            elif (
                (st_norm in ("no_answer", "busy", "failed", "error") and oc == CallOutcome.COMPLETED.value)
                or (st_norm == "answered" and oc is None and not und_norm and not cbs and stop_norm != "yes")
            ):
                state = CallState.AWAITING_HUMAN
                mflag = "ambiguous"
                mreason = f"historical_migration: contradictory/ambiguous dash_results status={st!r} outcome={oc!r}"
                owner, role, a_reason = store.resolve_auto_owner(fid, escalation_kind="ops")
            elif calling_rt:
                state = CallState.NETWORK_INTERRUPTED
                mreason = "historical_migration: stale retry left in calling state"
            elif pending_rt:
                state = CallState.RETRY_SCHEDULED
                p_retry = pending_rt[1] or ""
            elif oc == CallOutcome.HUMAN_ESCALATION.value or stop_norm == "yes" or (fid, day) in stops_set:
                state = CallState.AWAITING_HUMAN
                esc_reason = "Farmer requested to stop calls"
                owner, role, a_reason = store.resolve_auto_owner(fid, escalation_kind="ops")
                if not conn.execute("SELECT 1 FROM stop_call_requests WHERE case_id=?", (case_id,)).fetchone():
                    conn.execute(
                        "INSERT INTO stop_call_requests(request_id, farmer_id, case_id, status, requested_at, requested_by, suspended_at) "
                        "VALUES(?,?,?,?,?,?,?)",
                        ("STOP-MIG-" + uuid.uuid4().hex[:10].upper(), fid, case_id, "pending_approval", updated or stamp, "farmer", updated or stamp),
                    )
            elif oc in (CallOutcome.COMPLETED.value, CallOutcome.FOLLOW_UP_REQUIRED.value):
                state = CallState.COMPLETED
            elif st_norm == "skipped":
                state = CallState.CLOSED
            elif st_norm in ("failed", "error"):
                state = CallState.PROCESSING_FAILED
            elif st_norm in ("no_answer", "busy") or (st_norm == "answered" and und_norm in ("no_response", "no", "unclear", "")):
                if msg and msg[1] == "sent":
                    state = CallState.FALLBACK_SENT
                    fb_status, fb_chan = "sent", msg[0] or "email"
                elif msg and msg[1] in ("failed", "skipped"):
                    state = CallState.AWAITING_HUMAN
                    fb_status, fb_chan, fb_err = msg[1], msg[0] or "email", msg[2] or msg[1]
                    owner, role, a_reason = store.resolve_auto_owner(fid, escalation_kind="ops")
                    esc_reason = f"Fallback {msg[1]}: {fb_err}"
                else:
                    state = CallState.NO_ANSWER
            else:
                state = CallState.AWAITING_HUMAN
                mflag = "ambiguous"
                mreason = f"historical_migration: ambiguous dash_results status={st!r} outcome={oc!r}"
                owner, role, a_reason = store.resolve_auto_owner(fid, escalation_kind="ops")

            _insert_migrated(
                case_id=case_id,
                source_table="dash_results",
                farmer_id=fid,
                call_date=day,
                parent_case_id=None,
                record_kind="weather",
                state=state,
                reason=mreason,
                ts=updated or stamp,
                pending_retry_at=p_retry,
                assigned_owner=owner,
                assigned_role=role,
                assignment_reason=a_reason,
                escalation_reason=esc_reason,
                fallback_status=fb_status,
                fallback_channel=fb_chan,
                fallback_error=fb_err,
                migration_flag=mflag,
            )

            # Separate linked callback records
            for due_at, cb_st, cb_note, cb_aid, cb_und, cb_req, cb_upd in cbs:
                cb_id = callback_case_id(fid, due_at)
                cb_norm = (cb_st or "").strip().lower()
                cb_day = due_at[:10]
                cb_msg = messages_by_key.get((fid, cb_day, "callback_missed"))
                cb_flag, cb_fb_st, cb_fb_ch, cb_fb_err = "", "", "", ""
                cb_owner, cb_role, cb_ar = "", "", ""
                if cb_norm == "pending":
                    cb_state = CallState.SCHEDULED
                elif cb_norm == "calling":
                    cb_state = CallState.NETWORK_INTERRUPTED
                elif cb_norm == "answered":
                    cb_state = CallState.COMPLETED
                elif cb_norm in ("skipped", "cancelled"):
                    cb_state = CallState.CLOSED
                elif cb_norm == "missed" or cb_norm in ("no_answer", "busy"):
                    if cb_msg and cb_msg[1] == "sent":
                        cb_state = CallState.FALLBACK_SENT
                        cb_fb_st, cb_fb_ch = "sent", cb_msg[0] or "email"
                    elif cb_msg and cb_msg[1] in ("failed", "skipped"):
                        cb_state = CallState.AWAITING_HUMAN
                        cb_fb_st, cb_fb_ch, cb_fb_err = cb_msg[1], cb_msg[0] or "email", cb_msg[2] or cb_msg[1]
                        cb_owner, cb_role, cb_ar = store.resolve_auto_owner(fid, escalation_kind="ops")
                    else:
                        cb_state = CallState.NO_ANSWER
                elif cb_norm in ("failed", "error"):
                    cb_state = CallState.PROCESSING_FAILED
                else:
                    cb_state = CallState.AWAITING_HUMAN
                    cb_flag = "ambiguous"
                    cb_owner, cb_role, cb_ar = store.resolve_auto_owner(fid, escalation_kind="ops")
                _insert_migrated(
                    case_id=cb_id,
                    source_table="dash_callbacks",
                    farmer_id=fid,
                    call_date=cb_day,
                    parent_case_id=case_id,
                    record_kind="callback",
                    state=cb_state,
                    reason=f"historical_migration from dash_callbacks status={cb_norm or 'empty'}",
                    ts=cb_upd or updated or stamp,
                    pending_callback_at=due_at,
                    assigned_owner=cb_owner,
                    assigned_role=cb_role,
                    assignment_reason=cb_ar,
                    fallback_status=cb_fb_st,
                    fallback_channel=cb_fb_ch,
                    fallback_error=cb_fb_err,
                    migration_flag=cb_flag,
                )

    # Live-only entries (in queue or calling right now with no dash_results yet)
    for (fid, day), (lkind, _, lstate, lsince) in live_by_key.items():
        if (fid, day) in dash_keys:
            continue
        state = CallState.CALLING if lstate == "calling" else (CallState.CONNECTED if lstate == "reading" else CallState.SCHEDULED)
        _insert_migrated(
            case_id=f"{fid}-{day}",
            source_table="dash_results",
            farmer_id=fid,
            call_date=day,
            parent_case_id=None,
            record_kind="weather",
            state=state,
            reason=f"historical_migration from live dash_live state={lstate}",
            ts=lsince or stamp,
        )

    # Orphan callbacks whose source_date has no dash_results row
    for (fid, src), cbs in callbacks_by_source.items():
        if (fid, src) in dash_keys:
            continue
        for due_at, cb_st, cb_note, cb_aid, cb_und, cb_req, cb_upd in cbs:
            cb_norm = (cb_st or "").strip().lower()
            cb_state = (
                CallState.SCHEDULED if cb_norm == "pending"
                else CallState.COMPLETED if cb_norm == "answered"
                else CallState.CLOSED if cb_norm in ("skipped", "cancelled")
                else CallState.NO_ANSWER if cb_norm in ("no_answer", "busy", "missed")
                else CallState.PROCESSING_FAILED
            )
            _insert_migrated(
                case_id=callback_case_id(fid, due_at),
                source_table="dash_callbacks",
                farmer_id=fid,
                call_date=due_at[:10],
                parent_case_id=f"{fid}-{src}",
                record_kind="callback",
                state=cb_state,
                reason=f"historical_migration orphan callback status={cb_norm}",
                ts=cb_upd or stamp,
                pending_callback_at=due_at,
            )

    # 2. Visit / advisory calls
    if _table_exists(conn, "visit_calls"):
        vcols = table_columns(conn, "visit_calls")
        sel = [
            "event_id",
            "received_at" if "received_at" in vcols else ("created_at" if "created_at" in vcols else "''"),
            "event_type" if "event_type" in vcols else "''",
            "farmer_id",
            "agronomist" if "agronomist" in vcols else "''",
            "status",
            "outcome" if "outcome" in vcols else "NULL",
            "acknowledged" if "acknowledged" in vcols else "''",
            "farmer_issue" if "farmer_issue" in vcols else "''",
            "callback_time" if "callback_time" in vcols else "''",
            "updated_at" if "updated_at" in vcols else "''",
        ]
        for eid, rcv, etype, fid, agro, st, oc, ack, issue, cb_txt, upd in conn.execute(
            f"SELECT {', '.join(sel)} FROM visit_calls"
        ).fetchall():
            st_norm = (st or "").strip().lower()
            mflag = ""
            owner, role, a_reason, esc_reason = "", "", "", ""
            mreason = f"historical_migration from visit_calls status={st_norm or 'empty'} outcome={oc or 'NULL'}"
            if st_norm == "received":
                state = CallState.SCHEDULED
            elif st_norm == "calling":
                state = CallState.CALLING
            elif st_norm == "skipped":
                state = CallState.CLOSED
            elif st_norm in ("no_answer", "busy"):
                state = CallState.NO_ANSWER
            elif st_norm == "failed":
                state = CallState.PROCESSING_FAILED
            elif st_norm == "completed":
                if oc == CallOutcome.HUMAN_ESCALATION.value or (issue or "").strip():
                    state = CallState.AWAITING_HUMAN
                    esc_reason = (issue or "Visit escalation").strip()
                    owner, role, a_reason = store.resolve_auto_owner(fid, escalation_kind="agronomy", agronomist_hint=agro or "")
                elif oc in (CallOutcome.COMPLETED.value, CallOutcome.FOLLOW_UP_REQUIRED.value):
                    state = CallState.COMPLETED
                elif oc == CallOutcome.UNRESOLVED.value:
                    state = CallState.AWAITING_HUMAN
                    mflag = "ambiguous"
                    mreason = "historical_migration: visit completed without confirmation/callback/escalation evidence"
                    owner, role, a_reason = store.resolve_auto_owner(fid, escalation_kind="agronomy", agronomist_hint=agro or "")
                else:
                    state = CallState.AWAITING_HUMAN
                    mflag = "ambiguous"
                    mreason = f"historical_migration: ambiguous visit outcome={oc!r}"
                    owner, role, a_reason = store.resolve_auto_owner(fid, escalation_kind="agronomy", agronomist_hint=agro or "")
            else:
                state = CallState.AWAITING_HUMAN
                mflag = "ambiguous"
                mreason = f"historical_migration: unrecognized visit status={st!r}"
                owner, role, a_reason = store.resolve_auto_owner(fid, escalation_kind="ops")

            _insert_migrated(
                case_id=eid,
                source_table="visit_calls",
                farmer_id=fid or "",
                call_date=(rcv or "")[:10],
                parent_case_id=None,
                record_kind=etype or "visit",
                state=state,
                reason=mreason,
                ts=upd or rcv or stamp,
                pending_callback_at=cb_txt or "",
                assigned_owner=owner,
                assigned_role=role,
                assignment_reason=a_reason,
                escalation_reason=esc_reason,
                migration_flag=mflag,
            )

    conn.commit()
    return {"migrated": migrated, "ambiguous": ambiguous, "ambiguous_count": len(ambiguous)}
