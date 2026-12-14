"""Tests for call recording retrieval (Sarvam Analytics proxy and /api/calls/<id>/recording)."""
import io
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

from weathercall.adapters.dialers import MockDialler, SarvamDialler
from weathercall.adapters.mailer import RecordingMailer
from weathercall.contracts import AttemptStatus, ProviderCallResult
from weathercall.server import make_handler
from weathercall.service import DashboardService
from weathercall.visits import VisitCalls

from test_visit_calls import FakeTrustAI, SECRET, T0, event
WAV_BYTES = b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00data\x00\x00\x00\x00"


class _FakeResp:
    def __init__(self, payload: bytes):
        self._buf = io.BytesIO(payload)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self._buf

    def __exit__(self, *args):
        return False


def _sarvam_env():
    return {
        "GATE0_TELEPHONY": "sarvam_agent",
        "SARVAM_ORG_ID": "org1",
        "SARVAM_WORKSPACE_ID": "ws1",
        "SARVAM_APP_ID": "app1",
        "SARVAM_CONNECTION_ID": "conn1",
        "SARVAM_AGENT_PHONE": "+919000000000",
        "SARVAM_AGENT_API_KEY": "secret-key",
    }


def test_sarvam_dialler_fetches_wav_recording_by_interaction_id():
    requests = []

    def fake_open(req, timeout=None):
        requests.append((req.full_url, req.headers.get("X-api-key")))
        if "/attempts?" in req.full_url:
            return _FakeResp(json.dumps({
                "items": [{"attempt_id": "ATT-99", "interaction_id": "20261207/rec-1"}]
            }).encode())
        if "/recordings/20261207%2Frec-1" in req.full_url:
            return _FakeResp(WAV_BYTES)
        raise urllib.error.HTTPError(req.full_url, 404, "not found", {}, io.BytesIO(b""))

    d = SarvamDialler(env=_sarvam_env(), opener=fake_open, sleep=lambda _: None, now=lambda: T0)
    data = d.recording("ATT-99")
    assert data == WAV_BYTES
    assert len(requests) == 2
    assert requests[0][1] == "secret-key"
    assert requests[1][0] == "https://apps.sarvam.ai/api/analytics/v1/org1/ws1/app1/recordings/20261207%2Frec-1"
    assert d.recording("SIM-completed") is None


def test_sarvam_dialler_returns_none_when_recording_not_found():
    def fake_open(req, timeout=None):
        if "/attempts?" in req.full_url:
            return _FakeResp(json.dumps({"items": [{"attempt_id": "ATT-404", "interaction_id": "20261207/none"}]}).encode())
        raise urllib.error.HTTPError(req.full_url, 404, "not found", {}, io.BytesIO(b""))

    d = SarvamDialler(env=_sarvam_env(), opener=fake_open, sleep=lambda _: None, now=lambda: T0)
    assert d.recording("ATT-404") is None
    assert MockDialler().recording("ATT-1") is None


class _RecordingVisitDial:
    mode = "Sarvam (visit agent)"
    live = True

    def __init__(self, wav: bytes | None = WAV_BYTES):
        self._wav = wav

    def place(self, phone, language_name, variables):
        return ProviderCallResult(AttemptStatus.ANSWERED, provider_call_id="ATT-V-REC", duration_s=38)

    def outputs(self, attempt_id):
        return {"call_summary": "Answered", "acknowledged": "yes", "farmer_issue": "", "callback_time": ""}

    def recording(self, attempt_id):
        return self._wav if attempt_id == "ATT-V-REC" else None


class _RecordingWeatherDial:
    mode = "Sarvam"
    live = True

    def __init__(self, wav: bytes | None = WAV_BYTES):
        self._wav = wav

    def place(self, phone, language_name, variables):
        return ProviderCallResult(AttemptStatus.ANSWERED, provider_call_id="ATT-W-REC", duration_s=38)

    def outputs(self, attempt_id):
        return {"call_summary": "Answered", "understood_weather": "yes", "callback_time": "", "stop_calls_requested": "no"}

    def recording(self, attempt_id):
        return self._wav if attempt_id == "ATT-W-REC" else None


def test_http_recording_endpoint_streams_wav_handles_simulated_and_checks_auth(tmp_path):
    # Live provider call with WAV bytes
    s_live = DashboardService(str(tmp_path / "live.db"), env={"GATE0_WEATHER": "mock"}, now=lambda: T0,
                              dialler=_RecordingWeatherDial(), mailer=RecordingMailer())
    s_live.add_farmer({"farmer_id": "F-LIVE", "farmer_name": "Live Farmer", "phone_number": "9000000010",
                       "preferred_language": "Kannada", "village": "Mandya", "district": "Mandya",
                       "state": "Karnataka", "call_consent": "Yes", "active": "Yes"})
    s_live.fire_one("F-LIVE", T0.date(), kind="daily")
    live_cid = [c for c in s_live.calls() if c["farmer_id"] == "F-LIVE"][0]["call_id"]

    # Simulated weather call (MockDialler)
    s_sim = DashboardService(str(tmp_path / "sim.db"), env={"GATE0_WEATHER": "mock"}, now=lambda: T0,
                             mailer=RecordingMailer())
    s_sim.add_farmer({"farmer_id": "F-SIM", "farmer_name": "Sim Farmer", "phone_number": "9000000011",
                      "preferred_language": "Kannada", "village": "Mandya", "district": "Mandya",
                      "state": "Karnataka", "call_consent": "Yes", "active": "Yes"})
    s_sim.fire_one("F-SIM", T0.date(), kind="daily")
    sim_cid = [c for c in s_sim.calls() if c["farmer_id"] == "F-SIM"][0]["call_id"]

    v = VisitCalls(
        s_live,
        env={"TRUST_AI_WEBHOOK_SECRET": SECRET, "GATE0_VISIT_CALL_DELAY_HOURS": "0"},
        dialler=_RecordingVisitDial(),
        trust_ai=FakeTrustAI(),
        background=False,
    )
    body, sig = event(event_id="EV-REC-1")
    assert v.handle_event(body, sig)[0] == 202

    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s_live, {"*"}, token="DASH", require_auth=True, visits=v))
    srv_sim = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(s_sim, {"*"}, token="DASH", require_auth=True))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=srv_sim.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    base_sim = f"http://127.0.0.1:{srv_sim.server_address[1]}"
    try:
        with pytest.raises(urllib.error.HTTPError) as unauth:
            urllib.request.urlopen(base + f"/api/calls/{live_cid}/recording")
        assert unauth.value.code == 401

        with pytest.raises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(urllib.request.Request(
                base + "/api/calls/NO-SUCH-CALL/recording",
                headers={"X-API-Token": "DASH"},
            ))
        assert missing.value.code == 404

        with urllib.request.urlopen(urllib.request.Request(
            base + f"/api/calls/{live_cid}/recording",
            headers={"X-API-Token": "DASH"},
        )) as r:
            assert r.status == 200
            assert "audio/wav" in r.headers.get("Content-Type", "")
            assert r.read() == WAV_BYTES

        with urllib.request.urlopen(urllib.request.Request(
            base + "/api/calls/EV-REC-1/recording",
            headers={"X-API-Token": "DASH"},
        )) as r:
            assert r.status == 200
            assert "audio/wav" in r.headers.get("Content-Type", "")
            assert r.read() == WAV_BYTES

        with urllib.request.urlopen(urllib.request.Request(
            base_sim + f"/api/calls/{sim_cid}/recording",
            headers={"X-API-Token": "DASH"},
        )) as r:
            assert r.status == 200
            payload = json.load(r)
            assert payload["available"] is False and "Simulated" in payload["reason"]
    finally:
        srv.shutdown()
        srv.server_close()
        srv_sim.shutdown()
        srv_sim.server_close()
