"""Every visit and advisory call at one time of day, one call per farmer with all their plots (CEO, 17 Dec 2026)."""
import json
import threading
from datetime import datetime

from test_visit_calls import SECRET, Clock, context, make
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.service import IST
from weathercall.visits import WAITING, sign

MORNING = datetime(2026, 12, 19, 10, 0, tzinfo=IST)
SEVEN = datetime(2026, 12, 19, 19, 0, tzinfo=IST)


class Plots:
    """Trust AI with one record per plot: two plots of one farmer (same phone) and another farmer."""
    def __init__(self):
        rx = {"prescription_status": "approved", "prescription_id": "RX-1",
              "prescription_text": "1. Mancozeb 75% WP; 2.5 g per litre; spray on the leaves in the evening."}
        self.ctx = {
            "TA-F010": context(farmer_id="TA-F010", cycle_id="C10", plot="190/8", observations="Leaf spots on lower leaves", **rx),
            "TA-F011": context(farmer_id="TA-F011", cycle_id="C11", plot="190/7", observations="Fruit set is good"),
            "TA-F020": context(farmer_id="TA-F020", cycle_id="C20", phone="9876500020", name="Other Farmer",
                               observations="Over-irrigated: water stands between rows"),
        }
        self.outcomes = []

    def context(self, farmer_id):
        return self.ctx[farmer_id]

    def post_outcome(self, outcome):
        self.outcomes.append(outcome)


class SlowDial:
    """Records each call; each one takes a moment, so calls at the same time overlap."""
    mode, live = "test", False

    def __init__(self):
        self.placed, self.lock, self.active, self.most = [], threading.Lock(), 0, 0

    def place(self, phone, language_name, variables):
        with self.lock:
            self.active += 1
            self.most = max(self.most, self.active)
            self.placed.append((phone, dict(variables)))
        threading.Event().wait(0.2)
        with self.lock:
            self.active -= 1
        return ProviderCallResult(AttemptStatus.ANSWERED, provider_call_id=f"ATT-{phone[-2:]}", duration_s=60)

    def outputs(self, attempt_id):
        return {"call_summary": "Farmer understood.", "acknowledged": "yes", "understood": "yes", "farmer_issue": "",
                "callback_time": "", "transcript": []}


def send(v, event_id, kind, farmer_id, cycle_id):
    body = json.dumps({"event_id": event_id, "type": kind, "occurred_at": "2026-12-19T10:00:00+05:30", "farmer_id": farmer_id,
                       "cycle_id": cycle_id, "visit_id": "V-1", "prescription_id": "RX-1",
                       "agronomist_name": "Chetan Dabke"}).encode()
    return v.handle_event(body, sign(SECRET, body))


def setup(tmp_path):
    clock, dial = Clock(MORNING), SlowDial()
    v = make(tmp_path, dial, Plots(), env={"GATE0_EVENING_CALL_AT": "19:00", "SARVAM_VISIT_OBSERVATIONS": "on"}, now=clock)
    v._now = clock
    return v, dial, clock


def test_nothing_rings_before_the_set_time(tmp_path):
    v, dial, _ = setup(tmp_path)
    send(v, "EV-V10", "visit_completed", "TA-F010", "C10")
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    assert dial.placed == []
    rows = {r["event_id"]: r for r in v.calls()}
    assert rows["EV-V10"]["status"] == WAITING and "19:00" in rows["EV-A10"]["next_action"]


def test_one_call_per_farmer_with_every_plot_and_farmers_rung_together(tmp_path):
    v, dial, clock = setup(tmp_path)
    send(v, "EV-V10", "visit_completed", "TA-F010", "C10")
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    send(v, "EV-V11", "visit_completed", "TA-F011", "C11")
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    phones = sorted(p for p, _ in dial.placed)
    assert phones == ["9876500020", "9876543210"]                 # two farmers, two calls: not four
    assert dial.most == 2                                          # rung at the same time
    two_plots = next(var for p, var in dial.placed if p == "9876543210")
    assert two_plots["call_type"] == "custom_advisory"            # the advice is read out, no products check
    assert "Plot 190/8: Leaf spots" in two_plots["observations_text"]
    assert "Plot 190/7: Fruit set is good" in two_plots["observations_text"]
    said = two_plots["prescription_text"]                         # one plain 'Advice:' text, plot by plot
    assert said.startswith("Advice: ") and "1. " not in said
    assert "Plot 190/8: What was seen: Leaf spots on lower leaves. What to do: Use Mancozeb 75% WP" in said
    assert "Plot 190/7: What was seen: Fruit set is good." in said
    assert "buy them from your FPO" in two_plots["prescription_text"]          # product advice: read anyway, buy at FPO
    rows = {r["event_id"]: r for r in v.calls()}
    assert all(rows[e]["status"] == "completed" for e in ("EV-V10", "EV-A10", "EV-V11", "EV-V20"))
    assert rows["EV-V11"]["call_id"] == rows["EV-A10"]["call_id"]  # the other plot carries the same call


def test_off_by_default(tmp_path):
    dial = SlowDial()
    v = make(tmp_path, dial, Plots(), now=Clock(MORNING))
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    assert len(dial.placed) == 1


def test_one_message_per_farmer_after_the_evening_call(tmp_path):
    v, dial, clock = setup(tmp_path)
    sent = []
    v._service.send_whatsapp_once = lambda fid, day, record_kind, kind, values, phone, **kw: sent.append((kind, values)) or "whatsapp"
    send(v, "EV-V10", "visit_completed", "TA-F010", "C10")
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    send(v, "EV-V11", "visit_completed", "TA-F011", "C11")
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    kinds = sorted(k for k, _ in sent)
    assert kinds == ["visit_acknowledgement", "visit_summary"]     # one message per farmer, as one call per farmer
    summary = next(vals for k, vals in sent if k == "visit_summary")
    assert "Plot 190/8: Leaf spots" in summary[4] and "Plot 190/7: Fruit set is good" in summary[4]
    assert "Mancozeb" in summary[5]
    visit = next(vals for k, vals in sent if k == "visit_acknowledgement")
    assert "Over-irrigated" in visit[4]                             # the visit message says what was seen


def test_products_ready_waits_for_the_set_time_and_goes_in_the_same_call(tmp_path):
    v, dial, clock = setup(tmp_path)
    v.trust_ai.ctx["TA-F020"].update(prescription_status="approved", prescription_id="RX-1",
                                     prescription_text="1. Neem oil 3 ml per litre; spray.")
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    send(v, "EV-A20", "prescription_approved", "TA-F020", "C20")
    body = json.dumps({"event_id": "EV-B20", "type": "bill_ready", "occurred_at": "2026-12-19T15:00:00+05:30",
                       "farmer_id": "TA-F020", "cycle_id": "C20", "prescription_id": "RX-1", "bill_amount": "1250",
                       "fulfilment": "pickup"}).encode()
    v.handle_event(body, sign(SECRET, body))
    assert dial.placed == []                                       # the FPO's bill waits for the set time too
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    assert len(dial.placed) == 1                                   # visit, advisory and products: one call
    assert "buy them from your FPO" not in dial.placed[0][1]["prescription_text"]   # the bill came: ready, not 'buy'
    said = dial.placed[0][1]
    assert "Neem oil" in said["prescription_text"] and "Rs 1250" in said["prescription_text"]
    assert "Over-irrigated" in said["observations_text"]
    rows = {r["event_id"]: r for r in v.calls()}
    assert rows["EV-B20"]["status"] == "completed" and rows["EV-B20"]["call_id"] == rows["EV-A20"]["call_id"]


def test_no_after_spray_call_follows_the_evening_call(tmp_path):
    """The evening call reads the advice out; no after-spray check call is planned after it (field test, 18 Dec 2026)."""
    v, dial, clock = setup(tmp_path)
    v.trust_ai.ctx["TA-F020"].update(prescription_status="approved", prescription_id="RX-1",
                                     prescription_text="1. Neem oil 3 ml per litre; spray in the evening.")
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    send(v, "EV-A20", "prescription_approved", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    assert len(dial.placed) == 1
    rows = {r["event_id"]: r for r in v.calls()}
    assert rows["EV-A20"]["status"] == "completed"
    assert not any(e.startswith("SC-") for e in rows)
    assert "after-spray" not in rows["EV-A20"]["next_action"]


def test_no_after_spray_call_from_any_path_while_the_time_is_set(tmp_path):
    v, _, _ = setup(tmp_path)
    assert v._plan_spray_check({"event_id": "EV-X", "farmer_id": "TA-F020", "cycle_id": "C20", "visit_id": "V-1"}) is None


def test_each_simulated_call_has_its_own_id_and_says_what_call_it_was():
    from weathercall.adapters.dialers import MockVisitDialler
    d = MockVisitDialler()
    a = d.place("9876543210", "Kannada", {"call_type": "visit_acknowledgement"}).provider_call_id
    b = d.place("9876543210", "Kannada", {"call_type": "prescription"}).provider_call_id
    assert a != b
    assert "visit call" in d.outputs(a)["call_summary"] and "advisory call" in d.outputs(b)["call_summary"]



def test_product_advice_is_read_anyway_and_says_where_to_buy_custom_advice_does_not(tmp_path):
    """Whether or not the farmer has the products, the advice is read; product advice ends with 'buy them from your
    FPO' (user, 18 Dec 2026). Custom advice has no products, so no FPO line."""
    v, dial, clock = setup(tmp_path)
    v.trust_ai.ctx["TA-F020"].update(prescription_status="approved", prescription_id="RX-1", advisory_kind="custom",
                                     prescription_text="Drain the standing water today.")
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    send(v, "EV-A20", "prescription_approved", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    by_phone = {p: var for p, var in dial.placed}
    product, custom = by_phone["9876543210"], by_phone["9876500020"]
    assert "Mancozeb" in product["prescription_text"] and "buy them from your FPO" in product["prescription_text"]
    assert "Drain the standing water" in custom["prescription_text"] and "FPO" not in custom["prescription_text"]
    assert product["call_type"] == "custom_advisory"                  # read as advice: no products check first



def test_at_most_two_calls_ring_at_once(tmp_path):
    """Six calls at the same moment: the line took two, the other four came back busy or no answer without ringing
    (field test, 18 Dec 2026). Calls go two at a time; GATE0_CALL_LINES changes it."""
    v, dial, clock = setup(tmp_path)
    for n in range(21, 26):
        fid = f"TA-F0{n}"
        v.trust_ai.ctx[fid] = context(farmer_id=fid, cycle_id=f"C{n}", phone=f"98765000{n}", observations="Water standing")
        send(v, f"EV-V{n}", "visit_completed", fid, f"C{n}")
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    assert len(dial.placed) == 6 and dial.most == 2


def test_not_reached_says_why_on_the_dashboard(tmp_path):
    v, dial, clock = setup(tmp_path)
    dial.place = lambda phone, lang, var: ProviderCallResult(AttemptStatus.BUSY, provider_call_id="ATT-B")
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    row = {r["event_id"]: r for r in v.calls()}["EV-V20"]
    assert "line busy" in row["next_action"] and "line busy" in (row["note"] or "")


def test_other_plots_get_the_transcript_and_a_retry_after_a_restart_keeps_every_plot(tmp_path):
    v, dial, clock = setup(tmp_path)
    calls = []
    def ring(phone, lang, var):
        calls.append(var)
        if len(calls) == 1:                                       # the first try is not answered
            return ProviderCallResult(AttemptStatus.NO_ANSWER, provider_call_id="ATT-1")
        return ProviderCallResult(AttemptStatus.ANSWERED, provider_call_id="ATT-2", duration_s=60)
    dial.place = ring
    dial.outputs = lambda a: {"call_summary": "Farmer understood.", "acknowledged": "yes", "understood": "yes",
                              "farmer_issue": "", "callback_time": "", "transcript": [{"speaker": "Agent", "text": "Hi"}]}
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    send(v, "EV-V11", "visit_completed", "TA-F011", "C11")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    v._merged.clear()                                             # the server restarted before the retry
    later = datetime(2026, 12, 19, 19, 35, tzinfo=IST)
    clock.at = later
    v.run_due_retries(later)
    assert len(calls) == 2 and "Plot 190/7" in calls[1]["prescription_text"]   # the retry still has both plots
    rows = {r["event_id"]: r for r in v.calls()}
    assert rows["EV-V11"]["status"] == "completed" and rows["EV-V11"]["call_id"] == "ATT-2"
    assert "Hi" in (v.db.execute("SELECT transcript FROM visit_calls WHERE event_id='EV-V11'").fetchone()[0] or "")
    assert not rows["EV-V11"].get("next_try_at")


def test_a_call_back_time_with_a_date_is_kept():
    """'2026-12-19 15:00' looked like a phone number and was masked: the call went at 8 AM, not 3 PM."""
    from weathercall.adapters.sarvam_campaign import scrub
    assert scrub("2026-12-19 15:00") == "2026-12-19 15:00"
    assert scrub("my number is 98765 43210") == "my number is [number removed]"


def test_call_logs_show_one_line_per_farmer_from_queue_to_result(tmp_path):
    from weathercall.server import visit_call_rows
    v, dial, clock = setup(tmp_path)
    who = [{"farmer_id": f, "name": "", "phone": p} for f, p in (("TA-F010", "***3210"), ("TA-F011", "***3210"), ("TA-F020", "***0020"))]
    for eid, kind, fid, cyc in (("EV-V10", "visit_completed", "TA-F010", "C10"), ("EV-A10", "prescription_approved", "TA-F010", "C10"),
                                ("EV-V11", "visit_completed", "TA-F011", "C11"), ("EV-V20", "visit_completed", "TA-F020", "C20")):
        send(v, eid, kind, fid, cyc)
    names = lambda: sorted(r["call_type"] for r in visit_call_rows(v.calls(), who))
    assert names() == ["Observation + Advisory call", "Observation call"]           # queued: two farmers, two logs
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    assert names() == ["Observation + Advisory call", "Observation call"]           # and the same two when done


def test_cancelling_a_retry_cancels_the_other_plots_too(tmp_path):
    v, dial, clock = setup(tmp_path)
    dial.place = lambda phone, lang, var: ProviderCallResult(AttemptStatus.NO_ANSWER, provider_call_id="ATT-1")
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    send(v, "EV-V11", "visit_completed", "TA-F011", "C11")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    v.cancel("EV-A10", "demo")
    assert {r["event_id"]: r["status"] for r in v.calls()} == {"EV-A10": "cancelled", "EV-V11": "cancelled"}


def test_cancel_in_call_logs_cancels_everything_in_that_call(tmp_path):
    """One log covers the visit and the advisory: cancelling it must not leave the visit call to ring by itself."""
    import urllib.request
    from http.server import ThreadingHTTPServer
    from weathercall.server import make_handler
    v, dial, clock = setup(tmp_path)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(v._service, {"*"}, token="T", require_auth=True, visits=v))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    def api(path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", headers={"Authorization": "Bearer T"},
                                     data=None if body is None else json.dumps(body).encode())
        return json.load(urllib.request.urlopen(req, timeout=10))
    try:
        send(v, "EV-V10", "visit_completed", "TA-F010", "C10")
        send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
        [log] = api("/api/calls")
        assert log["call_type"] == "Observation + Advisory call" and log["status"] == "In Queue"
        assert api("/api/calls/EV-V10")["call_id"] == log["call_id"]        # an older link still opens the one log
        api(f"/api/calls/{log['call_id']}/cancel", {"reason": "test"})
        clock.at = SEVEN
        v.run_due_retries(SEVEN)
        assert dial.placed == []
    finally:
        srv.shutdown()


def test_a_farmer_who_hangs_up_at_once_is_not_called_not_reached(tmp_path):
    v, dial, clock = setup(tmp_path)
    dial.outputs = lambda a: {"call_summary": "", "acknowledged": "", "understood": "", "farmer_issue": "", "callback_time": "",
                              "transcript": [{"speaker": "Agent", "text": "Namaste"}]}
    dial.place = lambda phone, lang, var: ProviderCallResult(AttemptStatus.ANSWERED, provider_call_id="ATT-H", duration_s=6)
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    row = {r["event_id"]: r for r in v.calls()}["EV-A10"]
    assert row["status"] == "retrying" and "picked up, but the call ended" in row["next_action"]
    assert "Not reached" not in row["next_action"]


def test_a_good_call_with_plain_advice_is_not_sent_for_follow_up(tmp_path):
    """Every good evening call came back as 'no approved prescription on record' (field test, 18 Dec 2026)."""
    v, dial, clock = setup(tmp_path)
    said = [{"speaker": "Agent", "text": "Water is standing. Use Mancozeb, 2.5 g in 1 litre of water, this evening."},
            {"speaker": "Farmer", "text": "Yes, understood."}]
    dial.outputs = lambda a: {"call_summary": "ok", "acknowledged": "yes", "understood": "yes", "farmer_issue": "", "callback_time": "",
                              "transcript": said}
    asked = []
    v._record_ack91_escalation = lambda **kw: asked.append(kw["reason"])
    send(v, "EV-A10", "prescription_approved", "TA-F010", "C10")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    assert asked == []


def test_an_amount_that_was_not_approved_still_goes_to_the_agronomist():
    from weathercall.visits import _amount_not_approved as wrong
    ok = "Advice: Use Mancozeb 75% WP, 2.5 g per litre of water. Do not water for 2 days."
    say = lambda t: [{"speaker": "Agent", "text": t}]
    assert wrong(say("Use 5 g of Mancozeb per litre."), ok) == "5 g"
    assert wrong(say("Use 2.5 g per litre, and do not water for 2 days."), ok) == ""
    assert wrong([{"speaker": "Farmer", "text": "I used 10 g"}], ok) == ""              # only what the agent said


def test_the_agent_is_not_told_calls_made_to_an_earlier_farmer_with_the_same_id(tmp_path):
    v, _, _ = setup(tmp_path)
    for eid, name in (("OLD", "Somebody Else"), ("MINE", "Ravi Kumar Patil")):
        v.db.execute("INSERT INTO visit_calls(event_id, received_at, updated_at, event_type, farmer_id, farmer_name, status, outcome) "
                     "VALUES(?,?,?,?,?,?,?,?)", (eid, "2026-12-13T10:00:00+05:30", "2026-12-13T10:00:00+05:30", "visit_completed",
                                                 "TA-F010", name, "completed", "Completed"))
    v.db.commit()
    assert len(v._recent_calls("TA-F010", "X", "ravi kumar patil")) == 1


def test_the_last_failed_try_still_says_why(tmp_path):
    v, dial, clock = setup(tmp_path)
    v.max_attempts = 1
    dial.place = lambda phone, lang, var: ProviderCallResult(AttemptStatus.BUSY, provider_call_id="ATT-B")
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    assert "not reached (line busy)" in {r["event_id"]: r for r in v.calls()}["EV-V20"]["next_action"]


def test_no_internet_does_not_use_up_a_try(tmp_path):
    import urllib.error
    v, dial, clock = setup(tmp_path)
    ring, v.max_attempts = dial.place, 1                           # even on the last try
    def down(*a):
        exc = urllib.error.URLError("getaddrinfo failed")
        exc.not_sent = True
        raise exc
    dial.place = down
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    row = {r["event_id"]: r for r in v.calls()}["EV-V20"]
    assert "no internet, the call did not go out" in row["next_action"] and "19:05" in row["next_action"]
    dial.place = ring
    clock.at = datetime(2026, 12, 19, 19, 5, tzinfo=IST)
    v.run_due_retries(clock.at)
    assert {r["event_id"]: r for r in v.calls()}["EV-V20"]["status"] == "completed"


def with_weather(tmp_path, version="31", weather="ok"):
    from types import SimpleNamespace
    clock, dial = Clock(MORNING), SlowDial()
    v = make(tmp_path, dial, Plots(), env={"GATE0_EVENING_CALL_AT": "19:00", "SARVAM_VISIT_APP_VERSION": version}, now=clock)
    v._now = clock
    w = SimpleNamespace(temp_min_c=19, temp_max_c=31, wind_kmh=10, rain_chance_pct=5, humidity_pct=40)
    v._todays_weather = lambda packet: (packet.village, w if weather == "ok" else None)
    send(v, "EV-V20", "visit_completed", "TA-F020", "C20")
    clock.at = SEVEN
    v.run_due_retries(SEVEN)
    return dial.placed[0][1]


def test_todays_weather_goes_with_the_call(tmp_path):
    """'How is the weather?' during an advisory call is answered at once, without asking the server (18 Dec 2026)."""
    said = with_weather(tmp_path)
    assert (said["temp_min_c"], said["temp_max_c"], said["rain_chance_pct"], said["wind_kmh"], said["humidity_pct"]) == \
        ("19", "31", "5", "10", "40") and said["place_name"]


def test_no_weather_never_stops_the_call(tmp_path):
    assert "temp_min_c" not in with_weather(tmp_path, weather="none")


def test_an_agent_too_old_for_the_weather_is_not_sent_it(tmp_path):
    assert "temp_min_c" not in with_weather(tmp_path, version="24")


def test_a_weather_lookup_that_breaks_is_only_no_weather(tmp_path):
    v, _, _ = setup(tmp_path)
    def broken(*a):
        raise RuntimeError("down")
    v._service._locate = broken
    from types import SimpleNamespace
    assert v._weather_variables(SimpleNamespace(place="", village="Halbarga", district="Bidar")) == {}
