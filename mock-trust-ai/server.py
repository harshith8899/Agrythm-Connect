"""HTTP server for the mock Trust AI (standard library only). Run:  python mock-trust-ai/server.py

  GET  /                                   the dashboard (static/index.html)
  GET  /api/farmers                        demo farmers, short
  GET  /api/farmers/{id}                   one farmer: all records, visits, events, Connect outcomes (phone masked)
  GET  /api/farmers/{id}/weather           today + 2 days at the farm (Open-Meteo)
  GET  /api/info                           what happens on a visit (real or simulated call), for the dashboard header
  POST /api/farmers                        {"name", "village", "district", "phone", "language", "consent"}  adds a farmer
  POST /api/farmers/{id}/remove            removes a farmer added on the dashboard (demo farmers stay)
  POST /api/farmers/{id}/edit              {"values": {"crop_cycles.crop": "...", ...}}  edits the farmer (Edit farmer form)
  POST /api/farmers/{id}/phone             {"phone": "98xxxxxxxx"}  a team test phone ('' removes it)
  POST /api/farmers/{id}/visits            {"agronomist": "...", "observations": "..."}  marks a visit complete -> event to Connect
  POST /api/farmers/{id}/advisory/save     {"items": [{"product", "dose", "method", "timing"}], "notes"}  saves a draft
  POST /api/farmers/{id}/advisory/approve  {"approved_by": "..."}  approves the advisory
  POST /api/farmers/{id}/advisory          the approved advisory is ready -> 'prescription_approved' event to Agrythm Connect
  POST /api/events/{event_id}/resend       sends an event to Connect again
  GET  /api/v1/context/{id}                for Agrythm Connect (Bearer TRUST_AI_TOKEN when set): the farmer's context, with phone
  POST /api/v1/outcomes                    for Agrythm Connect (Bearer TRUST_AI_TOKEN when set): one call's outcome

Listens on 127.0.0.1 only: it is a local demo, not a hosted service.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from mock_trust_ai import ConnectApiError, MockTrustAI  # noqa: E402
from field_notes_ai import AiProviderError  # noqa: E402


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def make_handler(app: MockTrustAI):
    static_dir = HERE / "static"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):             # no request logging: bodies can carry a phone number
            pass

        def _send(self, code: int, body, ctype: str = "application/json") -> None:
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text/", "application/json", "application/javascript")) else ""))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                # the browser left before the answer (e.g. a slow weather lookup and another farmer opened): nothing to
                # send it to, and not an error of ours. Without this the server printed two tracebacks in the terminal.
                self.close_connection = True

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 9 * 1024 * 1024:
                raise OverflowError("Request body exceeds maximum upload limit")
            raw = self.rfile.read(n) if n else b"{}"
            return json.loads(raw or b"{}")

        def _role_actor(self) -> tuple[str, str]:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            role = (self.headers.get("X-Mock-Role") or (q.get("role") or [""])[0] or "").strip().lower()
            actor = (self.headers.get("X-Mock-Actor") or (q.get("actor") or [""])[0] or "").strip()
            return role, actor

        def _connect_only(self) -> bool:
            if app.authorized(self.headers.get("Authorization", "")):
                return False
            self._send(401, {"error": "unauthorized"})
            return True

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            parts = path.strip("/").split("/")
            q = urllib.parse.parse_qs(parsed.query)
            role, actor = self._role_actor()
            try:
                if path in ("/", "/index.html"):
                    return self._send(200, (static_dir / "index.html").read_bytes(), "text/html")
                if path == "/static/panels.js":
                    p = static_dir / "panels.js"
                    return self._send(200, p.read_bytes(), "application/javascript") if p.is_file() else self._send(404, {"error": "not found"})
                if path == "/static/field_notes.js":
                    p = static_dir / "field_notes.js"
                    return self._send(200, p.read_bytes(), "application/javascript") if p.is_file() else self._send(404, {"error": "not found"})
                if path == "/api/roles":
                    return self._send(200, app.role_options())
                if path == "/api/farmers":
                    return self._send(200, app.summaries(role=role, actor=actor))
                if path == "/api/bills":
                    fid = (q.get("farmer_id") or [""])[0]
                    return self._send(200, app.list_fpo_bills(farmer_id=fid, role=role, actor=actor))
                if path == "/api/notifications":
                    return self._send(200, app.notifications(role=role, actor=actor))
                if path == "/api/info":
                    return self._send(200, {"call_mode": app.call_mode, "events_url_set": bool(app.events_url),
                                            "signing": bool(app.secret), "team_phones": len(app.team),
                                            "database": "Supabase" if app.target.startswith("postgres") else "local file"})
                if len(parts) == 3 and parts[:2] == ["api", "farmers"]:
                    f = app.farmer(urllib.parse.unquote(parts[2]), role=role, actor=actor)
                    return self._send(200, f) if f else self._send(404, {"error": "no such farmer"})
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "weather":
                    return self._send(200, app.weather(urllib.parse.unquote(parts[2])))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "cases":
                    return self._send(200, app.farmer_cases(urllib.parse.unquote(parts[2]), role=role, actor=actor))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "bills":
                    return self._send(200, app.list_fpo_bills(farmer_id=urllib.parse.unquote(parts[2]), role=role, actor=actor))
                if len(parts) == 4 and parts[:3] == ["api", "v1", "context"]:
                    if self._connect_only():
                        return
                    c = app.context(parts[3])
                    return self._send(200, c) if c else self._send(404, {"error": "no such farmer"})
            except PermissionError as exc:
                return self._send(403, {"error": str(exc)})
            except KeyError:
                return self._send(404, {"error": "not found"})
            except Exception as exc:
                return self._send(500, {"error": type(exc).__name__})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/")
            parts = path.strip("/").split("/")
            role, actor = self._role_actor()
            try:
                body = self._body()
                if path == "/api/farmers":
                    if role == "fpo":
                        raise PermissionError("FPO Panel cannot add farmers")
                    return self._send(201, app.add_farmer(
                        body.get("name"),
                        body.get("village"),
                        body.get("district"),
                        str(body.get("phone") or ""),
                        str(body.get("language") or "kn"),
                        bool(body.get("consent")),
                        fpo_available=True if body.get("fpo_available") is None else bool(body.get("fpo_available")),
                        fpo_operator=str(body.get("fpo_operator") or ""),
                    ))
                if path == "/api/reminders/check":
                    return self._send(200, {"queued": app.bills.check_six_hour_reminders()})
                if path == "/api/followups/check":
                    return self._send(200, {"processed": app.check_delivery_followups()})
                if len(parts) == 4 and parts[:2] == ["api", "bills"] and parts[3] == "delivery-check":
                    raw_deliv = body.get("delivered")
                    return self._send(200, app.trigger_delivery_followup(
                        urllib.parse.unquote(parts[2]),
                        delivered=(None if raw_deliv is None else bool(raw_deliv)),
                        force=True,
                        role=role,
                        actor=actor,
                    ))
                if len(parts) == 4 and parts[:2] == ["api", "notifications"] and parts[3] == "ack":
                    return self._send(200, app.ack_agronomist_notification(urllib.parse.unquote(parts[2]), role=role, actor=actor))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "remove":
                    app._authorize(urllib.parse.unquote(parts[2]), role=role, actor=actor, write_kind="edit")
                    return self._send(200, app.remove_farmer(urllib.parse.unquote(parts[2])))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "edit":
                    app._authorize(urllib.parse.unquote(parts[2]), role=role, actor=actor, write_kind="edit")
                    values = body.get("values")
                    return self._send(200, app.update_farmer(urllib.parse.unquote(parts[2]), values if isinstance(values, dict) else {}))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "fpo":
                    return self._send(200, app.set_farmer_fpo(
                        urllib.parse.unquote(parts[2]),
                        fpo_available=bool(body.get("fpo_available")),
                        fpo_operator=str(body.get("fpo_operator") or ""),
                        role=role,
                        actor=actor,
                    ))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "reassign":
                    return self._send(200, app.reassign_farmer_agronomist(
                        urllib.parse.unquote(parts[2]),
                        str(body.get("agronomist") or ""),
                        str(body.get("reason") or ""),
                        role=role,
                        actor=actor,
                    ))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "bills":
                    bill, dup = app.submit_fpo_bill(urllib.parse.unquote(parts[2]), body, role=role, actor=actor)
                    return self._send(200 if dup else 201, {**bill, "duplicate": dup})
                if len(parts) == 4 and parts[:2] == ["api", "bills"] and parts[3] == "approve":
                    return self._send(200, app.approve_fpo_bill(urllib.parse.unquote(parts[2]), body, role=role, actor=actor))
                if len(parts) == 4 and parts[:2] == ["api", "bills"] and parts[3] == "reject":
                    return self._send(200, app.reject_fpo_bill(urllib.parse.unquote(parts[2]), body, role=role, actor=actor))
                if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "save"]:
                    items = body.get("items")
                    return self._send(200, app.save_advisory(
                        urllib.parse.unquote(parts[2]),
                        items if isinstance(items, list) else [],
                        str(body.get("notes") or ""),
                        diagnosis=(None if "diagnosis" not in body else str(body.get("diagnosis") or "")),
                        observation=(None if "observation" not in body else str(body.get("observation") or "")),
                        role=role,
                        actor=actor,
                    ))
                if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "polish-notes"]:
                    return self._send(200, app.polish_field_notes(
                        urllib.parse.unquote(parts[2]),
                        notes=str(body.get("notes") or ""),
                        plot_id=str(body.get("plot_id") or ""),
                        role=role,
                        actor=actor,
                    ))
                if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "approve"]:
                    raw_fa = body.get("fpo_available")
                    return self._send(200, app.approve_advisory(
                        urllib.parse.unquote(parts[2]),
                        str(body.get("approved_by") or actor or ""),
                        role=role,
                        actor=actor,
                        fpo_available=(None if raw_fa is None else bool(raw_fa)),
                        fpo_operator=str(body.get("fpo_operator") or ""),
                    ))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "phone":
                    app._authorize(urllib.parse.unquote(parts[2]), role=role, actor=actor, write_kind="edit")
                    return self._send(200, app.set_phone(urllib.parse.unquote(parts[2]), str(body.get("phone") or "")))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "visits":
                    return self._send(201, app.complete_visit(urllib.parse.unquote(parts[2]), str(body.get("agronomist") or ""),
                                                              str(body.get("observations") or ""), role=role, actor=actor))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "advisory":
                    return self._send(201, app.send_advisory(urllib.parse.unquote(parts[2]), role=role, actor=actor))
                if len(parts) == 4 and parts[:2] == ["api", "events"] and parts[3] == "resend":
                    return self._send(202, app.resend(parts[2]))
                if path == "/api/v1/outcomes":
                    if self._connect_only():
                        return
                    return self._send(200, app.record_outcome(body))
                if len(parts) == 5 and parts[:3] == ["api", "connect", "cases"]:
                    if role == "fpo":
                        raise PermissionError("FPO Panel cannot mutate Connect cases")
                    cid = urllib.parse.unquote(parts[3])
                    action = urllib.parse.unquote(parts[4])
                    return self._send(200, app.connect_case_action(cid, action, {**body, **({"actor_id": actor} if actor else {})}))
                if len(parts) == 5 and parts[:3] == ["api", "connect", "farmers"] and parts[4] == "resume":
                    if role == "fpo":
                        raise PermissionError("FPO Panel cannot resume farmer calls")
                    return self._send(200, app.connect_resume_calls(urllib.parse.unquote(parts[3]), body))
                if len(parts) == 5 and parts[:3] == ["api", "connect", "farmers"] and parts[4] == "assign":
                    if role not in ("", "admin"):
                        raise PermissionError("Only Admin can reassign case owners")
                    return self._send(200, app.connect_assign_farmer_owner(urllib.parse.unquote(parts[3]), body))
            except OverflowError as exc:
                return self._send(413, {"error": str(exc)})
            except PermissionError as exc:
                return self._send(403, {"error": str(exc)})
            except AiProviderError as exc:
                return self._send(exc.status_code, {"error": str(exc)})
            except RuntimeError as exc:
                return self._send(409, {"error": str(exc)})
            except ConnectApiError as exc:
                return self._send(exc.code, {"error": exc.message})
            except KeyError:
                return self._send(404, {"error": "not found"})
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            except Exception as exc:
                return self._send(500, {"error": type(exc).__name__})
            self._send(404, {"error": "not found"})

    return Handler


def main() -> None:
    load_env(HERE / ".env")
    port = int(os.environ.get("MOCK_TRUST_AI_PORT", 8090))
    app = MockTrustAI()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    print(f"Mock Trust AI on http://127.0.0.1:{port}  database: {app.target if not app.target.startswith('postgres') else 'Supabase'}"
          f"  (events to: {app.events_url or 'not set'};"
          f" signing: {'on' if app.secret else 'OFF, set TRUST_AI_WEBHOOK_SECRET'})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
