"""The call details packet (ACK-79): everything a visit acknowledgement or advisory call needs, read once, checked once,
then used for the whole call and saved with it.

Why: the call never looks anything up on its own while it runs, never guesses a missing value, and the dashboard can
show exactly what the call was based on.

Where the farmer comes from: Trust AI when it is connected (TRUST_AI_BASE_URL, the mock in the demo), otherwise
Agrythm Connect's own farmer tables through the farmer data reader (ACK-106). Both give the same packet.

A visit packet carries the visit's observations: the acknowledgement call goes only when there are some (Sai, Sprint 1
review, 7 Dec 2026: a call only to say "we visited" tells the farmer nothing new). They are spoken only once the Sarvam
visit agent declares the variable observations_text (SARVAM_VISIT_OBSERVATIONS=on): Sarvam refuses any other variable.
No products or advice are spoken in a visit call. An advisory packet also carries the approved prescription, which only
the advisory call reads out.

The agronomist does not add observations after pressing Visit done (user, 7 Dec 2026): a visit has them or not, so no
observations means no call at once, never a wait.

Missing data is not the same as wrong data (user, 7 Dec 2026): a reason in WAIT_REASONS may still arrive (no phone yet,
Trust AI not answering), so the call waits and checks again; wrong data (no consent, wrong
crop cycle, a visit too old) is skipped at once.

The phone is in the packet for the dialler only: never in repr(), the saved record, a log or an error.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime

from .contracts import FarmerProfile, Language
from .products import RECOMMENDED, SCRIPT, TANK_DOSES, day_of, for_call, full_names

VISIT_MAX_AGE_DAYS = 7          # team, 6 Dec 2026: a visit older than this is not acknowledged by phone (GATE0_VISIT_MAX_AGE_DAYS)
OUR_AGRONOMIST = "our agronomist"   # said when the agronomist's name is missing: never a made-up name
RECENT_CALLS = 3
NO_OBSERVATIONS = "No call: no observations were recorded at this visit, so there is nothing new to tell the farmer"
# reasons that may clear up on their own (the data may still arrive): waited for, not skipped at once
WAIT_REASONS = ("Visit date missing", "No phone number on file", "No approved prescription")


def can_wait(reason: str) -> bool:
    return reason.startswith(WAIT_REASONS)

VISIT_ACK = "visit_acknowledgement"
PRESCRIPTION = "prescription"
RECOMMENDATION = "recommendation"   # a prescription call told as a recommendation: only our wording; the agent still gets "prescription"
FPO_READY = "fpo_ready"          # ACK-118: the FPO has the products ready: a short call with the bill
SPRAY_CHECK = "spray_check"      # after an understood advisory, some hours after the time he said: did he spray, how is the crop (GR-11)
CUSTOM_ADVISORY = "custom_advisory"   # what the agent hears for a custom advisory (advice only, no products)
ADVISORY_TYPES = (PRESCRIPTION, FPO_READY, SPRAY_CHECK)   # calls about one approved prescription


def visit_max_age_days(env: dict | None = None) -> int:
    e = env if env is not None else os.environ
    try:
        days = int(str(e.get("GATE0_VISIT_MAX_AGE_DAYS") or VISIT_MAX_AGE_DAYS).strip())
    except ValueError:
        return VISIT_MAX_AGE_DAYS
    return days if days >= 0 else VISIT_MAX_AGE_DAYS


@dataclass(frozen=True)
class RecentCall:
    """One earlier call to this farmer: what kind, when, and how it ended. No transcript, no phone."""
    when: str
    kind: str
    outcome: str


@dataclass(frozen=True)
class CallPacket:
    call_type: str                  # visit_acknowledgement | prescription
    farmer_id: str
    name: str
    language: Language
    consent: bool
    active: bool
    village: str = ""
    district: str = ""
    crop: str = ""
    cycle_id: str = ""
    agronomist: str = ""            # as recorded; empty when unknown (the call then says OUR_AGRONOMIST)
    visit_id: str = ""
    visit_date: str = ""            # YYYY-MM-DD of the visit, empty when unknown
    observations: str = ""          # what the agronomist recorded at this visit; empty: no acknowledgement call
    is_demo: bool = False
    call_scenario: str = ""         # demo farmers only: which simulated result their call gives
    source: str = ""                # trust_ai | farmer_tables
    recent_calls: tuple = ()        # RecentCall, newest first, at most RECENT_CALLS
    # advisory call only
    prescription_id: str = ""
    prescription_status: str = ""
    prescription_text: str = ""
    advisory_kind: str = "product"  # custom: advice only, no products: no FPO, no products check, no spray check
    one_way: bool = False           # custom: the approved text is the whole call, played once and nothing asked (one_way.py)
    follow_up: bool = True          # call back to ask whether it was done; custom: the agronomist's tick (24 Dec 2026)
    ask_when: bool = False          # tell the agent to ask on a custom advisory when he will do it (follow-up agents only)
    recommendation: bool = False    # products only: told as what the agronomist recommends, in a short call (user, 23 Dec 2026)
    product_script: str = ""        # the approved spoken script of the products, said as it is (user, 24 Dec 2026)
    product_script_others: str = ""  # the same in the other languages, sent as call_script
    advisory_items: tuple = ()      # the products as written (product, technical, dose, method, timing), for the written message
    advisory_notes: str = ""
    has_fpo: bool = True            # False: this farmer has no FPO, so the advisory does not wait for one (19 Dec 2026)
    advice_only: str = ""           # the evening call: the advice without what was seen, for the message (not spoken)
    # FPO products-ready call only (ACK-118): from the FPO's bill_ready event
    bill_amount: str = ""           # rupees, digits only
    fulfilment_text: str = ""       # pickup or delivery, in plain words
    plot: str = ""                  # survey/hissa: which of the farmer's plots (one call for all of them, 17 Dec 2026)
    returned_farmer_id: str = ""    # what the source said the farmer is (a different one means a mix-up)
    phone: str = field(default="", repr=False)   # sensitive: for the dialler only

    @property
    def place(self) -> str:
        return self.village or self.district

    @property
    def recommends(self) -> bool:
        return self.recommendation and self.call_type == PRESCRIPTION and self.advisory_kind == "product"

    @property
    def agronomist_spoken(self) -> str:
        return self.agronomist or OUR_AGRONOMIST

    def variables(self, now_text: str, with_observations: bool = False, identity_check: bool | None = None) -> dict:
        """The agent's variables: only the packet's values, nothing looked up during the call. Only names the Sarvam
        visit agent declares: it refuses a call with any other (422). The visit date is checked and saved, not sent;
        the observations only when the agent declares observations_text (with_observations). identity_check (None: not
        sent): whether to ask 'am I speaking with ...' (the farmer's first calls only), with call_topic, what the call is
        about, for 'do you have a few minutes to talk about ...'."""
        # the observations go with the advisory and products calls too, so the agent can answer "what is this product
        # for?" from what the agronomist saw, never from its own knowledge (user, 9 Dec 2026)
        extra = {"observations_text": self.observations} if with_observations else {}
        if self.call_type == FPO_READY:
            extra.update(bill_amount=self.bill_amount, fulfilment_text=self.fulfilment_text)
        if identity_check is not None:
            extra.update(identity_check="yes" if identity_check else "no", call_topic=call_topic(RECOMMENDATION if self.recommends else self.call_type, self.crop))
        if self.ask_when:
            extra.update(ask_when="yes" if self.follow_up else "no")
        return {**extra, "farmer_name": self.name, "agronomist_name": self.agronomist_spoken, "crop_name": self.crop or "crop",
                "village_name": self.place, "now_text": now_text,
                # the agent reads a custom advisory as advice, with no products check (MoM 13 Dec 2026)
                "call_type": CUSTOM_ADVISORY if self.call_type == PRESCRIPTION and self.advisory_kind == "custom"
                else self.call_type,
                "prescription_text": self._said(now_text) if self.call_type in ADVISORY_TYPES else ""}

    def _said(self, now_text: str) -> str:
        """The advisory as this call says it: a product call says nothing twice, a recommendation starts with that word."""
        if self.call_type == PRESCRIPTION and self.advisory_kind == "custom":      # said in one go: long ones in pieces for the voice
            from .one_way import advice_for_the_voice
            return advice_for_the_voice(self.prescription_text)
        if self.call_type != PRESCRIPTION or self.advisory_kind != "product":
            return self.prescription_text
        text = for_call(self.prescription_text, day_of(now_text))
        technical = f" {names}" if (names := full_names(self.advisory_items)) else ""       # he hears the packet names (26 Dec 2026)
        if self.recommends and self.product_script:         # the words the agronomist approved, and the tank doses for when he asks
            from .one_way import script_for_the_voice           # one_way reads this module
            tank = text.partition(TANK_DOSES)
            return f"{RECOMMENDED}{SCRIPT}{script_for_the_voice(self.product_script)}" + (f" {tank[1]}{tank[2]}" if tank[1] else "") + technical
        return (RECOMMENDED if self.recommends else "") + text + technical

    def record(self) -> dict:
        """What is saved with the call and shown on the dashboard. Never the phone: only whether one is on file."""
        out = {"call_type": self.call_type, "source": self.source, "farmer_id": self.farmer_id, "name": self.name,
               "language": self.language.value, "consent": self.consent, "active": self.active,
               "phone_on_file": bool(self.phone), "place": self.place, "crop": self.crop, "cycle_id": self.cycle_id,
               "plot": self.plot, "agronomist": self.agronomist_spoken, "visit_id": self.visit_id, "visit_date": self.visit_date,
               "observations": self.observations,
               "is_demo": self.is_demo,
               "recent_calls": [{"when": c.when, "kind": c.kind, "outcome": c.outcome} for c in self.recent_calls]}
        if self.call_type in ADVISORY_TYPES:
            out.update(prescription_id=self.prescription_id, prescription_status=self.prescription_status)
        if self.call_type == FPO_READY:
            out.update(bill_amount=self.bill_amount, fulfilment=self.fulfilment_text)
        return out


def call_topic(call_type: str, crop: str) -> str:
    """What the call is about, for the opening 'Do you have a few minutes to talk about ...?'."""
    crop = (crop or "crop").strip().lower()
    if call_type == FPO_READY:
        return f"the products for your {crop} crop"
    if call_type == RECOMMENDATION:                        # the agent knows a recommendation by these words (version 48)
        return f"the products recommended for your {crop} crop"
    if call_type == PRESCRIPTION:
        return f"the advisory for your {crop} crop"
    if call_type == SPRAY_CHECK:
        return f"how the spraying went on your {crop} crop"
    return f"the visit to your {crop} field"


def _language(value) -> Language:
    try:
        return Language(str(value or "en"))
    except ValueError:
        return Language.EN


def from_trust_ai(ctx: dict, call_type: str, recent: tuple = ()) -> CallPacket:
    """Trust AI's context (trust_ai_http.to_context) -> the packet."""
    return CallPacket(
        call_type=call_type, farmer_id=str(ctx.get("farmer_id") or ""), returned_farmer_id=str(ctx.get("farmer_id") or ""),
        name=str(ctx.get("name") or ""), language=_language(ctx.get("language")), consent=bool(ctx.get("consent")),
        active=bool(ctx.get("active")), village=str(ctx.get("village") or ""), district=str(ctx.get("district") or ""),
        crop=str(ctx.get("crop") or ""), cycle_id=str(ctx.get("cycle_id") or ""),
        agronomist=str(ctx.get("agronomist") or ""), visit_id=str(ctx.get("visit_id") or ""),
        visit_date=str(ctx.get("visit_date") or "")[:10], observations=str(ctx.get("observations") or "").strip(),
        is_demo=bool(ctx.get("is_demo")), call_scenario=str(ctx.get("call_scenario") or ""), source="trust_ai",
        recent_calls=tuple(recent), prescription_id=str(ctx.get("prescription_id") or ""),
        prescription_status=str(ctx.get("prescription_status") or ""),
        prescription_text=str(ctx.get("prescription_text") or ""), phone=str(ctx.get("phone") or ""),
        advisory_kind="custom" if ctx.get("advisory_kind") == "custom" else "product", plot=str(ctx.get("plot") or ""),
        one_way=bool(ctx.get("one_way")), follow_up=ctx.get("advisory_kind") != "custom" or bool(ctx.get("follow_up")),
        recommendation=bool(ctx.get("recommendation")), product_script=str(ctx.get("product_script") or ""),
        product_script_others=str(ctx.get("product_script_others") or ""), has_fpo=bool(ctx.get("has_fpo", True)),
        advisory_items=tuple(ctx.get("advisory_items") or ()), advisory_notes=str(ctx.get("prescription_notes") or ""))


def from_profile(p: FarmerProfile, call_type: str, recent: tuple = (), prescription_text: str = "") -> CallPacket:
    """A farmer from Agrythm Connect's farmer tables (ACK-106 reader) -> the packet, same shape as from Trust AI."""
    v, rx, cyc = p.last_visit, p.advisory, p.crop_cycle
    return CallPacket(
        call_type=call_type, farmer_id=p.farmer_id, returned_farmer_id=p.farmer_id, name=p.display_name,
        language=p.language, consent=p.consent, active=p.active, village=p.village, district=p.district,
        crop=cyc.crop if cyc else "", cycle_id=cyc.cycle_id if cyc else "",
        agronomist=(v.visited_by if v else "") or p.agronomist, visit_id=v.visit_id if v else "",
        visit_date=(v.done_at if v else "")[:10], observations=(v.observation if v else "").strip(), is_demo=p.is_demo, source="farmer_tables", recent_calls=tuple(recent),
        prescription_id=rx.advisory_id if rx else "", prescription_status=rx.status if rx else "",
        prescription_text=prescription_text, phone=p.phone, has_fpo=bool(p.fpo_operator.strip()),
        advisory_items=tuple(rx.items) if rx else (), advisory_notes=(rx.notes or "") if rx else "")


def with_event(packet: CallPacket, agronomist: str = "") -> CallPacket:
    """The event's own agronomist name wins over the one on file (it is the person who did this visit)."""
    if not agronomist.strip():
        return packet
    from dataclasses import replace
    return replace(packet, agronomist=agronomist.strip())


def visit_age_problem(visit_date: str, today: date, max_age_days: int) -> str:
    """'' when the visit date is usable; otherwise why the visit call is skipped."""
    if not visit_date:
        return "Visit date missing: the call does not guess when the agronomist visited"
    try:
        day = datetime.fromisoformat(visit_date[:10]).date()
    except ValueError:
        return "Visit date is not a valid date"
    if day > today:
        return "Visit date is in the future"
    if (today - day).days > max_age_days:
        return f"Visit is older than {max_age_days} days: too late to acknowledge by phone"
    return ""


def check(packet: CallPacket | None, *, event_farmer_id: str, event_cycle_id: str, event_ref: str, call_type: str,
          today: date, max_age_days: int, test_phone: str = "", clean_phone=None) -> str:
    """'' when the call can go ahead; otherwise the reason it is skipped (saved with the call). Never guesses, and never
    puts a phone number in the reason."""
    if packet is None:
        return "Farmer not found"
    if packet.returned_farmer_id and packet.returned_farmer_id != event_farmer_id:
        return "Trust AI returned a different farmer"
    if not packet.consent:
        return "No call consent"
    if not packet.active:
        return "Farmer is inactive"
    if packet.cycle_id != event_cycle_id:
        return "The event's crop cycle is not the farmer's current one"
    if call_type in ADVISORY_TYPES:
        if packet.prescription_id != event_ref:
            return "The event's prescription is not the farmer's current one in Trust AI"
        if packet.prescription_status != "approved" or not packet.prescription_text:
            return "No approved prescription in Trust AI: nothing is read out unless it is approved"
    else:
        problem = visit_age_problem(packet.visit_date, today, max_age_days)
        if problem:
            return problem
        if not packet.observations:
            return NO_OBSERVATIONS
    if packet.is_demo:
        return ""                                   # simulated: no phone needed, none is ever dialled
    if not (test_phone or packet.phone):
        return "No phone number on file"
    if not test_phone and clean_phone is not None:
        try:
            clean_phone(packet.phone)
        except ValueError:
            return "Phone number on file is not a 10-digit mobile"
    return ""
