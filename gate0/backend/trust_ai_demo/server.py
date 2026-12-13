"""HTTP server for the mock Trust AI (standard library only). Run:  python gate0/backend/trust_ai_demo/server.py

  GET  /                                   the dashboard (gate0/frontend/public/mock-trust-ai.html)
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
  POST /api/farmers/{id}/advisory/approve  {"approved_by": "..."}  approves the advisory; the first approval also tells
                                           the FPO and sends 'prescription_approved' to Agrythm Connect (ACK-118)
  GET  /api/fpo/orders                     the FPO page: approved prescriptions and whether the products are ready
  POST /api/fpo/orders/{rx_id}/ready       {"bill_amount", "fulfilment": "pickup"|"delivery", "ready_on"} -> 'bill_ready'
  POST /api/farmers/{id}/advisory          the approved advisory is ready -> 'prescription_approved' event to Agrythm Connect
  POST /api/events/{event_id}/resend       sends an event to Connect again
  GET  /api/v1/context/{id}                for Agrythm Connect (Bearer TRUST_AI_TOKEN when set): the farmer's context, with phone
  POST /api/v1/outcomes                    for Agrythm Connect (Bearer TRUST_AI_TOKEN when set): one call's outcome

Run by itself it listens on 127.0.0.1 only. The live copy is served by the Agrythm Connect backend (MOCK_TRUST_AI=on),
under /api/mock-trust-ai and only to someone signed in to the dashboard, because its buttons can ring real phones.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE = HERE.parents[1] / "frontend" / "public" / "mock-trust-ai.html"   # one page, local and on the live dashboard
sys.path.insert(0, str(HERE))

from mock_trust_ai import MockTrustAI  # noqa: E402
from weathercall.preonboarding import File, PreOnboarding  # noqa: E402


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def route_get(app: MockTrustAI, path: str, auth: str = "") -> tuple[int, object]:
    """(status, answer) for a GET under /api. Also used by the Agrythm Connect server, which hosts the live copy."""
    parts = path.strip("/").split("/")
    try:
        if path == "/api/farmers":
            return (200, app.summaries())
        if parts[:2] == ["api", "pre-onboarding"] and app.pre:
            return app.pre.get(parts[2:])
        if path == "/api/fpo/orders":                       # the FPO page (ACK-118)
            return (200, app.fpo_orders())
        if path == "/api/info":
            return (200, {"call_mode": app.call_mode, "events_url_set": bool(app.events_url),
                                    "signing": bool(app.secret), "team_phones": len(app.team),
                                    "database": "Supabase" if app.target.startswith("postgres") else "local file"})
        if len(parts) == 3 and parts[:2] == ["api", "farmers"]:
            f = app.farmer(parts[2])
            return (200, f) if f else (404, {"error": "no such farmer"})
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "weather":
            return (200, app.weather(parts[2]))
        if len(parts) == 4 and parts[:3] == ["api", "v1", "context"]:
            if not app.authorized(auth):
                return 401, {"error": "unauthorized"}
            c = app.context(parts[3])
            return (200, c) if c else (404, {"error": "no such farmer"})
    except KeyError:
        return 404, {"error": "not found"}
    except ValueError as exc:
        return 400, {"error": str(exc)}
    except Exception as exc:
        return 500, {"error": type(exc).__name__}
    return 404, {"error": "not found"}


def route_post(app: MockTrustAI, path: str, body: dict, auth: str = "") -> tuple[int, object]:
    parts = path.strip("/").split("/")
    try:
        if parts[:2] == ["api", "pre-onboarding"] and app.pre:
            return app.pre.post(parts[2:], body)
        if path == "/api/farmers":
            return (201, app.add_farmer(body.get("name"), body.get("village"), body.get("district"),
                                                  str(body.get("phone") or ""), str(body.get("language") or "kn"),
                                                  bool(body.get("consent"))))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "remove":
            return (200, app.remove_farmer(parts[2]))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "edit":
            values = body.get("values")
            return (200, app.update_farmer(parts[2], values if isinstance(values, dict) else {}))
        if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "save"]:
            items = body.get("items")
            return (200, app.save_advisory(parts[2], items if isinstance(items, list) else [],
                                                     str(body.get("notes") or "")))
        if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "approve"]:
            return (200, app.approve_advisory(parts[2], str(body.get("approved_by") or "")))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "phone":
            return (200, app.set_phone(parts[2], str(body.get("phone") or "")))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "visits":
            return (201, app.complete_visit(parts[2], str(body.get("agronomist") or ""),
                                                      str(body.get("observations") or "")))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "advisory":
            return (201, app.send_advisory(parts[2]))
        if len(parts) == 5 and parts[:3] == ["api", "fpo", "orders"] and parts[4] == "ready":
            return (201, app.fpo_ready(parts[3], body.get("bill_amount"), str(body.get("fulfilment") or "pickup"),
                                                 str(body.get("ready_on") or "")))
        if len(parts) == 4 and parts[:2] == ["api", "events"] and parts[3] == "resend":
            return (202, app.resend(parts[2]))
        if path == "/api/v1/outcomes":
            if not app.authorized(auth):
                return 401, {"error": "unauthorized"}
            return (200, app.record_outcome(body))
    except KeyError:
        return 404, {"error": "not found"}
    except ValueError as exc:
        return 400, {"error": str(exc)}
    except Exception as exc:
        return 500, {"error": type(exc).__name__}
    return 404, {"error": "not found"}


def make_handler(app: MockTrustAI):
    index = PAGE.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):             # no request logging: bodies can carry a phone number
            pass

        def _send(self, code: int, body, ctype: str = "application/json") -> None:
            if isinstance(body, File):
                body, ctype = body.data, body.mime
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

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
            if path in ("/", "/index.html"):
                return self._send(200, index, "text/html")
            self._send(*route_get(app, path, self.headers.get("Authorization", "")))

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/")
            try:
                body = self._body()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            self._send(*route_post(app, path, body, self.headers.get("Authorization", "")))

    return Handler


def main() -> None:
    load_env(HERE / ".env")
    port = int(os.environ.get("MOCK_TRUST_AI_PORT", 8090))
    app = MockTrustAI()
    app.pre = PreOnboarding(app.target, env={})         # by itself: the page works, every message is simulated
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
