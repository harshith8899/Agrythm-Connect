"""Centralized 14-state transition matrix (ACK-76, S01-S14).

Core domain module: depends only on contracts.py and standard library (never imports adapters or databases).
"""
from __future__ import annotations

from dataclasses import dataclass

from .contracts import CallState


class InvalidTransitionError(ValueError):
    """Raised when a requested transition is missing from the approved matrix or violates preconditions."""


class UnauthorizedTransitionError(PermissionError):
    """Raised when an actor lacks ownership or role permission for a transition or case action."""


class ConcurrencyConflictError(RuntimeError):
    """Raised when a concurrent update changed the case version or state before commit."""


@dataclass(frozen=True)
class TransitionRule:
    source: CallState
    target: CallState
    triggers: tuple[str, ...]
    allowed_roles: tuple[str, ...]
    requires_owner: bool = False
    requires_note: bool = False
    requires_verification: bool = False
    description: str = ""
    implementation: str = "weathercall/call_states.py"


SYSTEM_ROLES = ("system", "scheduler", "telephony", "agent", "recovery")
OPS_ROLES = ("operator", "ops_manager")
OWNER_ROLES = ("assigned_owner",)


def _r(
    source: CallState,
    target: CallState,
    triggers: tuple[str, ...],
    allowed_roles: tuple[str, ...],
    description: str,
    *,
    requires_owner: bool = False,
    requires_note: bool = False,
    requires_verification: bool = False,
    implementation: str = "weathercall/service.py -> CallStateStore.transition",
) -> TransitionRule:
    return TransitionRule(
        source=source,
        target=target,
        triggers=triggers,
        allowed_roles=allowed_roles,
        requires_owner=requires_owner,
        requires_note=requires_note,
        requires_verification=requires_verification,
        description=description,
        implementation=implementation,
    )


_RULES: tuple[TransitionRule, ...] = (
    # S01 Scheduled
    _r(
        CallState.SCHEDULED, CallState.CALLING,
        ("dialling_begins", "manual_call_begins", "scheduled_callback_begins"),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Dialling begins for a scheduled weather, callback, or visit call.",
    ),
    _r(
        CallState.SCHEDULED, CallState.CONNECTED,
        ("inbound_matched",),
        (*SYSTEM_ROLES,),
        "Farmer called the inbound line before the scheduled outbound call ran.",
    ),
    _r(
        CallState.SCHEDULED, CallState.CLOSED,
        ("callback_cancelled", "precheck_skipped", "superseded", "stop_suppressed"),
        (*SYSTEM_ROLES, *OPS_ROLES, "farmer"),
        "Scheduled call cancelled, suppressed before dial, or skipped due to preconditions.",
        requires_note=True,
    ),
    _r(
        CallState.SCHEDULED, CallState.NO_ANSWER,
        ("callback_missed_window",),
        (*SYSTEM_ROLES,),
        "Scheduled callback passed its grace window without dialling.",
    ),
    _r(
        CallState.SCHEDULED, CallState.PROCESSING_FAILED,
        ("precheck_failed", "context_fetch_failed"),
        (*SYSTEM_ROLES,),
        "Failed to fetch context or prepare call before dialling.",
    ),
    # S02 Calling
    _r(
        CallState.CALLING, CallState.CONNECTED,
        ("farmer_answered",),
        (*SYSTEM_ROLES,),
        "Farmer answered the phone.",
    ),
    _r(
        CallState.CALLING, CallState.NO_ANSWER,
        ("attempt_no_answer", "attempt_busy"),
        (*SYSTEM_ROLES,),
        "Dial attempt ended without an answer (no_answer or busy).",
    ),
    _r(
        CallState.CALLING, CallState.NETWORK_INTERRUPTED,
        ("network_drop", "call_interrupted_in_flight"),
        (*SYSTEM_ROLES,),
        "Call dropped or host restarted while dialling/in call.",
    ),
    _r(
        CallState.CALLING, CallState.PROCESSING_FAILED,
        ("provider_call_failed", "lost_call_not_found"),
        (*SYSTEM_ROLES,),
        "Provider failed to place call or no record was found after crash.",
    ),
    # S03 Connected
    _r(
        CallState.CONNECTED, CallState.COMPLETED,
        ("conversation_completed",),
        (*SYSTEM_ROLES,),
        "Conversation finished normally (confirmed, declined, or callback requested spawning linked S01 record).",
    ),
    _r(
        CallState.CONNECTED, CallState.NO_ANSWER,
        ("silent_no_response", "unconfirmed_attempt"),
        (*SYSTEM_ROLES,),
        "Farmer picked up but stayed silent or failed confirmation with retries handled via missed-attempt flow.",
    ),
    _r(
        CallState.CONNECTED, CallState.NETWORK_INTERRUPTED,
        ("network_drop",),
        (*SYSTEM_ROLES,),
        "Connected call disconnected abnormally; partial outputs/transcript kept.",
    ),
    _r(
        CallState.CONNECTED, CallState.PROCESSING_FAILED,
        ("output_fetch_failed", "extraction_failed", "processing_failed"),
        (*SYSTEM_ROLES,),
        "Connected call encountered post-call extraction or persistence failure.",
    ),
    _r(
        CallState.CONNECTED, CallState.CLARIFICATION_REQUIRED,
        ("clarification_needed", "low_confidence", "ambiguous_response"),
        (*SYSTEM_ROLES,),
        "Response was ambiguous or below extraction confidence threshold.",
    ),
    _r(
        CallState.CONNECTED, CallState.HUMAN_ESCALATION,
        ("escalation_triggered", "stop_calls_requested", "farmer_issue_reported", "safety_gate_escalated"),
        (*SYSTEM_ROLES,),
        "Explicit handoff, farmer crop issue, permanent stop request, or safety policy gate escalated the call.",
    ),
    # S04 Completed
    _r(
        CallState.COMPLETED, CallState.CLOSED,
        ("post_call_closed", "case_closed"),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Completed interaction closed cleanly after post-call dispatch/write-back.",
    ),
    # S05 No Answer
    _r(
        CallState.NO_ANSWER, CallState.RETRY_SCHEDULED,
        ("automatic_retry_scheduled",),
        (*SYSTEM_ROLES,),
        "Automatic retry scheduled within remaining attempt budget and calling window.",
    ),
    _r(
        CallState.NO_ANSWER, CallState.FALLBACK_SENT,
        ("fallback_sent",),
        (*SYSTEM_ROLES,),
        "Final missed attempt followed by successful WhatsApp/SMS/messaging fallback.",
    ),
    _r(
        CallState.NO_ANSWER, CallState.AWAITING_HUMAN,
        ("fallback_failed", "unresolved_requires_human"),
        (*SYSTEM_ROLES,),
        "Final missed attempt where all available fallback channels failed; queued for Operations.",
    ),
    # S06 Retry Scheduled
    _r(
        CallState.RETRY_SCHEDULED, CallState.CALLING,
        ("scheduled_retry_begins", "manual_retry_begins"),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Scheduled automatic retry or manual retry attempt begins dialling.",
    ),
    _r(
        CallState.RETRY_SCHEDULED, CallState.CONNECTED,
        ("inbound_matched",),
        (*SYSTEM_ROLES,),
        "Farmer called the inbound line while a retry was scheduled.",
    ),
    _r(
        CallState.RETRY_SCHEDULED, CallState.NO_ANSWER,
        ("retry_missed_window", "retry_dropped", "retry_cancelled_stop"),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Scheduled retry missed grace window, became uncallable, or was suppressed before dialling.",
    ),
    # S07 Network Interrupted
    _r(
        CallState.NETWORK_INTERRUPTED, CallState.RETRY_SCHEDULED,
        ("network_drop_retry_scheduled",),
        (*SYSTEM_ROLES,),
        "Network drop retry scheduled (free or counted within calling window).",
    ),
    _r(
        CallState.NETWORK_INTERRUPTED, CallState.CONNECTED,
        ("interrupted_call_recovered_answered",),
        (*SYSTEM_ROLES,),
        "Interrupted call was confirmed as answered at provider during crash recovery.",
    ),
    _r(
        CallState.NETWORK_INTERRUPTED, CallState.FALLBACK_SENT,
        ("fallback_sent",),
        (*SYSTEM_ROLES,),
        "Network drops exhausted retries and fallback message succeeded.",
    ),
    _r(
        CallState.NETWORK_INTERRUPTED, CallState.AWAITING_HUMAN,
        ("fallback_failed", "interruption_requires_human"),
        (*SYSTEM_ROLES,),
        "Unrecoverable interruption or fallback failure escalated to Operations.",
    ),
    # S08 Processing Failed
    _r(
        CallState.PROCESSING_FAILED, CallState.RETRY_SCHEDULED,
        ("failure_retry_scheduled",),
        (*SYSTEM_ROLES,),
        "Provider/processing failure retry scheduled within retry rules.",
    ),
    _r(
        CallState.PROCESSING_FAILED, CallState.CONNECTED,
        ("reprocess_succeeded",),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Re-processing recovered the connected call outputs successfully.",
    ),
    _r(
        CallState.PROCESSING_FAILED, CallState.AWAITING_HUMAN,
        ("reprocess_exhausted", "provider_failure_exhausted", "fallback_failed"),
        (*SYSTEM_ROLES,),
        "Failure/re-processing exhausted or failed permanently; queued to Operations.",
    ),
    # S09 Fallback Sent
    _r(
        CallState.FALLBACK_SENT, CallState.CONNECTED,
        ("inbound_matched",),
        (*SYSTEM_ROLES,),
        "Farmer called back in response to the missed-call fallback message.",
    ),
    _r(
        CallState.FALLBACK_SENT, CallState.AWAITING_HUMAN,
        ("routed_to_human",),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Unresolved fallback case taken up for human Operations follow-up.",
    ),
    _r(
        CallState.FALLBACK_SENT, CallState.CLOSED,
        ("unresolved_closed",),
        (*OPS_ROLES,),
        "Authorized Operations actor closes an unresolved fallback case.",
        requires_note=True,
    ),
    # S10 Clarification Required
    _r(
        CallState.CLARIFICATION_REQUIRED, CallState.RETRY_SCHEDULED,
        ("clarification_retry_scheduled",),
        (*SYSTEM_ROLES,),
        "Clarifying retry scheduled after ambiguous or low-confidence response.",
    ),
    _r(
        CallState.CLARIFICATION_REQUIRED, CallState.SCHEDULED,
        ("clarification_followup_scheduled",),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Clarifying follow-up scheduled.",
    ),
    _r(
        CallState.CLARIFICATION_REQUIRED, CallState.HUMAN_ESCALATION,
        ("clarification_escalated",),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Ambiguous case could not be clarified automatically and is escalated to a human.",
    ),
    # S11 Human Escalation
    _r(
        CallState.HUMAN_ESCALATION, CallState.AWAITING_HUMAN,
        ("escalation_routed",),
        (*SYSTEM_ROLES, *OPS_ROLES),
        "Escalation routed to assigned owner or unassigned Operations queue.",
    ),
    # S12 Awaiting Human
    _r(
        CallState.AWAITING_HUMAN, CallState.RESOLVED,
        ("case_resolved",),
        (*OWNER_ROLES,),
        "Assigned owner resolves the escalated or Operations case with mandatory resolution note.",
        requires_owner=True,
        requires_note=True,
        implementation="weathercall/call_states.py -> CallStateStore.resolve_case",
    ),
    # S13 Resolved
    _r(
        CallState.RESOLVED, CallState.CLOSED,
        ("case_closed_verified",),
        (*OWNER_ROLES,),
        "Assigned owner completes final verification and closes the resolved case.",
        requires_owner=True,
        requires_verification=True,
        implementation="weathercall/call_states.py -> CallStateStore.close_case",
    ),
    _r(
        CallState.RESOLVED, CallState.AWAITING_HUMAN,
        ("case_reopened",),
        (*OWNER_ROLES, *OPS_ROLES),
        "Final verification found unresolved issues; returned to Awaiting Human preserving case ID & history.",
        requires_note=True,
        implementation="weathercall/call_states.py -> CallStateStore.reopen_case",
    ),
    # S14 Closed -> terminal (no outgoing transitions)
)


ALLOWED_TRANSITIONS: dict[CallState, dict[CallState, TransitionRule]] = {st: {} for st in CallState}
for _rule in _RULES:
    ALLOWED_TRANSITIONS[_rule.source][_rule.target] = _rule


def is_transition_allowed(source: CallState, target: CallState) -> bool:
    return target in ALLOWED_TRANSITIONS.get(source, {})


def allowed_next_states(source: CallState) -> tuple[CallState, ...]:
    return tuple(ALLOWED_TRANSITIONS.get(source, {}).keys())


def validate_transition(
    current: CallState,
    target: CallState,
    *,
    actor_id: str,
    actor_role: str,
    assigned_owner: str = "",
    note: str = "",
    verified: bool = False,
) -> TransitionRule:
    """Validate a transition strictly against the matrix, ownership, role, and precondition rules.

    Never accepts any admin bypass.
    """
    rule = ALLOWED_TRANSITIONS.get(current, {}).get(target)
    if rule is None:
        raise InvalidTransitionError(
            f"Transition {current.display} -> {target.display} is not permitted by the ACK-76 state matrix."
        )
    role_norm = (actor_role or "").strip().lower()
    owner_clean = (assigned_owner or "").strip()
    actor_clean = (actor_id or "").strip()

    if rule.requires_owner:
        if not owner_clean:
            raise UnauthorizedTransitionError(
                f"Case must have an assigned owner before transitioning to {target.display}."
            )
        if not actor_clean or actor_clean != owner_clean:
            raise UnauthorizedTransitionError(
                f"Only the assigned owner ({owner_clean}) may transition {current.display} -> {target.display}."
            )
    else:
        allowed = set(rule.allowed_roles)
        is_owner_match = bool(owner_clean and actor_clean == owner_clean and "assigned_owner" in allowed)
        if not is_owner_match and role_norm not in allowed:
            raise UnauthorizedTransitionError(
                f"Actor role {role_norm!r} is not authorized for {current.display} -> {target.display}."
            )

    if rule.requires_note and not (note or "").strip():
        raise InvalidTransitionError(
            f"A non-empty reason/note is required for {current.display} -> {target.display}."
        )
    if rule.requires_verification and not verified:
        raise InvalidTransitionError(
            f"Final verification confirmation is required before closing ({current.display} -> {target.display})."
        )
    return rule


def transition_matrix_rows() -> list[dict]:
    """Structured export of all allowed transitions for documentation/diagnostics."""
    return [
        {
            "from_id": r.source.value,
            "from_name": r.source.label,
            "to_id": r.target.value,
            "to_name": r.target.label,
            "triggers": list(r.triggers),
            "allowed_roles": list(r.allowed_roles),
            "requires_owner": r.requires_owner,
            "requires_note": r.requires_note,
            "requires_verification": r.requires_verification,
            "description": r.description,
            "implementation": r.implementation,
        }
        for r in _RULES
    ]
