"""Dialers for the dashboard service: place one call for one farmer and read back what the agent recorded.

- MockDialler: no network, results are marked simulated.
- SarvamDialler: a real call through Sarvam's instant-outbound API. It sends the farmer's weather and the current date
  and time as the agent's variables; the agent opens with its own intro, so no opening message is sent. After the call
  it reads the agent's output variables and the transcript (phone-like numbers masked).

make_dialler() picks Sarvam when GATE0_TELEPHONY=sarvam_agent and the Sarvam settings are complete, else the mock,
and says why, so the dashboard can show which one is live.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from ..call_openings import call_opening
from ..contracts import AttemptStatus, ProviderCallResult
from ..one_way import MAX_PLAYER_PARTS, PlaybackUnavailable, in_one_go, telugu_player_parts
from .mock import MockTelephony
from .sarvam_agent import BASE, OFFLINE, SarvamAgentTelephony, _result_from, is_test_call, to_e164
from .sarvam_campaign import scrub

def _strip_quoted(text: str) -> str:
    """Quoted values in an error message could be a farmer's details: they are replaced."""
    return re.sub(r"""(['"]).*?\1""", "'...'", text or "")


class SarvamHTTPError(RuntimeError):
    """Sarvam answered a cohort push with an error. safe_text is the HTTP code and Sarvam's error code, never its message
    (a message can quote a phone number)."""

    def __init__(self, safe_text: str):
        super().__init__(safe_text)
        self.safe_text = safe_text


def _multipart(fields: dict, files: dict) -> tuple[bytes, str]:
    """A multipart/form-data body (standard library only). fields: name -> text; files: name -> (file name, type, bytes)."""
    boundary = uuid.uuid4().hex
    crlf = b"\r\n"
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(f'--{boundary}'.encode() + crlf + f'Content-Disposition: form-data; name="{name}"'.encode() + crlf + crlf + str(value).encode() + crlf)
    for name, (filename, ctype, data) in files.items():
        parts.append(f'--{boundary}'.encode() + crlf + f'Content-Disposition: form-data; name="{name}"; filename="{filename}"'.encode() + crlf
                     + f'Content-Type: {ctype}'.encode() + crlf + crlf + data + crlf)
    parts.append(f'--{boundary}--'.encode() + crlf)
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


OUTPUT_VARS = ("call_summary", "callback_time", "understood_weather", "stop_calls_requested")


class MockDialler:
    mode = "mock (simulated)"
    live = False

    def place(self, phone, language_name, variables) -> ProviderCallResult:
        import dataclasses
        import uuid
        res = MockTelephony().place_call(phone, "mock")
        # its own id for every simulated call: the same phone rung again (visit, then advisory, then the spray check)
        # must not share one, or the calls show each other's details (field test, 18 Dec 2026)
        return dataclasses.replace(res, provider_call_id=f"mock-{uuid.uuid4().hex[:12]}")

    def find_call(self, phone, start, end):
        return None                                  # simulated calls leave no record anywhere else

    inbound_ready = False                            # no inbound line in simulation

    def push_inbound_many(self, entries, cohort_name) -> list[str]:
        return []

    def find_inbound_calls(self, start, end, known_ids):
        return []

    def outputs(self, attempt_id: str) -> dict:
        return {"call_summary": "(simulated) the farmer heard the weather update and said they understood.",
                "callback_time": "", "understood_weather": "yes", "stop_calls_requested": "no",
                "transcript": [{"speaker": "Agent", "text": "(simulated call, no real conversation)"}]}

    def recording(self, attempt_id: str) -> bytes | None:
        return None


class SarvamDialler(SarvamAgentTelephony):
    mode = "Sarvam"
    live = True
    output_vars = OUTPUT_VARS                            # the agent's output variables to read back after a call

    def __init__(self, env: dict | None = None, **kw):
        super().__init__(env=env, **kw)
        e = env if env is not None else os.environ
        # one-way calls have an agent of their own, which only plays the text (20 Dec 2026)
        self.player = None
        app, version = (e.get("SARVAM_ONE_WAY_APP_ID") or "").strip(), str(e.get("SARVAM_ONE_WAY_APP_VERSIONS") or "").split(",")[0].strip()
        if app and app != self.app and version.isdigit():
            self.player = SarvamPlayer(env={**e, "SARVAM_APP_ID": app, "SARVAM_APP_VERSION": version}, **kw)
            variants = [part.strip() for part in str(e.get("SARVAM_TELUGU_ONE_WAY_APP_VERSIONS") or "").split(",") if part.strip()]
            if len(variants) == 1 and re.fullmatch(r"[1-9][0-9]*", variants[0]):
                # One committed player version can declare every part_2..part_20 variable.
                self.player.telugu_versions = (int(variants[0]),) * (MAX_PLAYER_PARTS - 1)
            elif len(variants) == MAX_PLAYER_PARTS - 1 and all(re.fullmatch(r"[1-9][0-9]*", part) for part in variants):
                self.player.telugu_versions = tuple(map(int, variants))
        self._played: set[str] = set()                       # the calls it placed or found again
        self.inbound_deployment = (e.get("SARVAM_INBOUND_DEPLOYMENT_ID") or "").strip()   # the inbound deployment farmers call back on
        # ACK-114: the agent that answers the line (the advisory agent once the line is moved to it); its calls, notes
        # and recordings are read from that agent, with the advisory notes as well as the weather ones
        self.inbound_app = (e.get("SARVAM_INBOUND_APP_ID") or "").strip() or self.app
        # whose records a call to the line can be under: the line may have been moved from one agent to another since
        self.line_apps = tuple(dict.fromkeys(a for a in (self.inbound_app, (e.get("SARVAM_VISIT_APP_ID") or "").strip(), self.app) if a))

    @property
    def one_way_version(self) -> int:
        """Not 0 when one-way calls can be placed."""
        return getattr(getattr(self, "player", None), "app_version", 0)

    @property
    def inbound_ready(self) -> bool:
        return bool(self.inbound_deployment)

    def push_inbound_many(self, entries, cohort_name) -> list[str]:
        """Tells the inbound deployment which numbers may ring and what to say to each: Sarvam matches a caller by number
        (a cohort of known callers) and starts the agent with that person's variables. entries: dicts with phone, fid,
        language_name and variables. Sent as one CSV cohort upload (POST .../deployments/{id}/cohorts/upload): Sarvam refuses
        the JSON 'stream' route for deployments with 'User Identifier is not supported' even when no identifier is sent (found
        23 Nov), while the upload is accepted. Returns the cohort id."""
        if not self.inbound_ready:
            raise RuntimeError("SARVAM_INBOUND_DEPLOYMENT_ID is not set")
        url = f"{BASE}/scheduling/v1/orgs/{self.org}/workspaces/{self.ws}/deployments/{self.inbound_deployment}/cohorts/upload"
        rows, seen = [], set()
        for e in entries:
            try:
                phone = to_e164(e["phone"])
            except ValueError:                              # a number that cannot be dialled is left out, not the whole list
                continue
            if phone in seen:                               # two farmers on one number: the line can know only one of them
                continue
            seen.add(phone)
            rows.append((phone, e["language_name"], e["variables"], str(e.get("opening") or "")))
        if not rows:
            return []
        names = sorted({k for _, _, v, _ in rows for k in v})           # the agent's variable names, one CSV column each
        with_opening = all(o for _, _, _, o in rows)                    # a blank opening would silence the greeting: all or none
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["phone", "language", *names, *(["opening"] if with_opening else [])])
        for phone, language, variables, opening in rows:
            writer.writerow([phone, language, *[str(variables.get(k, "")) for k in names], *([opening] if with_opening else [])])
        transformation = {"phone_number": {"column_name": "phone", "country_code": "IN"},
                          "app_variables": {k: {"column_name": k} for k in names},
                          "app_overrides": {"initial_language_name": {"column_name": "language"},
                                            **({"initial_bot_message": {"column_name": "opening"}} if with_opening else {})}}
        body, content_type = _multipart({"name": cohort_name[:50]}, {
            "cohort_file": ("cohort.csv", "text/csv", out.getvalue().encode("utf-8")),
            "cohort_transformation_file": ("transformation.json", "application/json", json.dumps(transformation).encode("utf-8"))})
        req = urllib.request.Request(url, data=body, method="POST", headers={"X-API-Key": self._key, "Content-Type": content_type})
        try:
            with self._open(req, timeout=60) as resp:
                return [str(json.load(resp).get("cohort_id", ""))]
        except urllib.error.HTTPError as exc:
            code, message = "", ""
            try:
                err = json.load(exc).get("error") or {}
                code, message = str(err.get("code", "")), str(err.get("message") or "")
                details = (err.get("data") or {}).get("details")        # Sarvam puts the real reason here
                if isinstance(details, str) and details:
                    message = f"{message} {details}".strip() if message else details
                elif isinstance(details, (list, dict)) and details:
                    message = f"{message} {json.dumps(details)}".strip()
            except Exception:
                pass
            detail = f"HTTP {exc.code} {code}".strip()
            if message:             # Sarvam's own words say which field it did not like; digits and quoted values are masked
                detail += ": " + _strip_quoted(scrub(message))[:140]
            raise SarvamHTTPError(f"{detail[:170]} [upload columns: {', '.join(['phone', 'language', *names, *(['opening'] if with_opening else [])])}]") from None

    def find_inbound_calls(self, start, end, known_ids):
        """Connected calls between start and end that are not ours (not in known_ids): farmers ringing the line. Returns
        (last 4 digits of the caller, result, when it ended in UTC, SHA-256 of the caller's +91 number as Sarvam gives it),
        oldest first. The hash identifies a caller exactly without handling the number; the last 4 digits are only a fallback."""
        found, offset = [], 0
        while True:
            q = urllib.parse.urlencode({"start_datetime": start.astimezone(timezone.utc).isoformat(timespec="seconds"),
                                        "end_datetime": end.astimezone(timezone.utc).isoformat(timespec="seconds"),
                                        "limit": 1000, "offset": offset, "sort_by": "attempted_at"})
            page = self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{self.inbound_app}/attempts?{q}")
            for item in page.get("items", []):
                # Only incoming calls to the line should be returned; ignore outbound calls placed to farmers
                direction = (item.get("channel_direction") or "").lower().strip()
                if (direction and direction != "inbound") or is_test_call(item):
                    continue                                # a test chat was logged as "not a registered farmer" (10 Dec)
                # a call to the line has the same attempt_id ("NO_JOB_ID") every time: it is known by its interaction id
                call_id = (item.get("interaction_id") if direction == "inbound"
                           else item.get("attempt_id") or item.get("interaction_id")) or ""
                if not call_id or call_id in known_ids:
                    continue
                result = _result_from(item, call_id)
                if result is None or result.status.value != "answered":
                    continue
                began = datetime.fromisoformat(str(item["attempted_at"]).replace("Z", "")).replace(tzinfo=timezone.utc)
                last4 = re.sub(r"\D", "", str(item.get("user_contact_masked") or ""))[-4:]
                found.append((last4, result, began + timedelta(seconds=result.duration_s or 0), str(item.get("user_contact_hashed") or "")))
            if not page.get("next_page_uri"):
                return found
            offset += 1000

    def find_placed(self, call_ref: str, since) -> ProviderCallResult | None:
        """The call we placed with this reference (the agent's variable call_ref) at about that time: for a call that was on
        the phone when our server restarted. None: Sarvam has no such call, or it is not over yet."""
        q = urllib.parse.urlencode({"start_datetime": (since - timedelta(minutes=2)).astimezone(timezone.utc).isoformat(timespec="seconds"),
                                    "end_datetime": (since + timedelta(minutes=45)).astimezone(timezone.utc).isoformat(timespec="seconds"),
                                    "limit": 500})
        for item in self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{self.app}/attempts?{q}").get("items", []):
            said = item.get("agent_variables")
            if isinstance(said, str):
                try:
                    said = json.loads(said)
                except ValueError:
                    said = {}
            if call_ref and not is_test_call(item) and (said or {}).get("call_ref") == call_ref:
                call_id = str(item.get("attempt_id") or item.get("job_id") or item.get("interaction_id") or "")
                return _result_from(item, call_id)
        found = self.player.find_placed(call_ref, since) if getattr(self, "player", None) is not None else None
        if found is not None:
            self._played.add(found.provider_call_id)
        return found

    def place(self, phone, language_name, variables) -> ProviderCallResult:
        started = self._now()
        variables = dict(variables)
        opening = str(variables.pop("_opening", "") or "").strip()      # not an agent variable: the call's own greeting
        if variables.pop("_one_way", False):
            if self.player is None:
                raise PlaybackUnavailable("The one-way player is not configured. No call was placed.")
            res = self.player.play(phone, language_name, opening, variables.get("call_ref") or "")
            self._played.add(res.provider_call_id)
            return res
        overrides = {"initial_language_name": language_name, **({"initial_bot_message": opening} if opening else {})}
        if opening:
            # Sarvam says the agent's own per-language greeting, not initial_bot_message, and the advisory agent's greeting
            # was the incoming-line one. Since agent v27 that greeting is {{call_opening}}, filled here (13 Dec 2026)
            variables["call_opening"] = opening
        created = self._request(f"{BASE}/outbounds/v1/orgs/{self.org}/workspaces/{self.ws}/outbounds", {
            "app_config": {
                "app_id": self.app, "app_version": self.app_version,
                "connection_config": {"connection_id": self.connection_id, "agent_phone_number": self.agent_phone},
                "agent_variables": variables,
                "app_overrides": overrides,
            },
            "user_config": {"user_phone_number": to_e164(phone)},
        })
        return self._wait_for_outcome(created["attempt_id"], started)

    def outputs(self, attempt_id: str) -> dict:
        """The agent's output variables (Sarvam fills them a little after the call ends) and the transcript."""
        if attempt_id in getattr(self, "_played", ()):
            return self.player.outputs(attempt_id)
        incoming = "/" in attempt_id                         # a call to the line is known by its interaction id (YYYYMMDD/...)
        key = "interaction_id" if incoming else "attempt_id"
        app = self.inbound_app if incoming else self.app
        names = tuple(dict.fromkeys((*self.output_vars, *VISIT_OUTPUT_VARS))) if app != self.app else self.output_vars
        filters = json.dumps([{"field": key, "operator": "equals", "value": attempt_id}])
        seen: dict = {}
        for _ in range(20):                              # up to a minute, looking every 3 s so the notes show as soon as they are in
            q = urllib.parse.urlencode({
                "start_datetime": (self._now() - timedelta(hours=24)).isoformat(timespec="seconds"),     # a call found again after a restart too
                "end_datetime": (self._now() + timedelta(minutes=5)).isoformat(timespec="seconds"),
                "filter_conditions": filters, "limit": 5})
            try:
                items = self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{app}/attempts?{q}").get("items", [])
            except urllib.error.HTTPError:
                raise
            except OFFLINE:                                 # no internet for a moment: what was said is still at Sarvam
                self._sleep(self.poll_every(3))
                continue
            item = next((i for i in items if i.get(key) == attempt_id), {})
            seen = item or seen
            got = {k: scrub((item.get("agent_variables") or {}).get(k)) for k in names}
            if got.get("call_summary"):
                got["transcript"] = self._transcript(item.get("interaction_id"), app)
                return got
            self._sleep(self.poll_every(3))
        if seen.get("interaction_id"):                      # a short call with no summary still has what was said (13 Dec 2026)
            got = {k: scrub((seen.get("agent_variables") or {}).get(k)) for k in names}
            got["transcript"] = self._transcript(seen.get("interaction_id"), app)
            return got
        return {}

    def _transcript(self, interaction_id: str | None, app: str = "") -> list[dict]:
        if not interaction_id:
            return []
        try:
            iid = urllib.parse.quote(interaction_id, safe="")
            data = self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{app or self.app}/transcripts/{iid}")
        except Exception:
            return []
        return [{"speaker": "Agent" if m.get("role") == "assistant" else "Farmer", "text": scrub(m.get("content") or "")}
                for m in data.get("messages") or [] if m.get("content")]

    def transcript(self, attempt_id: str) -> list[dict]:
        """What was said on one call, asked from Sarvam now. [] when Sarvam has nothing; an error is raised, so that the page
        can say why it failed (outputs() reads it once, right after the call, and hides errors)."""
        iid = self._interaction_id(attempt_id)
        if not iid and getattr(self, "player", None) is not None:
            return self.player.transcript(attempt_id)
        for app in (self.line_apps if "/" in str(attempt_id or "") else (self.app,)) if iid else ():
            try:
                data = self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{app}/transcripts/{urllib.parse.quote(iid, safe='')}")
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    continue
                raise
            turns = [{"speaker": "Agent" if m.get("role") == "assistant" else "Farmer", "text": scrub(m.get("content") or "")}
                     for m in data.get("messages") or [] if m.get("content")]
            if turns:
                return turns
        return []

    def _interaction_id(self, attempt_id: str) -> str:
        """Resolves a Sarvam attempt_id (or returns an existing YYYYMMDD/... interaction_id)."""
        aid = str(attempt_id or "").strip()
        if not aid or aid.startswith("SIM-"):
            return ""
        if "/" in aid:
            return aid
        filters = json.dumps([{"field": "attempt_id", "operator": "equals", "value": aid}])
        q = urllib.parse.urlencode({
            "start_datetime": (self._now() - timedelta(days=30)).isoformat(timespec="seconds"),
            "end_datetime": (self._now() + timedelta(minutes=5)).isoformat(timespec="seconds"),
            "filter_conditions": filters, "limit": 5,
        })
        items = self._request(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{self.app}/attempts?{q}").get("items", [])
        item = next((i for i in items if i.get("attempt_id") == aid), {})
        return str(item.get("interaction_id") or "")

    def _request_bytes(self, url: str) -> bytes:
        req = urllib.request.Request(url, method="GET", headers={"X-API-Key": self._key})
        with self._open(req, timeout=30) as resp:
            return resp.read()

    def recording(self, attempt_id: str) -> bytes | None:
        """Downloads raw WAV audio for one call from Sarvam's Analytics recordings endpoint, or None when absent."""
        iid = self._interaction_id(attempt_id)
        if not iid:
            return self.player.recording(attempt_id) if getattr(self, "player", None) is not None else None
        encoded = urllib.parse.quote(iid, safe="")
        for app in self.line_apps if "/" in str(attempt_id or "") else (self.app,):     # a call to the line: the line's agent
            try:
                data = self._request_bytes(f"{BASE}/analytics/v1/{self.org}/{self.ws}/{app}/recordings/{encoded}")
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    continue
                raise
            if data:
                return data
        return None


class SarvamPlayer(SarvamDialler):
    """The one-way agent receives only the approved playback segments and the call reference."""

    telugu_versions: tuple[int, ...] = ()

    def play(self, phone: str, language_name: str, text: str, call_ref: str = "") -> ProviderCallResult:
        started = self._now()
        parts = telugu_player_parts(text) if language_name == "Telugu" else in_one_go(text)
        version = self.app_version
        if len(parts) > 2:
            if not self.telugu_versions:
                raise PlaybackUnavailable("Long Telugu one-way playback is not configured. No call was placed.")
            version = self.telugu_versions[len(parts) - 2]
        created = self._request(f"{BASE}/outbounds/v1/orgs/{self.org}/workspaces/{self.ws}/outbounds", {
            "app_config": {
                "app_id": self.app, "app_version": version,
                "connection_config": {"connection_id": self.connection_id, "agent_phone_number": self.agent_phone},
                "agent_variables": {"call_opening": parts[0], "call_ref": call_ref, "call_style": "one_way",
                                    **{f"part_{i}": part for i, part in enumerate(parts[1:], 2)}},
                "app_overrides": {"initial_language_name": language_name, "initial_bot_message": parts[0]},
            },
            "user_config": {"user_phone_number": to_e164(phone)},
        })
        return self._wait_for_outcome(created["attempt_id"], started)

    def outputs(self, attempt_id: str) -> dict:
        """Only what we said. There are no notes, and what the farmer said is not kept (user, 20 Dec 2026): nothing to wait for."""
        for _ in range(3):                                  # the transcript can be a moment later than the result
            said = self.transcript(attempt_id)
            if said:
                return {"transcript": said}
            self._sleep(self.poll_every(3))
        return {}

    def transcript(self, attempt_id: str) -> list[dict]:
        return [t for t in super().transcript(attempt_id) if t["speaker"] == "Agent"]


def make_dialler(env: dict | None = None):
    e = env if env is not None else os.environ
    if e.get("GATE0_TELEPHONY") == "sarvam_agent":
        try:
            return SarvamDialler(env=e), ""
        except ValueError as exc:
            return MockDialler(), f"Sarvam is not configured yet, using mock ({exc})"
    return MockDialler(), "GATE0_TELEPHONY is not sarvam_agent, using mock"


# ---- call 01: visit acknowledgement (Connect 2.0) --------------------------------------------------------------------
VISIT_OUTPUT_VARS = ("call_summary", "acknowledged", "farmer_issue", "callback_time",
                     "procured", "procure_date",   # ACK-118: has the farmer got the products, and when he will
                     "understood",                 # ACK-83: yes, after_repeat or no (advisory calls only)
                     "sprayed",                    # the after-spray check: yes, no or unclear (GR-11)
                     "planned_spray_at",           # ACK-89: advisory call, when he plans to spray (recorded only)
                     "spray_time", "deviation",    # ACK-89: check call, when he sprayed; a higher dose or another product
                     "spray_notes",                # smaller differences, recorded only (user, 10 Dec 2026)
                     "barrier")                    # ACK-89: check call, why he has not sprayed


def _products(prescription_text: str) -> str:
    """'Mancozeb 75% WP and Neem oil 1500 ppm' from numbered items 'product; dose; method; timing'."""
    names = []
    for line in str(prescription_text or "").splitlines():
        line = line.strip()
        if not line or line.lower().startswith("also"):
            continue
        name = line.split(";")[0].strip()
        name = name.split(".", 1)[1].strip() if name[:1].isdigit() and "." in name[:4] else name
        if name:
            names.append(name)
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names) or "the products"


def _spoken_step(item: str) -> str:
    """'1. Mancozeb 75% WP; 2.5 g per litre; spray.' -> 'Step 1: Mancozeb 75% WP. 2.5 g per litre, spray.' The same
    product, numbers and units as approved, said as a sentence."""
    text = item.strip()
    head, _, rest = text.partition(". ") if text[:1].isdigit() else ("", "", text)
    parts = [x.strip().rstrip(".") for x in rest.split(";") if x.strip()]
    if not parts:
        return text
    lead = f"Step {head}: " if head.isdigit() else ""
    return f"{lead}{parts[0]}." + (f" {', '.join(parts[1:])}." if parts[1:] else "")


def _summary(observations: str) -> str:
    """A short spoken summary of what the agronomist wrote, not the note read out (user, 9 Dec 2026): the first two points,
    each its first clause. 'small brown spots with yellow edges on lower leaves of about 10% of plants, and rhizomes
    healthy'. The real agent summarises in its own words; this only stands in for it in a simulated call."""
    import re
    points = [p.strip() for p in re.split(r"[.;\n]+", str(observations or "")) if p.strip()]
    short = [" ".join(p.split(",")[0].split()[:14]) for p in points[:2]]       # each point's first clause, whole
    short = [x[:1].lower() + x[1:] for x in short if x]
    return ", and ".join(short)


def simulated_transcript(v: dict, scenario: str = "completed") -> list[dict]:
    """A short scripted conversation for a simulated visit, advisory or products-ready call, built from the call's own
    variables, so the flow can be followed on the dashboard without a phone ringing. It follows how the agent should
    talk (user, 9 Dec 2026, like the weather call): one opening says who is calling and what about, and ends with one
    question, "Am I speaking with <name>?" on the farmer's first calls, "Do you have a few minutes?" later; after the
    farmer's answer the message starts at once, in small pieces, letting the farmer answer in between. The visit call
    leads with a short summary of the observations. Marked as simulated in the first line. No answer: no transcript."""
    if scenario == "no_answer":
        return []
    if v.get("_one_way"):                                   # the message and nothing else: the farmer is not asked anything
        return [{"speaker": "Agent", "text": f"(simulated one-way call) {v.get('_opening') or ''}"}]
    name, crop = v.get("farmer_name") or "the farmer", (v.get("crop_name") or "crop").lower()
    agro = v.get("agronomist_name") or "our agronomist"
    ct = v.get("call_type") or "visit_acknowledgement"
    ask_who = str(v.get("identity_check") or "yes").strip().lower() != "no"
    opening = v.get("_opening") or call_opening(ct, "English", name, agro, crop, ask_who)
    turns = [("Agent", f"(simulated call) {opening}"),
             ("Farmer", f"Haan, this is {name}. Tell me." if ask_who else "Haan, tell me.")]
    if scenario == "callback":
        return [{"speaker": s, "text": t} for s, t in turns + [
            ("Farmer", "I am busy in the field now. Can you call me at 5 PM?"),
            ("Agent", "Sure. I will call you today at 17:00, in the evening."),
            ("Farmer", "Okay."),
            ("Agent", "Thank you! Have a good day from Agrythm.")]]
    issue = [("Farmer", "Yes, the leaves are turning yellow in one corner of the field."),
             ("Agent", "I am sorry to hear that. I will pass this to the team, and your agronomist will look into it."),
             ("Farmer", "Okay, thank you.")]
    if ct == "fpo_ready":
        turns += [("Agent", f"Good news: the products for the advisory from {agro} are ready."),
                  ("Farmer", "Oh, good. Which ones?"),
                  ("Agent", f"{_products(v.get('prescription_text'))}."),
                  ("Agent", f"The bill is {v.get('bill_amount') or '-'} rupees. {v.get('fulfilment_text') or ''}".strip().rstrip(".") + "."),
                  ("Farmer", "Okay."),
                  ("Agent", "When will you be able to collect them?"),
                  ("Farmer", "Tomorrow morning."),
                  ("Agent", "That is fine. Once you have them, we will call you to explain how to use them."),
                  ("Farmer", "Okay, thank you.")]
    elif ct == "spray_check":
        turns += [("Agent", f"Yesterday {agro}'s advisory for your {crop} was explained to you. Did you spray "
                            f"{_products(v.get('prescription_text'))}?"),
                  ("Farmer", "Yes, I sprayed yesterday evening."),
                  ("Agent", "Very good. How does the crop look now? Have you seen any problem after spraying?")]
        turns += [("Farmer", "One thing.")] + issue if scenario == "farmer_issue" else [("Farmer", "No, it looks fine.")]
    elif ct == "prescription":
        steps = [x.strip() for x in str(v.get("prescription_text") or "").splitlines() if x.strip()]
        turns += [("Agent", f"{agro} has approved the advisory for your {crop}. It needs "
                            f"{_products(v.get('prescription_text'))}, which you can get at your FPO. Do you already "
                            f"have it?"),
                  ("Farmer", "Yes, I bought them yesterday."),
                  ("Agent", "Very good. I will tell you one step at a time.")]
        for step in steps:
            turns += [("Agent", _spoken_step(step)), ("Farmer", "Okay.")]
        first = _products(steps[0]) if steps else ""
        if first and first != "the products":            # the farmer asks what a product is for: answered only from
            obs = (v.get("observations_text") or "").strip()   # what the agronomist saw, never anything new
            why = (f"{agro} chose it for what was seen at your visit: {_summary(obs)}." if obs else
                   f"It is what {agro} approved for your {crop} after the visit. I have noted your question, and "
                   f"{agro} will explain it.")
            turns += [("Farmer", f"What is {first} used for?"),
                      ("Agent", f"{why} Please use only the amount I told you."),
                      ("Farmer", "Okay, understood.")]
        turns += [("Agent", "That is all the steps. Did you understand them?"),   # ACK-83: no repeat-back of the plan
                  ("Farmer", "Yes, I understood.")]
        turns += [("Agent", "Very good. Is there anything you want to tell the team?")]
        turns += [("Farmer", "Yes, one more thing.")] + issue if scenario == "farmer_issue" else [("Farmer", "No, that is all.")]
    elif ct == "custom_advisory":                          # the advice itself, all of it, as the real call reads it
        advice = re.sub(r"^\s*Advice:\s*", "", str(v.get("prescription_text") or "")).strip()
        turns += [("Agent", f"{agro} has some advice for your {crop} crop."), ("Farmer", "Okay, tell me.")]
        turns += [("Agent", p.strip()) for p in re.split(r"\n\s*\n", advice) if p.strip()]
        turns += [("Agent", "Is this clear?"), ("Farmer", "Yes, I understood."),
                  ("Agent", "Is there anything you want to tell the team?")]
        turns += [("Farmer", "Yes, one more thing.")] + issue if scenario == "farmer_issue" else [("Farmer", "No, that is all.")]
        turns += [("Agent", "If you have any question, our team will get back to you.")]
    elif (v.get("call_script") or "").strip():              # read word for word, then the farmer's turn
        turns += [("Agent", v["call_script"].strip())]
        turns += issue if scenario == "farmer_issue" else [("Farmer", "Okay, I understood.")]
        turns += [("Agent", v.get("call_goodbye") or "Thank you, and have a good day.")]
        return [{"speaker": s, "text": t} for s, t in turns]
    else:
        obs = (v.get("observations_text") or "").strip()
        seen = f" In short, {agro} saw {_summary(obs)}." if obs else ""     # the observations come first
        turns += [("Agent", f"{agro} from Agrythm visited your {crop} field.{seen}"),
                  ("Farmer", "Yes, the visit happened."),
                  ("Agent", "The team is preparing your advisory, and we will call you when it is ready. Is there "
                            "anything about the crop or the field you would like the team to know?")]
        turns += issue if scenario == "farmer_issue" else [("Farmer", "No, everything is fine.")]
    turns += [("Agent", "Thank you for your time. Have a good day from Agrythm.")]
    return [{"speaker": s, "text": t} for s, t in turns]


class MockVisitDialler(MockDialler):
    """Simulated visit acknowledgement call: picked up, the farmer acknowledges and reports nothing new. Its transcript is
    scripted from the call's own variables (simulated_transcript)."""
    scenario = "completed"

    def __init__(self):
        self._vars: dict[str, dict] = {}

    def place(self, phone, language_name, variables) -> ProviderCallResult:
        res = super().place(phone, language_name, variables)
        self._remember(res.provider_call_id, variables)
        return res

    def _remember(self, call_id: str, variables: dict) -> None:
        if call_id:
            self._vars[call_id] = dict(variables or {})
            while len(self._vars) > 200:                    # a long demo: keep only the latest calls
                self._vars.pop(next(iter(self._vars)))

    def _transcript(self, attempt_id: str) -> list[dict]:
        return simulated_transcript(self._vars.get(attempt_id, {}), self.scenario)

    def _understood(self, attempt_id: str) -> str:
        """ACK-83: an advisory (prescription) call says whether the farmer understood; other calls say nothing."""
        return "yes" if self._vars.get(attempt_id, {}).get("call_type") == "prescription" else ""

    def _sprayed(self, attempt_id: str) -> str:
        """The after-spray check call says whether the farmer sprayed; other calls say nothing."""
        return "yes" if self._vars.get(attempt_id, {}).get("call_type") == "spray_check" else ""

    def outputs(self, attempt_id: str) -> dict:
        kind = {"prescription": "advisory", "spray_check": "after-spray check", "fpo_ready": "products-ready"}.get(
            self._vars.get(attempt_id, {}).get("call_type"), "visit")
        return {"call_summary": f"(simulated) the farmer heard the message of this {kind} call and said they understood.",
                "acknowledged": "yes", "farmer_issue": "", "callback_time": "", "understood": self._understood(attempt_id),
                "sprayed": self._sprayed(attempt_id),
                "transcript": self._transcript(attempt_id)}


class ScenarioVisitDialler(MockVisitDialler):
    """A demo (test) farmer's visit or advisory call: never a real call. Each demo farmer gives one of the four standard
    outcomes, chosen in Trust AI (demo_data.json call_scenario), so every outcome can be tried without a phone ringing."""
    SCENARIOS = {
        "completed": (AttemptStatus.ANSWERED, {"acknowledged": "yes", "call_summary": "(simulated) The farmer heard the message and understood."}),
        "no_answer": (AttemptStatus.NO_ANSWER, {}),
        "farmer_issue": (AttemptStatus.ANSWERED, {"acknowledged": "yes", "farmer_issue": "(simulated) Leaves are turning yellow in one corner.",
                                                  "call_summary": "(simulated) The farmer reported a new problem in the field."}),
        "callback": (AttemptStatus.ANSWERED, {"acknowledged": "", "callback_time": "17:00",
                                              "call_summary": "(simulated) The farmer was busy and asked to be called at 5 PM."}),
    }

    def __init__(self, scenario: str = "completed"):
        super().__init__()
        self.scenario = scenario if scenario in self.SCENARIOS else "completed"

    def place(self, phone: str, language_name: str, variables: dict):
        status = self.SCENARIOS[self.scenario][0]
        res = ProviderCallResult(status, provider_call_id="SIM-" + self.scenario, duration_s=30 if status is AttemptStatus.ANSWERED else 0)
        self._remember(res.provider_call_id, variables)
        return res

    def outputs(self, attempt_id: str) -> dict:
        out = {"acknowledged": "", "farmer_issue": "", "callback_time": "", "call_summary": "",
               "understood": self._understood(attempt_id) if self.scenario in ("completed", "farmer_issue") else "",
               "sprayed": self._sprayed(attempt_id) if self.scenario in ("completed", "farmer_issue") else "",
               "transcript": self._transcript(attempt_id)}
        return {**out, **self.SCENARIOS[self.scenario][1]}


class SarvamVisitDialler(SarvamDialler):
    """The visit acknowledgement call goes through its own Sarvam agent (its own prompt and variables), so the weather
    agent is never changed by it. SARVAM_VISIT_APP_ID and SARVAM_VISIT_APP_VERSION pick it; the rest of the Sarvam
    settings (org, workspace, connection, number, key) are shared. Setup: docs/SARVAM_VISIT_AGENT.md."""
    mode = "Sarvam (visit agent)"
    output_vars = VISIT_OUTPUT_VARS


def make_visit_dialler(env: dict | None = None):
    e = env if env is not None else os.environ
    if e.get("GATE0_TELEPHONY") != "sarvam_agent":
        return MockVisitDialler(), "GATE0_TELEPHONY is not sarvam_agent: visit calls are simulated"
    app = (e.get("SARVAM_VISIT_APP_ID") or "").strip()
    if not app:
        return MockVisitDialler(), "SARVAM_VISIT_APP_ID is not set: visit calls are simulated"
    try:
        return SarvamVisitDialler(env={**e, "SARVAM_APP_ID": app,
                                       "SARVAM_APP_VERSION": e.get("SARVAM_VISIT_APP_VERSION") or "1"}), ""
    except ValueError as exc:
        return MockVisitDialler(), f"Sarvam is not configured: visit calls are simulated ({exc})"
