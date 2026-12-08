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


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def make_handler(app: MockTrustAI):
    index = (HERE / "static" / "index.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):             # no request logging: bodies can carry a phone number
            pass

        def _send(self, code: int, body, ctype: str = "application/json") -> None:
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text/", "application/json")) else ""))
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
            raw = self.rfile.read(n) if n else b"{}"
            return json.loads(raw or b"{}")

        def _connect_only(self) -> bool:
            if app.authorized(self.headers.get("Authorization", "")):
                return False
            self._send(401, {"error": "unauthorized"})
            return True

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
            parts = path.strip("/").split("/")
            try:
                if path in ("/", "/index.html"):
                    return self._send(200, index, "text/html")
                if path == "/api/farmers":
                    return self._send(200, app.summaries())
                if path == "/api/info":
                    return self._send(200, {"call_mode": app.call_mode, "events_url_set": bool(app.events_url),
                                            "signing": bool(app.secret), "team_phones": len(app.team),
                                            "database": "Supabase" if app.target.startswith("postgres") else "local file"})
                if len(parts) == 3 and parts[:2] == ["api", "farmers"]:
                    f = app.farmer(parts[2])
                    return self._send(200, f) if f else self._send(404, {"error": "no such farmer"})
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "weather":
                    return self._send(200, app.weather(parts[2]))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "cases":
                    return self._send(200, app.farmer_cases(urllib.parse.unquote(parts[2])))
                if len(parts) == 4 and parts[:3] == ["api", "v1", "context"]:
                    if self._connect_only():
                        return
                    c = app.context(parts[3])
                    return self._send(200, c) if c else self._send(404, {"error": "no such farmer"})
            except KeyError:
                return self._send(404, {"error": "not found"})
            except Exception as exc:
                return self._send(500, {"error": type(exc).__name__})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/")
            parts = path.strip("/").split("/")
            try:
                body = self._body()
                if path == "/api/farmers":
                    return self._send(201, app.add_farmer(body.get("name"), body.get("village"), body.get("district"),
                                                          str(body.get("phone") or ""), str(body.get("language") or "kn"),
                                                          bool(body.get("consent"))))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "remove":
                    return self._send(200, app.remove_farmer(parts[2]))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "edit":
                    values = body.get("values")
                    return self._send(200, app.update_farmer(parts[2], values if isinstance(values, dict) else {}))
                if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "save"]:
                    items = body.get("items")
                    return self._send(200, app.save_advisory(parts[2], items if isinstance(items, list) else [],
                                                             str(body.get("notes") or "")))
                if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "approve"]:
                    return self._send(200, app.approve_advisory(parts[2], str(body.get("approved_by") or "")))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "phone":
                    return self._send(200, app.set_phone(parts[2], str(body.get("phone") or "")))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "visits":
                    return self._send(201, app.complete_visit(parts[2], str(body.get("agronomist") or ""),
                                                              str(body.get("observations") or "")))
                if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "advisory":
                    return self._send(201, app.send_advisory(parts[2]))
                if len(parts) == 4 and parts[:2] == ["api", "events"] and parts[3] == "resend":
                    return self._send(202, app.resend(parts[2]))
                if path == "/api/v1/outcomes":
                    if self._connect_only():
                        return
                    return self._send(200, app.record_outcome(body))
                if len(parts) == 5 and parts[:3] == ["api", "connect", "cases"]:
                    cid = urllib.parse.unquote(parts[3])
                    action = urllib.parse.unquote(parts[4])
                    return self._send(200, app.connect_case_action(cid, action, body))
                if len(parts) == 5 and parts[:3] == ["api", "connect", "farmers"] and parts[4] == "resume":
                    return self._send(200, app.connect_resume_calls(urllib.parse.unquote(parts[3]), body))
                if len(parts) == 5 and parts[:3] == ["api", "connect", "farmers"] and parts[4] == "assign":
                    return self._send(200, app.connect_assign_farmer_owner(urllib.parse.unquote(parts[3]), body))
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
