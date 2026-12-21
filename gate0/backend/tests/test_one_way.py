"""One-way calls (user, 20 Dec 2026): a custom advisory that is only played, exactly as written. Made-up names only."""
import pytest
from test_evening_call import MORNING, SEVEN, send
from test_visit_calls import Clock, Dial, FakeTrustAI, context, make
from weathercall.adapters.dialers import SarvamVisitDialler, simulated_transcript
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.one_way import TELUGU_PART_CHARS, PlaybackUnavailable, heard_to_the_end, in_one_go, telugu_player_parts

KN_ADVICE = "ನಮಸ್ಕಾರ ರವಿ.\n1. ಯಾವುದೇ ಹಾನಿ ಇಲ್ಲ.\n3. ವೇಳಾಪಟ್ಟಿ ಪಾಲಿಸಿ.\nಶುಭ ದಿನ."


class Phone(Dial):
    live, one_way_version, secs = True, 42, 90

    def place(self, phone, language_name, variables):
        self.placed.append((phone, language_name, dict(variables)))
        return ProviderCallResult(self.status, provider_call_id=f"ATT-{len(self.placed)}", duration_s=self.secs)


def call(tmp_path, dial=None, out=None, **over):
    d = dial or Phone()
    d.out = out if out is not None else {"call_summary": "Played.", "acknowledged": "yes", "understood": "yes"}
    ctx = {**context(), "language": "kn", "prescription_id": "RX-1", "prescription_status": "approved",
           "advisory_kind": "custom", "one_way": True, "prescription_text": "Advice: " + KN_ADVICE, **over}
    v = make(tmp_path, d, FakeTrustAI(ctx), env={"SARVAM_CALL_SCRIPT": "on", "SARVAM_VISIT_IDENTITY": "on"})
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    return next(c for c in v.calls() if c["event_id"].startswith("AC-")), d.placed[0][2], v


def test_one_way_plays_the_text_and_nothing_else(tmp_path):
    row, sent, v = call(tmp_path)
    assert sent["_opening"] == KN_ADVICE and sent["_one_way"] is True            # no greeting, name or goodbye of ours
    assert row["packet"]["one_way"] is True and row["packet"]["script"]["text"] == KN_ADVICE
    assert row["outcome"] == "Completed" and "not known" in row["next_action"]
    assert row["acknowledged"] == "" and row["understood"] == ""                 # never claimed: he was not asked
    assert v._service.confirmed_calls("TA-F001") == 0                             # nobody was asked who picked up


def test_two_way_is_the_default(tmp_path):
    row, sent, v = call(tmp_path, one_way=False)
    assert "_one_way" not in sent and sent["_opening"].endswith("?") and row["packet"]["one_way"] is False
    assert "conversation" not in v._service.app_settings.values()                 # no switch for every call any more


@pytest.mark.parametrize("over", [
    {"advisory_kind": "product", "prescription_text": "1. Neem oil; 2 ml per litre; spray."}])
def test_what_is_never_played_one_way(tmp_path, over):
    row, sent, _ = call(tmp_path, **over)
    assert "_one_way" not in sent and row["packet"]["one_way"] is False


def test_products_and_amounts_are_played_as_approved(tmp_path):
    text = "ನಮಸ್ಕಾರ. Mancozeb 75% WP 2.5 ml per litre ಸಿಂಪಡಿಸಿ. ಧನ್ಯವಾದಗಳು."
    row, sent, _ = call(tmp_path, prescription_text="Advice: " + text)
    assert sent["_opening"] == text and sent["_one_way"] is True and row["packet"]["one_way"] is True


def test_it_is_played_in_the_language_it_was_written_in(tmp_path):
    _, sent, v = call(tmp_path, prescription_text="Advice: Hello. Water less for now.")
    assert sent["_opening"] == "Hello. Water less for now." and v.dialler.placed[0][1] == "English"      # the farmer speaks Kannada


def test_without_the_agent_version_it_goes_two_way(tmp_path):
    d = Phone()
    d.one_way_version = 0
    assert "_one_way" not in call(tmp_path, d)[1]


def test_hanging_up_early_is_called_again(tmp_path):
    d = Phone()
    d.secs = 1
    row, _, _ = call(tmp_path, d)
    assert row["status"] == "retrying" and row["next_try_at"]


def test_what_the_farmer_says_is_not_kept(tmp_path):
    row, _, v = call(tmp_path, out={"call_summary": "s", "acknowledged": "no", "farmer_issue": "Worms in the fruit", "callback_time": "17:00",
                                    "transcript": [{"speaker": "Agent", "text": KN_ADVICE}, {"speaker": "Farmer", "text": "Worms!"}]})
    assert row["outcome"] == "Completed" and row["farmer_issue"] == "" and not row["next_try_at"]     # no escalation, no call back
    assert [t["speaker"] for t in row["transcript"]] == ["Agent"]


class TwoPlots:
    """Two plots of one farmer (same phone): one advisory one-way, the other as usual."""
    def __init__(self, second_one_way=False):
        rx = {"language": "kn", "prescription_id": "RX-1", "prescription_status": "approved", "advisory_kind": "custom"}
        self.ctx = {"TA-F010": context(farmer_id="TA-F010", cycle_id="C10", plot="190/8", observations="Leaf spots", one_way=True,
                                       prescription_text="Advice: " + KN_ADVICE, **rx),
                    "TA-F011": context(farmer_id="TA-F011", cycle_id="C11", plot="190/7", observations="", one_way=second_one_way,
                                       prescription_text="Advice: ನೀರು ಕಡಿಮೆ ಕೊಡಿ.", **rx)}

    def context(self, farmer_id):
        return self.ctx[farmer_id]

    def post_outcome(self, outcome):
        pass


def at_the_set_time(tmp_path, trust, *events):
    d, clock = Phone(), Clock(MORNING)
    v = make(tmp_path, d, trust, now=clock, env={"GATE0_EVENING_CALL_AT": "19:00"})
    for n, (kind, fid) in enumerate(events):
        send(v, f"EV-{n}", kind, fid, "C" + fid[-2:])
    clock.at = SEVEN
    v.run_due_retries()
    return v, [p[2] for p in d.placed]


def test_at_the_set_time_it_is_exact_too_and_covers_the_visit(tmp_path):
    v, sent = at_the_set_time(tmp_path, TwoPlots(), ("visit_completed", "TA-F010"), ("prescription_approved", "TA-F010"))
    assert [s["_opening"] for s in sent] == [KN_ADVICE]                          # what was seen is not joined to it
    rows = {c["event_id"]: c for c in v.calls()}
    assert rows["EV-0"]["status"] == "skipped" and rows["EV-1"]["status"] == "completed"


def test_another_plot_gets_its_own_call_one_after_the_other(tmp_path):
    v, sent = at_the_set_time(tmp_path, TwoPlots(), ("prescription_approved", "TA-F010"), ("prescription_approved", "TA-F011"))
    assert len(sent) == 2 and "_one_way" not in sent[0] and sent[1]["_opening"] == KN_ADVICE
    assert {c["status"] for c in v.calls()} == {"completed"}


def test_two_one_way_plots_are_two_calls(tmp_path):
    _, sent = at_the_set_time(tmp_path, TwoPlots(True), ("prescription_approved", "TA-F010"), ("prescription_approved", "TA-F011"))
    assert sorted(s["_opening"] for s in sent) == sorted([KN_ADVICE, "ನೀರು ಕಡಿಮೆ ಕೊಡಿ."])


ENV = {"SARVAM_ORG_ID": "o", "SARVAM_WORKSPACE_ID": "w", "SARVAM_APP_ID": "main", "SARVAM_APP_VERSION": "43", "SARVAM_CONNECTION_ID": "c",
       "SARVAM_AGENT_PHONE": "+911", "SARVAM_AGENT_API_KEY": "k", "SARVAM_ONE_WAY_APP_ID": "player", "SARVAM_ONE_WAY_APP_VERSIONS": "12"}


class Sarvam:
    """Both agents at Sarvam: what each was sent, and the record of each call under the agent that made it."""
    def __init__(self, d):
        self.sent, self.calls = [], {}
        for x in (d, d.player):
            x._request, x._sleep = self.request, lambda s: None
            x._request_bytes = lambda url: url.encode()

    def request(self, url, body=None):
        if body is not None:
            cfg = body["app_config"]
            self.sent.append(cfg)
            self.calls[f"A{len(self.sent)}"] = (cfg["app_id"], cfg["agent_variables"])
            return {"attempt_id": f"A{len(self.sent)}"}
        app = url.split("/w/")[1].split("/")[0]
        if "/transcripts/" in url:
            return {"messages": [{"role": "assistant", "content": f"said by {app}"}]}
        return {"items": [{"attempt_id": a, "interaction_id": f"I-{a}", "connectivity_status": "connected", "duration_in_seconds": 50,
                           "agent_variables": v} for a, (made_by, v) in self.calls.items() if made_by == app]}


def test_one_way_goes_to_its_own_agent_in_parts_and_is_read_from_there():
    d = SarvamVisitDialler(env=ENV)
    s = Sarvam(d)
    text = "\n".join(["Hello Ravi. " + "This is about your crop. " * 5] + [f"{n}. " + "Check the traps in the field. " * 5 for n in (1, 2, 3)])
    res = d.place("9876543210", "Kannada", {"_opening": text, "_one_way": True, "call_type": "prescription", "farmer_name": "Ravi", "call_ref": "EV-1"})
    said = s.sent[0]["agent_variables"]
    assert (s.sent[0]["app_id"], s.sent[0]["app_version"]) == ("player", 12)
    assert set(said) == {"call_opening", "part_2", "call_ref", "call_style"}       # it knows no other variable
    assert said["call_opening"] + " " + said["part_2"] == " ".join(text.split()) and said["part_2"]       # never empty
    assert res.provider_call_id == "A1" and d.outputs("A1")["transcript"][0]["text"] == "said by player"
    again = SarvamVisitDialler(env=ENV)                                                               # after a restart
    s2 = Sarvam(again)
    s2.calls = s.calls
    assert again.transcript("A1")[0]["text"] == "said by player" and b"/player/recordings/" in again.recording("A1")
    import datetime
    assert again.find_placed("EV-1", datetime.datetime.now(datetime.timezone.utc)).provider_call_id == "A1"
    assert again.outputs("A1")["transcript"][0]["text"] == "said by player"


def test_two_way_and_short_texts():
    d = SarvamVisitDialler(env=ENV)
    s = Sarvam(d)
    d.place("9876543210", "Kannada", {"_opening": "Hello?", "call_type": "prescription"})
    d.place("9876543210", "Kannada", {"_opening": "Hello.", "_one_way": True})
    assert [(c["app_id"], c["app_version"]) for c in s.sent] == [("main", 43), ("player", 12)]
    assert d.transcript("A1")[0]["text"] == "said by main" and d.one_way_version


@pytest.mark.parametrize("over", [{"SARVAM_ONE_WAY_APP_ID": ""}, {"SARVAM_ONE_WAY_APP_VERSIONS": ""}])
def test_not_set_up_means_no_one_way_calls(over):
    assert SarvamVisitDialler(env={**ENV, **over}).one_way_version == 0


def test_how_much_was_heard_and_the_simulated_call():
    text = "x" * 1400                                        # about 100 seconds
    assert heard_to_the_end(text, 90) and not heard_to_the_end(text, 40)
    turns = simulated_transcript({"_one_way": True, "_opening": "The message."})
    assert len(turns) == 1 and turns[0]["text"].endswith("The message.")


def test_an_ended_one_way_call_is_read_at_once():
    """It has no summary, and waiting a minute for one kept the call 'In Call' on the dashboard (20 Dec 2026)."""
    d = SarvamVisitDialler(env=ENV)
    s, waits = Sarvam(d), []
    res = d.place("9876543210", "Kannada", {"_opening": "Hello.", "_one_way": True})
    d.player._sleep = waits.append
    assert d.outputs(res.provider_call_id) == {"transcript": [{"speaker": "Agent", "text": "said by player"}]} and waits == []
    assert len(s.sent) == 1


def test_the_log_says_the_call_ended_while_the_notes_are_read(tmp_path):
    from weathercall.server import visit_call_rows
    seen = []

    class Reading(Phone):
        def place(self, *a):
            seen.append(shown())
            return super().place(*a)

        def outputs(self, attempt_id):
            seen.append(shown())
            return super().outputs(attempt_id)
    v = make(tmp_path, Reading(), FakeTrustAI())
    shown = lambda: next(r["disposition"] for r in visit_call_rows(v.calls(), []) if r["status"] == "In Call")
    v.place_by_hand("TA-F001", "visit_acknowledgement", "TA-C001", "V-1", "Chetan Dabke")
    assert "ended" not in seen[0] and seen[1].startswith("Call ended")


@pytest.mark.parametrize("text, last", [
    ("Hello.\n1. Give 2.5 ml.\n\nThank you.", "Thank you."), ("Hello. 1. Spray. 2. Wait 3. days", "2. Wait 3. days"),
    ("no full stop here", "here"), ("Hello.", "")])
def test_the_last_sentence_is_said_last_and_ends_the_call(text, last):
    said, end = in_one_go(text)
    assert end == last and " ".join(f"{said} {end}".split()) == " ".join(text.split())


TE_SHORT = "నమస్కారం పరీక్ష గారూ. ధన్యవాదాలు."
TE_LONG = "\n".join([
    "నమస్కారం పరీక్ష గారూ. రెండు పుచ్చకాయ పొలాల గురించి చెబుతున్నాను.",
    "1. మొదటి పొలంలో తీగలు సమానంగా పెరుగుతున్నాయి. కొత్త ఆకులు ఆరోగ్యంగా ఉన్నాయి. ఆకుల కింద కొత్త గుర్తులు ఉన్నాయేమో చూడండి.",
    "3. రెండవ పొలంలో కొన్ని మొక్కలు ఇంకా చిన్నగా ఉన్నాయి. కొత్తగా పసుపు రంగు కనిపిస్తే ఆ చోటును గుర్తుపెట్టుకోండి.",
    "4. వర్షం తర్వాత పొలంలోని రెండు చివరలను పరిశీలించండి. కొత్త మార్పు కనిపిస్తే అదే రోజు ఫోటో తీసి పొలం పేరుతో పంపండి.",
    "5. ఈ రెండు పొలాల వివరాలను వేరుగా నమోదు చేయండి. ఏ వరుసలో మార్పు మొదలైందో గమనించి ఆ వివరాలను కూడా పంపండి.",
    "మీ సమయానికి ధన్యవాదాలు. మీ రోజు శుభంగా గడవాలి.",
])
TE_VERSIONS = {"SARVAM_TELUGU_ONE_WAY_APP_VERSIONS": "12,13,14,10,11"}


def test_long_telugu_is_bounded_without_losing_or_reordering_words():
    assert len(in_one_go(TE_LONG)[0]) > TELUGU_PART_CHARS
    parts = telugu_player_parts(TE_LONG)
    assert 3 <= len(parts) <= 6
    assert all(0 < len(p) <= TELUGU_PART_CHARS for p in parts)
    assert " ".join(parts).split() == TE_LONG.split()  # includes the authority's original numbering and ending


def test_long_telugu_sentence_splits_at_whitespace_without_cutting_words():
    words = ("పొలాన్ని పరిశీలించండి " * 33).strip()
    parts = telugu_player_parts(words)
    assert 3 <= len(parts) <= 6
    assert all(len(p) <= TELUGU_PART_CHARS for p in parts)
    assert " ".join(parts) == words


def test_unplayable_telugu_is_rejected_instead_of_truncated():
    with pytest.raises(PlaybackUnavailable, match="too long"):
        telugu_player_parts(("పొలం " * 450).strip())
    with pytest.raises(PlaybackUnavailable, match="word .*too long"):
        telugu_player_parts("పొలం" * 110)
    with pytest.raises(PlaybackUnavailable, match="nonempty closing segment"):
        telugu_player_parts("ధన్యవాదాలు.")


def test_telugu_payload_uses_bounded_version_and_short_scripts_stay_on_current_player():
    d = SarvamVisitDialler(env={**ENV, **TE_VERSIONS})
    s = Sarvam(d)
    for text in (TE_LONG, TE_SHORT):
        d.place("9876543210", "Telugu", {"_opening": text, "_one_way": True, "call_ref": "EV-TE"})

    long, short = s.sent
    parts = telugu_player_parts(TE_LONG)
    assert long["app_id"] == "player" and long["app_version"] == [12, 13, 14, 10, 11][len(parts) - 2]
    assert long["app_overrides"] == {"initial_language_name": "Telugu", "initial_bot_message": parts[0]}
    assert long["agent_variables"] == {"call_opening": parts[0], "call_style": "one_way", "call_ref": "EV-TE",
                                       **{f"part_{i}": p for i, p in enumerate(parts[1:], 2)}}
    assert short["app_version"] == 12 and short["agent_variables"]["part_2"] == "ధన్యవాదాలు."


@pytest.mark.parametrize("over", [{}, {"SARVAM_TELUGU_ONE_WAY_APP_VERSIONS": "12,broken,14,10,11"},
                                   {"SARVAM_ONE_WAY_APP_ID": ""}])
def test_unavailable_telugu_playback_has_no_dial_or_retry_from_the_visit_entry_point(tmp_path, over):
    d = SarvamVisitDialler(env={**ENV, **over})
    sent = []
    for a in (d, d.player):
        if a is not None:
            a._request = lambda *req: sent.append(req)
    ctx = {**context(), "language": "te", "prescription_id": "RX-1", "prescription_status": "approved",
           "advisory_kind": "custom", "one_way": True, "prescription_text": "Advice: " + TE_LONG}
    v = make(tmp_path, d, FakeTrustAI(ctx))
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    row = next(c for c in v.calls() if c["event_id"].startswith("AC-"))
    assert not sent and row["status"] == "failed" and not row["next_try_at"]
    assert row["attempts"] == 0 and "No call was placed" in row["next_action"]
    assert row["packet"]["script"]["text"] == TE_LONG


def test_approved_telugu_advisory_uses_one_multipart_request_from_call_now(tmp_path):
    d = SarvamVisitDialler(env={**ENV, **TE_VERSIONS})
    s = Sarvam(d)
    ctx = {**context(), "language": "kn", "prescription_id": "RX-1", "prescription_status": "approved",
           "advisory_kind": "custom", "one_way": True, "prescription_text": "Advice: " + TE_LONG}
    v = make(tmp_path, d, FakeTrustAI(ctx))
    v.place_by_hand("TA-F001", "prescription", "TA-C001", "RX-1", "Chetan Dabke")
    row = next(c for c in v.calls() if c["event_id"].startswith("AC-"))
    assert len(s.sent) == 1 and row["call_id"] == "A1"
    assert row["packet"]["script"]["text"] == TE_LONG and row["packet"]["one_way"]
    cfg = s.sent[0]
    assert cfg["app_id"] == "player" and cfg["app_overrides"]["initial_language_name"] == "Telugu"
    parts = [cfg["agent_variables"]["call_opening"],
             *(cfg["agent_variables"][f"part_{i}"] for i in range(2, len(telugu_player_parts(TE_LONG)) + 1))]
    assert " ".join(parts).split() == TE_LONG.split()


def test_evening_telugu_one_way_with_no_player_never_falls_back(tmp_path):
    d = SarvamVisitDialler(env={**ENV, "SARVAM_ONE_WAY_APP_ID": ""})
    sent = []
    d._request = lambda *req: sent.append(req)
    ctx = {**context(farmer_id="TA-F010", cycle_id="C10"), "language": "te", "prescription_id": "RX-1",
           "prescription_status": "approved", "advisory_kind": "custom", "one_way": True,
           "prescription_text": "Advice: " + TE_LONG}
    clock = Clock(MORNING)
    v = make(tmp_path, d, FakeTrustAI(ctx), now=clock, env={"GATE0_EVENING_CALL_AT": "19:00"})
    send(v, "EV-TE", "prescription_approved", "TA-F010", "C10")
    clock.at = SEVEN
    assert v.run_due_retries() == 0
    row = next(c for c in v.calls() if c["event_id"] == "EV-TE")
    assert not sent and row["status"] == "failed" and "No call was placed" in row["next_action"]
