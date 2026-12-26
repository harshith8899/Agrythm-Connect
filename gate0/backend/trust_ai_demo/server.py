"""HTTP server for the mock Trust AI (standard library only). Run:  python gate0/backend/trust_ai_demo/server.py

  GET  /                                   the dashboard (gate0/frontend/public/mock-trust-ai.html)
  GET  /api/farmers                        demo farmers, short
  GET  /api/farmers/{id}                   one farmer: all records, visits, events, Connect outcomes, the whole phone number
  GET  /api/farmers/{id}/weather           today + 2 days at the farm (Open-Meteo)
  GET  /api/info                           what happens on a visit (real or simulated call), for the dashboard header
  POST /api/farmers                        {"name", "village", "district", "phone", "language", "consent"}  adds a farmer
  POST /api/farmers/{id}/remove            deletes a farmer's record (visits and calls stay in the history)
  POST /api/farmers/remove                 {"farmer_ids": [...]}: several at once, admin only
  POST /api/calls/delete                   {"call_ids": [...]}: deletes call logs in Agrythm Connect, admin only
  POST /api/farmers/{id}/edit              {"values": {"crop_cycles.crop": "...", ...}}  edits the farmer (Edit farmer form)
  POST /api/farmers/{id}/phone             {"phone": "98xxxxxxxx"}  a team test phone ('' removes it)
  POST /api/farmers/{id}/visits            {"agronomist": "...", "observations": "..."}  marks a visit complete -> event to Connect
  POST /api/farmers/{id}/advisory/save     {"items": [{"product", "dose", "method", "timing"}], "notes"}  saves a draft
  POST /api/farmers/{id}/advisory/translate {"notes"}  the advice in the farmer's language, to read before approving
  POST /api/farmers/{id}/advisory/script   {"items", "notes"}  what the farmer hears about the products, to read before approving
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

import re

import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE = HERE.parents[1] / "frontend" / "public" / "mock-trust-ai.html"   # one page, local and on the live dashboard
for _p in (str(HERE), str(HERE.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

if __package__:
    from .field_notes_ai import AiProviderError
    from .mock_trust_ai import ConnectApiError, MockTrustAI
else:
    from field_notes_ai import AiProviderError  # type: ignore[import-not-found]  # noqa: E402
    from mock_trust_ai import ConnectApiError, MockTrustAI  # type: ignore[import-not-found]  # noqa: E402
from weathercall.preonboarding import File, PreOnboarding  # type: ignore[import-not-found]  # noqa: E402

PUBLIC_DIR = HERE.parents[1] / "frontend" / "public"


def _role_actor(headers: dict | None, query: dict | None = None) -> tuple[str, str]:
    h = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    role = h.get("x-mock-role", "").strip().lower()
    actor = h.get("x-mock-actor", "").strip()
    if query:
        if not role:
            rv = query.get("role", "")
            role = str(rv[0] if isinstance(rv, list) and rv else rv or "").strip().lower()
        if not actor:
            av = query.get("actor", "")
            actor = str(av[0] if isinstance(av, list) and av else av or "").strip()
    return role, actor


def load_env(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def route_get(app: MockTrustAI, path: str, auth: str = "", headers: dict | None = None, query: dict | None = None) -> tuple[int, object]:
    """(status, answer) for a GET under /api. Also used by the Agrythm Connect server, which hosts the live copy."""
    parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/") if p]
    q = query or {}
    role, actor = _role_actor(headers, q)
    try:
        if path in ("/panels.js", "/static/panels.js"):
            p = PUBLIC_DIR / "panels.js"
            return (200, File(p.read_bytes(), "panels.js", "application/javascript")) if p.is_file() else (404, {"error": "not found"})
        if path in ("/field_notes.js", "/static/field_notes.js"):
            p = PUBLIC_DIR / "field_notes.js"
            return (200, File(p.read_bytes(), "field_notes.js", "application/javascript")) if p.is_file() else (404, {"error": "not found"})
        if path == "/api/roles":
            return (200, app.role_options())
        if path == "/api/agronomists":                       # {name, farmers} of each (user, 19 Dec 2026)
            return (200, {"agronomists": app.agronomists()})
        if path == "/api/fpos":
            return (200, {"fpos": app.fpos()})
        if path == "/api/field-notes":                       # the agronomist's visits in the Google Sheet (user, 19 Dec 2026)
            from sheet_notes import SheetError
            raw = q.get("date", "")
            try:
                return (200, app.field_notes(str(raw[0] if isinstance(raw, list) and raw else raw or ""), role=role))
            except SheetError as exc:
                return (503, {"error": str(exc)})
        if path == "/api/sheet-advisories":                  # the product tables of the same sheet, without prices (user, 23 Dec 2026)
            from sheet_notes import SheetError
            try:
                return (200, app.sheet_advisories(role=role))
            except SheetError as exc:
                return (503, {"error": str(exc)})
        if path == "/api/sheet/boxes":                       # what Fetch put in the farmers' boxes, as it stands now (26 Dec 2026)
            return (200, app.sheet_boxes(role=role, actor=actor))
        if path == "/api/admin/overview":
            return (200, app.admin_overview(role=role, actor=actor))
        if path == "/api/farmers":
            return (200, app.summaries(role=role, actor=actor))
        if path == "/api/bills":
            raw_fid = q.get("farmer_id", "")
            fid = str(raw_fid[0] if isinstance(raw_fid, list) and raw_fid else raw_fid or "")
            return (200, app.list_fpo_bills(farmer_id=fid, role=role, actor=actor))
        if path == "/api/notifications":
            return (200, app.notifications(role=role, actor=actor))
        if parts[:2] == ["api", "pre-onboarding"] and app.pre:
            return app.pre.get(parts[2:])
        if path == "/api/fpo/orders":                       # the FPO page (ACK-118)
            return (200, app.fpo_orders())
        if path == "/api/demo-mode":                         # the Real / Simulated switch: the local demo only
            return (200, app.demo_mode.status()) if app.demo_mode else (404, {"error": "no mode switch here"})
        if path == "/api/product-names":                    # the packet names the farmer hears (26 Dec 2026)
            if role not in ("", "admin"):
                raise PermissionError("Only Admin can see the product list")
            return (200, app.product_names.list())
        if path == "/api/info":
            wait = app.visit_wait() if callable(app.visit_wait) else None
            return (200, {"call_mode": app.call_mode, "events_url_set": bool(app.events_url),
                          "visit_wait_min": round(wait.total_seconds() / 60) if wait is not None else None,
                                    "signing": bool(app.secret), "team_phones": len(app.team),
                                    "database": "Supabase" if app.target.startswith("postgres") else "local file"})
        if len(parts) == 3 and parts[:2] == ["api", "farmers"]:
            f = app.farmer(parts[2], role=role, actor=actor)
            return (200, f) if f else (404, {"error": "no such farmer"})
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "weather":
            return (200, app.weather(parts[2]))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "cases":
            return (200, app.farmer_cases(parts[2], role=role, actor=actor))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "bills":
            return (200, app.list_fpo_bills(farmer_id=parts[2], role=role, actor=actor))
        if len(parts) == 4 and parts[:3] == ["api", "v1", "context"]:
            if not app.authorized(auth):
                return 401, {"error": "unauthorized"}
            c = app.context(parts[3])
            return (200, c) if c else (404, {"error": "no such farmer"})
    except ConnectApiError as exc:
        return exc.code, {"error": exc.message}
    except PermissionError as exc:
        return 403, {"error": str(exc)}
    except KeyError:
        return 404, {"error": "not found"}
    except ValueError as exc:
        return 400, {"error": str(exc)}
    except Exception as exc:
        return 500, {"error": type(exc).__name__}
    return 404, {"error": "not found"}


def route_post(app: MockTrustAI, path: str, body: dict, auth: str = "", headers: dict | None = None) -> tuple[int, object]:
    parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/") if p]
    role, actor = _role_actor(headers)
    try:
        if parts[:2] == ["api", "pre-onboarding"] and app.pre:
            return app.pre.post(parts[2:], body)
        if path == "/api/farmers":
            if role == "fpo":
                raise PermissionError("FPO Panel cannot add farmers")
            return (201, app.add_farmer(
                body.get("name"), body.get("village"), body.get("district"),
                str(body.get("phone") or ""), str(body.get("language") or "kn"),
                bool(body.get("consent", True)),          # added only after the farmer agreed (MoM 13 Dec 2026)
                fpo_available=True if body.get("fpo_available") is None else bool(body.get("fpo_available")),
                fpo_operator=str(body.get("fpo_operator") or ""),
                agronomist=None if body.get("agronomist") is None else str(body["agronomist"]),
            ))
        if path == "/api/agronomists":
            return (201, app.add_agronomist(str(body.get("name") or ""), role=role))
        if path == "/api/agronomists/delete":
            return (200, app.delete_agronomist(str(body.get("name") or ""), str(body.get("move_to") or ""), role=role, actor=actor))
        if path == "/api/fpos":
            return (201, app.add_fpo(str(body.get("name") or ""), str(body.get("email") or ""), role=role))
        if path == "/api/fpos/delete":
            return (200, app.delete_fpo(str(body.get("name") or ""), str(body.get("move_to") or ""), body.get("no_fpo") is True, role=role, actor=actor))
        if path == "/api/farmers/set-fpo":
            ids = body.get("farmer_ids")
            if not isinstance(ids, list) or not ids or len(ids) > 500 or not isinstance(body.get("fpo"), str):
                raise ValueError("choose at least one farmer, and an FPO or none")
            return (200, app.set_fpo_for(ids, body["fpo"], role=role, actor=actor))
        if path == "/api/farmers/reassign":
            ids = body.get("farmer_ids")
            if not isinstance(ids, list) or not ids or len(ids) > 500:
                raise ValueError("choose at least one farmer")
            return (200, app.reassign_farmers(ids, str(body.get("agronomist") or ""), str(body.get("reason") or ""), role=role, actor=actor))
        if path in ("/api/product-names", "/api/product-names/suggest"):
            if role not in ("", "admin"):
                raise PermissionError("Only Admin can change the product list")
            return (200, app.product_names.save(body.get("products")) if path == "/api/product-names" else app.product_names.suggest(body.get("packets")))
        if path in ("/api/farmers/remove", "/api/calls/delete"):      # (user, 18 Dec 2026)
            if role != "admin":
                raise PermissionError("Only Admin can delete farmers or call logs")
            ids = body.get("farmer_ids" if path == "/api/farmers/remove" else "call_ids")
            if not isinstance(ids, list) or not ids or len(ids) > 500:
                raise ValueError("choose at least one")
            return (200, app.remove_farmers(ids) if path == "/api/farmers/remove" else app.delete_call_logs(ids, actor))
        if path == "/api/sheet/take":                        # 'Use the sheet's' in one farmer's box (user, 26 Dec 2026)
            return (200, app.take_from_sheet(str(body.get("farmer_id") or ""), str(body.get("what") or "advisory"), pick=str(body.get("pick") or ""), role=role, actor=actor))
        if path == "/api/sheet/trigger":                     # what is in the chosen boxes is approved and called
            if role != "admin":
                raise PermissionError("Only Admin can call many farmers together")
            if body.get("confirmed") is not True:
                raise ValueError("confirm the list first: the farmers are called")
            if body.get("real") is not (app._calls_simulated() is False):      # confirmed as simulated must never ring a farmer
                raise ValueError("calls were switched between Simulated and Real after the list was shown.")
            given = {k: body.get(k) if isinstance(body.get(k), dict) else None for k in ("alerts", "versions")}
            return (200, app.trigger_boxes(body.get("visits"), body.get("advisories"), str(body.get("approved_by") or ""), role=role, actor=actor, **given))
        if path in ("/api/sheet-advisories", "/api/sheet-advisories/call", "/api/sheet/fetch"):    # from the live sheet, or the workbook as a file
            import base64                                    # 'Call all' approves and calls the chosen ones (user, 23 Dec 2026)
            import zipfile
            from sheet_notes import SheetError
            if role != "admin" and path != "/api/sheet/fetch":
                raise PermissionError("Only Admin can call the advisories of the sheet")
            try:
                data = base64.b64decode(str(body.get("file") or ""), validate=False) or None
                if path == "/api/sheet/fetch":
                    return (200, app.fetch_sheet(data, farmer_id=str(body.get("farmer_id") or ""), role=role, actor=actor,
                                                 unsaved=body.get("unsaved") if isinstance(body.get("unsaved"), dict) else None))
                if path == "/api/sheet-advisories":
                    return (200, app.sheet_advisories(data, role=role))
                if body.get("confirmed") is not True:
                    raise ValueError("confirm the list first: the farmers are called")
                return (200, app.call_sheet_advisories(body.get("farmer_ids"), str(body.get("approved_by") or ""), data, role=role, actor=actor))
            except zipfile.BadZipFile:
                return (400, {"error": "the file could not be read: choose the .xlsx workbook"})
            except SheetError as exc:
                return (503, {"error": str(exc)})
        if path in ("/api/import/preview", "/api/import"):      # farmers and plots from the agronomist's workbook
            if role != "admin":
                raise PermissionError("Only Admin can import farmers")
            import base64
            from sheet_import import fill_in, preview_rows, read_workbook
            from sheet_notes import SheetError
            try:                                                 # the live Google Sheet, or a file (user, 23 Dec 2026)
                data = app.sheet.download() if body.get("from_sheet") is True else base64.b64decode(str(body.get("file") or ""), validate=False)
            except SheetError as exc:
                return (503, {"error": str(exc)})
            except ValueError:
                return (400, {"error": "the file could not be read"})
            rows = [int(x) for x in re.findall(r"\d+", str(body.get("rows") or ""))] or None
            everyone = app.find_imported(read_workbook(data))        # all rows: a plot is told by what the others are not
            plots = app.fill_districts(fill_in([p for p in everyone if not rows or p["sl_no"] in rows], body.get("typed")))
            if path == "/api/import/preview":
                return (200, {"plots": preview_rows(plots)})
            return (201, app.import_plots(plots, str(body.get("agronomist") or ""), str(body.get("fpo_operator") or "")))
        if path == "/api/reminders/check":
            return (200, {"queued": app.bills.check_six_hour_reminders()})
        if path == "/api/followups/check":
            return (200, {"processed": app.check_delivery_followups()})
        if len(parts) == 4 and parts[:2] == ["api", "bills"] and parts[3] == "delivery-check":
            raw_deliv = body.get("delivered")
            return (200, app.trigger_delivery_followup(
                parts[2], delivered=(None if raw_deliv is None else bool(raw_deliv)), force=True, role=role, actor=actor
            ))
        if len(parts) == 4 and parts[:2] == ["api", "notifications"] and parts[3] == "ack":
            return (200, app.ack_agronomist_notification(parts[2], role=role, actor=actor))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "remove":
            app._authorize(parts[2], role=role, actor=actor, write_kind="edit")
            return (200, app.remove_farmer(parts[2]))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "edit":
            app._authorize(parts[2], role=role, actor=actor, write_kind="edit")
            values = body.get("values")
            return (200, app.update_farmer(parts[2], values if isinstance(values, dict) else {}))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "fpo":
            return (200, app.set_farmer_fpo(
                parts[2], fpo_available=bool(body.get("fpo_available")),
                fpo_operator=str(body.get("fpo_operator") or ""), role=role, actor=actor,
            ))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "reassign":
            return (200, app.reassign_farmer_agronomist(
                parts[2], str(body.get("agronomist") or ""), str(body.get("reason") or ""), role=role, actor=actor
            ))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "bills":
            bill, dup = app.submit_fpo_bill(parts[2], body, role=role, actor=actor)
            return (200 if dup else 201, {**bill, "duplicate": dup})
        if len(parts) == 4 and parts[:2] == ["api", "bills"] and parts[3] == "approve":
            return (200, app.approve_fpo_bill(parts[2], body, role=role, actor=actor))
        if len(parts) == 4 and parts[:2] == ["api", "bills"] and parts[3] == "reject":
            return (200, app.reject_fpo_bill(parts[2], body, role=role, actor=actor))
        if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "save"]:
            items = body.get("items")
            return (200, app.save_advisory(
                parts[2], items if isinstance(items, list) else [], str(body.get("notes") or ""),
                diagnosis=(None if "diagnosis" not in body else str(body.get("diagnosis") or "")),
                observation=(None if "observation" not in body else str(body.get("observation") or "")),
                role=role, actor=actor, kind=str(body.get("kind") or "product"),
                spoken=str(body["spoken"] or "") if "spoken" in body else None, one_way=body.get("one_way") is True,
                follow_up=body["follow_up"] if isinstance(body.get("follow_up"), bool) else None,
                recommendation=body["recommendation"] if isinstance(body.get("recommendation"), bool) else None,
            ))
        if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "translate"]:
            return (200, app.translate_advisory(parts[2], str(body.get("notes") or ""), save=body.get("save") is True, role=role, actor=actor))
        if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "script"]:
            return (200, app.write_product_script(parts[2], body.get("items") if isinstance(body.get("items"), list) else [], str(body.get("notes") or ""),
                                                  save=body.get("save") is True, again=body.get("again") is True, role=role, actor=actor))
        if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "polish-notes"]:
            return (200, app.polish_field_notes(
                parts[2], notes=str(body.get("notes") or ""), plot_id=str(body.get("plot_id") or ""), role=role, actor=actor,
                mode=str(body.get("mode") or ""),
            ))
        if len(parts) == 5 and parts[:2] == ["api", "farmers"] and parts[3:] == ["advisory", "approve"]:
            raw_fa = body.get("fpo_available")
            return (200, app.approve_advisory(
                parts[2], str(body.get("approved_by") or actor or ""), role=role, actor=actor,
                fpo_available=(None if raw_fa is None else bool(raw_fa)),
                fpo_operator=str(body.get("fpo_operator") or ""),
            ))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "phone":
            app._authorize(parts[2], role=role, actor=actor, write_kind="edit")
            return (200, app.set_phone(parts[2], str(body.get("phone") or "")))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "visits":
            return (201, app.complete_visit(parts[2], str(body.get("agronomist") or ""),
                                              str(body.get("observations") or ""), role=role, actor=actor,
                                              visit_date=str(body.get("visit_date") or "")))
        if len(parts) == 4 and parts[:2] == ["api", "farmers"] and parts[3] == "advisory":
            return (201, app.send_advisory(parts[2], role=role, actor=actor))
        if path == "/api/demo-mode":                         # Real: real calls, emails and WhatsApp; Simulated: none
            if not app.demo_mode:
                return (404, {"error": "no mode switch here"})
            return (200, app.demo_mode.set(bool(body.get("real"))))
        if path == "/api/fpo/email":                          # an FPO's email, for its bill reminders
            return (200, app.set_fpo_email(str(body.get("operator") or ""), str(body.get("email") or "")))
        if len(parts) == 5 and parts[:3] == ["api", "fpo", "orders"] and parts[4] == "ready":
            return (201, app.fpo_ready(parts[3], body.get("bill_amount"), str(body.get("fulfilment") or "pickup"),
                                                 str(body.get("ready_on") or "")))
        if len(parts) == 4 and parts[:2] == ["api", "events"] and parts[3] == "resend":
            return (202, app.resend(parts[2]))
        if path == "/api/v1/outcomes":
            if not app.authorized(auth):
                return 401, {"error": "unauthorized"}
            return (200, app.record_outcome(body))
        if len(parts) == 5 and parts[:3] == ["api", "connect", "cases"]:
            if role == "fpo":
                raise PermissionError("FPO Panel cannot mutate Connect cases")
            return (200, app.connect_case_action(parts[3], parts[4], {**body, **({"actor_id": actor} if actor else {})}))
        if len(parts) == 5 and parts[:3] == ["api", "connect", "farmers"] and parts[4] == "resume":
            if role == "fpo":
                raise PermissionError("FPO Panel cannot resume farmer calls")
            return (200, app.connect_resume_calls(parts[3], body))
        if len(parts) == 5 and parts[:3] == ["api", "connect", "farmers"] and parts[4] == "assign":
            if role not in ("", "admin"):
                raise PermissionError("Only Admin can reassign case owners")
            return (200, app.connect_assign_farmer_owner(parts[3], body))
    except OverflowError as exc:
        return 413, {"error": str(exc)}
    except ConnectApiError as exc:
        return exc.code, {"error": exc.message}
    except PermissionError as exc:
        return 403, {"error": str(exc)}
    except AiProviderError as exc:
        return exc.status_code, {"error": str(exc)}
    except RuntimeError as exc:
        return 409, {"error": str(exc)}
    except ConnectApiError as exc:
        return exc.code, {"error": exc.message}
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
            raw = self.rfile.read(n) if n else b"{}"
            parsed = json.loads(raw or b"{}")
            if not isinstance(parsed, dict):
                raise ValueError("JSON object expected")
            return parsed

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            path = u.path.rstrip("/") or "/"
            if path in ("/", "/index.html"):
                if getattr(app, "page_url", ""):        # the demo's dashboard is up: the same page there, behind its sign-in
                    self.send_response(302)
                    self.send_header("Location", app.page_url)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return None
                return self._send(200, index, "text/html")
            res = route_get(app, path, self.headers.get("Authorization", ""), dict(self.headers), urllib.parse.parse_qs(u.query))
            self._send(*res)

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path.rstrip("/")
            try:
                body = self._body()
            except ValueError as exc:
                return self._send(400, {"error": str(exc)})
            res = route_post(app, path, body, self.headers.get("Authorization", ""), dict(self.headers))
            self._send(*res)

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
