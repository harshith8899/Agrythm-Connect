"""What was said on a call that keeps no transcript (every incoming call): asked from Sarvam when its details are opened, with the
reason when it cannot be shown (user, 19 Dec 2026). Made-up calls."""
import io
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from test_callback_in import Dial, make, rings
from weathercall.adapters.dialers import SarvamDialler
from weathercall.server import create_session_token, make_handler

ENV = {"SARVAM_API_KEY": "k", "SARVAM_ORG_ID": "o", "SARVAM_WORKSPACE_ID": "w", "SARVAM_APP_ID": "weather", "SARVAM_APP_VERSION": "1",
       "SARVAM_CONNECTION_ID": "c", "SARVAM_AGENT_PHONE": "+918000000000", "SARVAM_VISIT_APP_ID": "advisory"}
TURNS = [{"speaker": "Agent", "text": "Namaste"}, {"speaker": "Farmer", "text": "Okay"}]


def dialler(answers):
    def opener(req, timeout=None):
        for part, reply in answers.items():
            if part in req.full_url:
                if isinstance(reply, int):
                    raise urllib.error.HTTPError(req.full_url, reply, "x", {}, io.BytesIO(b"{}"))
                return io.BytesIO(json.dumps(reply).encode() if isinstance(reply, dict) else reply)
        raise AssertionError(req.full_url)
    return SarvamDialler(env=ENV, opener=opener)


def test_a_call_to_the_line_is_looked_up_under_every_agent_that_can_have_answered_it():
    said = {"messages": [{"role": "assistant", "content": "Namaste"}, {"role": "user", "content": "I am on 9000000001"}]}
    d = dialler({"/weather/transcripts/": 404, "/advisory/transcripts/": said, "/weather/recordings/": 404, "/advisory/recordings/": b"RIFF"})
    turns = d.transcript("20261219/a-1")
    assert [t["speaker"] for t in turns] == ["Agent", "Farmer"] and "9000000001" not in turns[1]["text"]
    assert d.recording("20261219/a-1") == b"RIFF"
    assert dialler({"/transcripts/": 404}).transcript("20261219/a-1") == []
    with pytest.raises(urllib.error.HTTPError):
        dialler({"/transcripts/": 500}).transcript("20261219/a-1")


@pytest.fixture
def page(tmp_path):
    d = Dial()
    s, _ = make(tmp_path, d)
    rings(d, last4="9999", attempt_id="20261115/unknown-1")                    # nobody we know
    s.sync_inbound()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s, {"*"}, token="T", require_auth=True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def get(what="transcript", signed=True):
        head = {"X-API-Token": "T", **({"Authorization": f"Bearer {create_session_token('demo')}"} if signed else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    f"http://127.0.0.1:{srv.server_address[1]}/api/calls/IN-20261115%2Funknown-1/{what}", headers=head), timeout=20) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    yield d, get
    srv.shutdown()
    srv.server_close()


def test_an_incoming_call_shows_what_was_said_and_its_english(page):
    d, get = page
    asked = []
    d.transcript = lambda a: asked.append(a) or TURNS
    assert get(signed=False)[0] == 401
    assert get() == (200, {"available": True, "turns": TURNS, "reason": "", "failed": False})
    assert [t["text"] for t in get("translation")[1]["turns"]] == ["Namaste", "Okay"]
    assert asked == ["20261115/unknown-1"]                                    # asked from Sarvam once


def test_when_it_cannot_be_shown_the_reason_is_given(page):
    d, get = page

    def broken(a):
        raise urllib.error.HTTPError("https://x/9000000001", 503, "9000000001", {}, io.BytesIO(b"{}"))
    d.transcript = broken
    out = get()[1]
    assert out["failed"] and "could not be loaded from Sarvam" in out["reason"] and "503" in out["reason"] and "9000000001" not in out["reason"]
    d.transcript = lambda a: []
    assert get()[1]["failed"] and "has no transcript" in get()[1]["reason"]
    del d.transcript
    assert "simulated" in get()[1]["reason"] and not get()[1]["failed"]
