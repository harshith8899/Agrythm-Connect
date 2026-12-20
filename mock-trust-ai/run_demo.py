"""One command for the advisory-call demo: Agrythm Connect's event handling and the mock Trust AI dashboard together.

    python mock-trust-ai/run_demo.py              real calls through the Sarvam Advisory agent (needs gate0/.env)
    python mock-trust-ai/run_demo.py --simulate   no phone calls, results are simulated
    add --dashboard to also open the Agrythm Connect dashboard on http://localhost:5174, showing this demo (not production)

Then open http://127.0.0.1:8090. Not the final product: a local workflow to try calls on real phones.

What it does
- Reads gate0/.env (Sarvam settings, SARVAM_VISIT_APP_ID / _VERSION, GATE0_VISIT_TEST_PHONE) and mock-trust-ai/.env.
- The mock keeps its farmers in Agrythm Connect's farmer tables (ACK-104) in the Agrythm Connect Supabase database
  (GATE0_DATABASE_URL from gate0/.env), where the Farmer Directory lists them. --local-farm-data keeps them in the local
  file instead (also used when GATE0_DATABASE_URL is not set).
- Agrythm Connect runs on 127.0.0.1:8000. Its call records stay in a local SQLite file (mock-trust-ai/data/connect-demo.db),
  never the production call tables, and it runs without the weather scheduler or the inbound-line watcher, so nothing
  else is called or changed.
  Demo farmers (demo_data.json) are always simulated; farmers added in the mock are real farmers and get real calls
  (weather, visit and advisory), unless --simulate.
- The mock runs on 127.0.0.1:8090 and sends its signed events to that Connect. The shared secret and token come from the
  .env files, or are made up for this run when missing.
  - --dashboard starts the Agrythm Connect dashboard (gate0/frontend, Vite) on port 5174 and points it at this demo:
  GATE0_PROXY_TARGET and GATE0_API_TOKEN from frontend/.env.local (the hosted backend) are overridden for that run only,
  so the production token never reaches the demo and production data never shows. Sign in with the static demo login printed
  at start: DEMO_ADMIN_USER / DEMO_ADMIN_PASSWORD from mock-trust-ai/.env, or user "demo" and a new password each run.
- A farmer is called on the team test phone set for them on the dashboard (TEAM_TEST_PHONES), only with consent, unless GATE0_VISIT_TEST_PHONE is set
  (then every call goes to that number).
"""
from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "gate0" / "backend"
sys.path[:0] = [str(BACKEND), str(BACKEND / "trust_ai_demo")]

import server as mock_server                                              # noqa: E402
from weathercall.preonboarding import PreOnboarding                       # noqa: E402
from mock_trust_ai import MockTrustAI                                     # noqa: E402
from weathercall import db                                                # noqa: E402
from weathercall.adapters.dialers import MockVisitDialler, make_dialler, make_visit_dialler   # noqa: E402
from weathercall.adapters.mailer import NullMailer, make_mailer           # noqa: E402
from weathercall.adapters.msg91_whatsapp import NullWhatsApp, make_whatsapp   # noqa: E402
from weathercall.preonboarding import make_sender                         # noqa: E402
from weathercall.adapters.trust_ai_http import TrustAIHttp                # noqa: E402
from weathercall.cli import load_env_file                                 # noqa: E402
from weathercall.server import DEFAULT_ORIGINS, make_handler, start_consultation              # noqa: E402
from weathercall.service import DashboardService                          # noqa: E402
from weathercall.visits import VisitCalls                                 # noqa: E402


def mask(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    return ("******" + digits[-4:]) if digits else "(not set)"


def main(argv: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--whatsapp", action="store_true", help="no longer needed: use the Real / Simulated switch on the page")
    a.add_argument("--simulate", action="store_true", help="no calling-hours limit (the demo always starts Simulated; switch on the page)")
    a.add_argument("--port", type=int, default=8000, help="Connect's port (default 8000)")
    a.add_argument("--mock-port", type=int, default=8090, help="the mock dashboard's port (default 8090)")
    a.add_argument("--dashboard", action="store_true", help="also start the Agrythm Connect dashboard on this demo")
    a.add_argument("--dashboard-port", type=int, default=5174, help="the Agrythm Connect dashboard's port (default 5174)")
    a.add_argument("--local-farm-data", action="store_true", help="farmer tables in the local file, not Supabase")
    args = a.parse_args(argv)

    mock_server.load_env(HERE / ".env")
    load_env_file(BACKEND.parent / ".env")
    env = dict(os.environ)
    secret = env.get("TRUST_AI_WEBHOOK_SECRET") or secrets.token_urlsafe(32)
    token = env.get("TRUST_AI_TOKEN") or secrets.token_urlsafe(32)
    env.update({"TRUST_AI_WEBHOOK_SECRET": secret, "TRUST_AI_TOKEN": token})
    env.setdefault("GATE0_VISIT_CALL_DELAY_HOURS", "0.05")
    env.setdefault("GATE0_ADVISORY_FPO_WAIT", "0.05")
    env.setdefault("GATE0_SPRAY_DELAY_MIN", "3")
    env.setdefault("FPO_DELIVERY_FOLLOWUP_MIN", "3")
    env.setdefault("FPO_DELIVERY_RETRY_MIN", "3")
    env.setdefault("GATE0_TEST_RETRY_3M", "on")
    env.setdefault("GATE0_CALL_WINDOW", "00:00-23:59")
    real_env = dict(env)                                 # what Real uses on the page's switch
    if args.simulate:
        env["GATE0_TELEPHONY"] = "mock"
        env["GATE0_VISIT_CALL_HOURS"] = "off"

    dialler, note = make_visit_dialler(env)
    real = bool(getattr(dialler, "live", False))
    if real:
        mode = f"Calls: REAL - Sarvam Advisory agent v{getattr(dialler, 'app_version', '?')} (3-minute delay per trigger)"
    else:
        mode = "Calls: simulated (3-minute delay per trigger, no phone rings)" if args.simulate else "Calls: simulated (no phone rings)"
    test_phone = (env.get("GATE0_VISIT_TEST_PHONE") or "").strip()
    if real and test_phone:
        mode += f" - all calls to the test number {mask(test_phone)}"

    (HERE / "data").mkdir(exist_ok=True)
    # weather calls follow the same mode as the visit calls: real for real farmers (unless --simulate); a demo (test)
    # farmer's calls are always simulated, whatever the mode
    service = DashboardService(str(HERE / "data" / "connect-demo.db"), env=env)
    service.app_settings.modes_skip_hours = True        # Testing and Immediate also ring at night: here only, never live
    supabase = (env.get("GATE0_DATABASE_URL") or "").strip()
    on_supabase = db.is_postgres(supabase) and not args.local_farm_data
    farm_target = supabase if on_supabase else service.db_path      # where the farmer tables are
    trust = TrustAIHttp(f"http://127.0.0.1:{args.mock_port}", token)
    visits = VisitCalls(service, env=env, dialler=dialler, trust_ai=trust)
    demo_user = (env.get("DEMO_ADMIN_USER") or "demo").strip()
    readable = "abcdefghjkmnpqrstuvwxyz23456789"             # no look-alikes (0/O, 1/l/I): easy to type from the terminal
    # set your own in mock-trust-ai/.env (never in git); otherwise a new one each run, so no known password is in the code
    demo_password = (env.get("DEMO_ADMIN_PASSWORD") or "").strip() or "".join(secrets.choice(readable) for _ in range(10))
    origins = set(DEFAULT_ORIGINS.split(",")) | {f"http://localhost:{args.dashboard_port}", f"http://127.0.0.1:{args.dashboard_port}"}
    mock = MockTrustAI(db_target=farm_target,           # the same tables Agrythm Connect uses (ACK-105)
                       env={"CONNECT_EVENTS_URL": f"http://127.0.0.1:{args.port}/api/trust-ai/events",
                            "CONNECT_BASE_URL": f"http://127.0.0.1:{args.port}",
                            "CONNECT_API_TOKEN": env.get("GATE0_API_TOKEN", ""),
                            "TRUST_AI_WEBHOOK_SECRET": secret, "TRUST_AI_TOKEN": token, "MOCK_CALL_MODE": mode,
                            "TEAM_TEST_PHONES": env.get("TEAM_TEST_PHONES", ""),
                            "GATE0_VISIT_TEST_PHONE": env.get("GATE0_VISIT_TEST_PHONE", ""),
                            "GEMINI_API_KEY": env.get("GEMINI_API_KEY", ""),
                            "GOOGLE_API_KEY": env.get("GOOGLE_API_KEY", ""),
                            "GOOGLE_SHEETS_KEY": env.get("GOOGLE_SHEETS_KEY", ""), "FIELD_SHEET": env.get("FIELD_SHEET", ""),
                            "GEMINI_OCR_MODEL": env.get("GEMINI_OCR_MODEL", ""),
                            "GEMINI_NOTES_MODEL": env.get("GEMINI_NOTES_MODEL", ""),
                            "FPO_OCR_PROVIDER": env.get("FPO_OCR_PROVIDER", ""),
                            "TESSERACT_CMD": env.get("TESSERACT_CMD", "")})
    # soil test messages: kept in the local file, and simulated unless --whatsapp. Replies need a public address, so they
    # do not reach this demo.
    mock.pre = PreOnboarding(service.db_path, env={**env, "PREONBOARDING_WHATSAPP": "on"} if args.whatsapp else {})
    service.app_settings.bind_pre(mock.pre)
    service.app_settings.bind_bills(mock.bills)
    mock.visit_wait = lambda: visits.call_delay            # the page says Connect's real wait before a visit call
    # its tables stay in the local file, like the call records; the farmers come from where the farmer tables are
    start_consultation(service, visits, service.db_path, farm_target, env)
    mock.demo_mode = DemoMode(service, visits, mock, real_env)
    mock.demo_mode.set(False)                            # always starts Simulated: Real is chosen on the page
    connect = ThreadingHTTPServer(("127.0.0.1", args.port),
                                  make_handler(service, origins, token=env.get("GATE0_API_TOKEN", ""), admin_user=demo_user,
                                               admin_password=demo_password, require_auth=True, visits=visits,
                                               farm_target=farm_target, mock=mock))
    dashboard = ThreadingHTTPServer(("127.0.0.1", args.mock_port), mock_server.make_handler(mock))

    for srv in (connect, dashboard):
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    def visit_retries() -> None:                         # ACK-79: places visit-call retries when due. Only these: the
        while True:                                      # service's full tick also syncs Sarvam, which the demo leaves off
            try:
                visits.run_due_retries()
                mock.pre.run_due()
                service.app_settings.deliver()
            except Exception:
                pass
            time.sleep(1)
    threading.Thread(target=visit_retries, daemon=True).start()
    print(f"Agrythm Connect (demo) on http://127.0.0.1:{args.port}  - call records: {service.db_path} (local file)")
    print("Farmer tables: " + ("Agrythm Connect Supabase (shown in the Farmer Directory)" if on_supabase
                               else "the same local file"))
    print(f"Trust AI mock dashboard: http://127.0.0.1:{args.mock_port}  -"
          " demo farmers (TA-F001..TA-F003): simulated calls; farmers you add: real calls")
    ready = mock.demo_mode.status()["ready"]
    print("Calls: SIMULATED (switch to Real at the top of the Mock Trust AI page). Emails and WhatsApp go out when set up. Set up: "
          + ", ".join(f"{k} {'yes' if v else 'no (not set up in gate0/.env)'}" for k, v in ready.items()))
    web = start_dashboard(args.port, args.dashboard_port) if args.dashboard else None
    if web:
        mock.page_url = f"http://127.0.0.1:{args.dashboard_port}/mock-trust-ai.html"    # one sign-in for both pages
        print(f"Agrythm Connect dashboard (this demo, not production): http://127.0.0.1:{args.dashboard_port}")
        print(f"   sign in with  username: {demo_user}   password: {demo_password}")
        print("   (port 5173 is the normal dashboard, which shows production: this login does not work there)")
    print("Press Ctrl+C to stop.", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        for srv in (connect, dashboard):
            srv.shutdown()
            srv.server_close()
        if web:
            stop_dashboard(web)


class DemoMode:
    """The page's Real / Simulated switch (user, 17 Dec 2026). It is about the calls only: Simulated, no phone rings;
    Real, the calls are placed. Emails and WhatsApp messages always go out when gate0/.env sets them up, in both modes.
    A part that is not set up stays off and the page says so. Demo (test) farmers' calls are always simulated."""

    def __init__(self, service, visits, mock, env: dict):
        sim = {**env, "GATE0_TELEPHONY": "mock"}
        mask_to = (env.get("GATE0_VISIT_TEST_PHONE") or "").strip()
        self.test_phone = mask(mask_to) if mask_to else ""
        # (what it is, the object, its attribute, the real one, the simulated one)
        self._parts = [
            ("calls", visits, "dialler", make_visit_dialler(env)[0], MockVisitDialler()),
            ("calls", service, "dialler", make_dialler(env)[0], make_dialler(sim)[0]),
            ("email", service, "mailer", make_mailer(env), NullMailer()),
            ("whatsapp", service, "whatsapp", make_whatsapp(env), NullWhatsApp()),
            ("whatsapp", mock.pre, "sender", make_sender({**env, "PREONBOARDING_WHATSAPP": "on"}), None),
        ]
        for name, _, _, _, sim_part in self._parts:
            if name == "calls":
                sim_part.simulate = True                  # Connect keeps simulated and real calls apart by this
        self.service, self.visits = service, visits
        self.real = False
        self._lock = threading.Lock()

    @staticmethod
    def _ready(x) -> bool:
        return x is not None and bool(getattr(x, "live", True))

    def set(self, real: bool) -> dict:
        with self._lock:
            for name, obj, attr, live, sim in self._parts:
                setattr(obj, attr, live if real or name != "calls" else sim)   # messages go out in both modes
            if real and not self.real:                       # as on the live server: what was simulated never happened
                self.visits.drop_simulated()
                self.service.forget_simulated_today()
            self.real = bool(real)
        print(f"Calls: {'REAL' if real else 'simulated (no phone rings)'}", flush=True)
        return self.status()

    def status(self) -> dict:
        parts = {}
        for name, _, _, live, _ in self._parts:
            ok = parts.get(name, True) and self._ready(live)
            parts[name] = ok
        return {"real": self.real, "test_phone": self.test_phone,
                "parts": {k: ("simulated" if k == "calls" and not self.real else "real" if ok else "not set up")
                          for k, ok in parts.items()},
                "ready": {k: ok for k, ok in parts.items()}}


def stop_dashboard(proc) -> None:
    """npm starts node under it: on Windows the whole tree must be stopped, or the dashboard keeps running."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        proc.terminate()


def start_dashboard(api_port: int, port: int):
    """Starts the Agrythm Connect dashboard (Vite dev server) pointed at this demo. Returns the process, or None."""
    frontend = BACKEND.parent / "frontend"
    npm = shutil.which("npm")
    if not npm or not (frontend / "node_modules").is_dir():
        print("Dashboard not started: needs Node.js and 'npm install' in gate0/frontend first.")
        return None
    env = {**os.environ, "GATE0_PROXY_TARGET": f"http://127.0.0.1:{api_port}", "GATE0_API_TOKEN": "", "VITE_API_URL": ""}
    # 127.0.0.1 explicitly: then both http://127.0.0.1:<port> and http://localhost:<port> open it
    return subprocess.Popen([npm, "run", "dev", "--", "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
                            cwd=str(frontend), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


if __name__ == "__main__":
    main()
