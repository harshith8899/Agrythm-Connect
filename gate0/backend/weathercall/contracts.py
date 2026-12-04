"""The four contracts between Gate Zero and the rest of the platform (Trust AI in the final product).

These are the "wires". Their shape is fixed here; what sits behind them can change.
  1. CallRequest      - ask for one weather call to one farmer for one day
  2. FarmerContext    - approved, consented farmer data needed to place the call
  3. CallAttempt      - one write per dial attempt, plus the final result
  4. CallStatusView   - read-only operational view for the monitoring page
Keep this file free of provider names and database details.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class Language(str, Enum):
    HI = "hi"
    EN = "en"
    KN = "kn"
    TE = "te"


class AttemptStatus(str, Enum):
    ANSWERED = "answered"
    NO_ANSWER = "no_answer"   # rang, nobody picked up
    BUSY = "busy"
    FAILED = "failed"         # provider or network error


class FinalResult(str, Enum):
    ANSWERED = "answered"
    UNANSWERED = "unanswered"  # all attempts used, never picked up
    FAILED = "failed"          # last attempt ended in an error
    SKIPPED = "skipped"        # never dialled (see skip_reason)


class SkipReason(str, Enum):
    NO_CONSENT = "no_consent"
    INACTIVE = "inactive"
    ALREADY_CALLED = "already_called_today"
    NO_WEATHER = "weather_unavailable"
    NO_PHONE = "no_phone"


class CallOutcome(str, Enum):
    """Exactly one outcome per finished conversation, separate from call/attempt status."""
    COMPLETED = "Completed"
    FOLLOW_UP_REQUIRED = "Follow-up Required"
    HUMAN_ESCALATION = "Human Escalation"
    UNRESOLVED = "Unresolved"


def parse_call_outcome(value: CallOutcome | str) -> CallOutcome:
    """Validate and return one CallOutcome; rejects empty, unknown, or multiple outcomes."""
    if isinstance(value, CallOutcome):
        return value
    if not isinstance(value, str):
        raise ValueError(f"Invalid call outcome: {value!r}")
    cleaned = value.strip()
    try:
        return CallOutcome(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid call outcome: {value!r}") from exc


class CallState(str, Enum):
    """ACK-76 14-state lifecycle tracking, strictly separate from CallOutcome and AttemptStatus."""
    SCHEDULED = "S01"
    CALLING = "S02"
    CONNECTED = "S03"
    COMPLETED = "S04"
    NO_ANSWER = "S05"
    RETRY_SCHEDULED = "S06"
    NETWORK_INTERRUPTED = "S07"
    PROCESSING_FAILED = "S08"
    FALLBACK_SENT = "S09"
    CLARIFICATION_REQUIRED = "S10"
    HUMAN_ESCALATION = "S11"
    AWAITING_HUMAN = "S12"
    RESOLVED = "S13"
    CLOSED = "S14"

    @property
    def label(self) -> str:
        return CALL_STATE_LABELS[self]

    @property
    def display(self) -> str:
        return f"{self.value} — {self.label}"


CALL_STATE_LABELS: dict[CallState, str] = {
    CallState.SCHEDULED: "Scheduled",
    CallState.CALLING: "Calling",
    CallState.CONNECTED: "Connected",
    CallState.COMPLETED: "Completed",
    CallState.NO_ANSWER: "No Answer",
    CallState.RETRY_SCHEDULED: "Retry Scheduled",
    CallState.NETWORK_INTERRUPTED: "Network Interrupted",
    CallState.PROCESSING_FAILED: "Processing Failed",
    CallState.FALLBACK_SENT: "Fallback Sent",
    CallState.CLARIFICATION_REQUIRED: "Clarification Required",
    CallState.HUMAN_ESCALATION: "Human Escalation",
    CallState.AWAITING_HUMAN: "Awaiting Human",
    CallState.RESOLVED: "Resolved",
    CallState.CLOSED: "Closed",
}

_LABEL_TO_STATE: dict[str, CallState] = {
    lbl.lower(): st for st, lbl in CALL_STATE_LABELS.items()
}


def parse_call_state(value: CallState | str) -> CallState:
    """Validate and return one CallState (accepts 'S01', 'Scheduled', or 'S01 — Scheduled')."""
    if isinstance(value, CallState):
        return value
    if not isinstance(value, str):
        raise ValueError(f"Invalid call state: {value!r}")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"Invalid call state: {value!r}")
    upper = cleaned.upper()
    try:
        return CallState(upper)
    except ValueError:
        pass
    low = cleaned.lower()
    if low in _LABEL_TO_STATE:
        return _LABEL_TO_STATE[low]
    for sep in (" — ", " - ", ": "):
        if sep in cleaned:
            head = cleaned.split(sep, 1)[0].strip().upper()
            try:
                return CallState(head)
            except ValueError:
                pass
    raise ValueError(f"Invalid call state: {value!r}")


@dataclass(frozen=True)
class CallRequest:                      # contract 1
    farmer_id: str
    call_date: date
    requested_by: str = "scheduler"     # scheduler | operator | trust_ai
    request_id: str | None = None       # idempotency key from the caller, if any


@dataclass(frozen=True)
class FarmerContext:                    # contract 2
    farmer_id: str
    display_name: str
    language: Language
    place_name: str
    latitude: float
    longitude: float
    consent: bool
    active: bool = True
    phone: str = field(default="", repr=False)   # sensitive: never print or log
    email: str = field(default="", repr=False)   # sensitive: for the written message after a call


@dataclass(frozen=True)
class FarmRecord:
    farm_id: str
    latitude: float | None = None
    longitude: float | None = None
    area_acres: float | None = None
    land_type: str = ""
    soil_type: str = ""
    weather_station_id: str = ""


@dataclass(frozen=True)
class CropCycleRecord:
    cycle_id: str
    crop: str = ""
    variety: str = ""
    season: str = ""
    stage: str = ""
    actual_planting_date: str = ""


@dataclass(frozen=True)
class VisitRecord:
    visit_id: str
    visited_by: str = ""
    done_at: str = ""
    observation: str = ""


@dataclass(frozen=True)
class AdvisoryRecord:
    advisory_id: str
    status: str                         # draft | approved | withdrawn: only approved is ever spoken
    version: int = 1
    items: tuple = ()                   # each a dict: product, dose, method, timing
    notes: str = ""
    approved_by: str = ""
    approved_on: str = ""


@dataclass(frozen=True)
class FarmerProfile:
    """One farmer with their farm, current crop cycle, last visit and latest advisory (ACK-106 reader)."""
    farmer_id: str
    display_name: str
    language: Language
    village: str
    district: str
    state: str
    consent: bool
    active: bool
    is_demo: bool
    agronomist: str = ""
    fpo_operator: str = ""
    farm: FarmRecord | None = None
    crop_cycle: CropCycleRecord | None = None
    last_visit: VisitRecord | None = None
    advisory: AdvisoryRecord | None = None
    phone: str = field(default="", repr=False)   # sensitive: never print or log


@dataclass(frozen=True)
class WeatherReport:
    place_name: str
    summary: str            # short plain words, e.g. "partly cloudy"
    temp_min_c: int
    temp_max_c: int
    rain_chance_pct: int
    source: str             # which provider produced it (kept for accuracy checks)
    wind_kmh: int = 0       # the day's highest wind speed
    humidity_pct: int = 0   # the day's average relative humidity


@dataclass(frozen=True)
class ProviderCallResult:
    status: AttemptStatus
    provider_call_id: str = ""
    duration_s: int = 0
    error: str = ""


@dataclass(frozen=True)
class CallAttempt:                      # contract 3
    farmer_id: str
    call_date: date
    attempt_no: int
    status: AttemptStatus
    language: Language
    message_text: str
    provider_call_id: str = ""
    duration_s: int = 0
    error: str = ""
    weather_source: str = ""


@dataclass(frozen=True)
class FarmerDayResult:
    farmer_id: str
    call_date: date
    result: FinalResult
    attempts: int
    skip_reason: SkipReason | None = None
    outcome: CallOutcome | None = None
    call_state: CallState | None = None

    def __post_init__(self) -> None:
        if self.outcome is not None and not isinstance(self.outcome, CallOutcome):
            object.__setattr__(self, "outcome", parse_call_outcome(self.outcome))
        if self.call_state is not None and not isinstance(self.call_state, CallState):
            object.__setattr__(self, "call_state", parse_call_state(self.call_state))


@dataclass(frozen=True)
class CallStatusView:                   # contract 4 (no phone numbers, ever)
    call_date: date
    total: int
    answered: int
    unanswered: int
    failed: int
    skipped: int
    rows: tuple[FarmerDayResult, ...] = ()
