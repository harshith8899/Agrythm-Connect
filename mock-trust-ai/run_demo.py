"""One command for the advisory-call demo: Agrythm Connect's event handling and the mock Trust AI dashboard together.

    python mock-trust-ai/run_demo.py              real calls through the Sarvam Advisory agent (needs gate0/.env)
    python mock-trust-ai/run_demo.py --simulate   no phone calls, results are simulated

Then open http://127.0.0.1:8090. Not the final product: a local workflow to try calls on real phones.

What it does
- Reads gate0/.env (Sarvam settings, SARVAM_VISIT_APP_ID / _VERSION, GATE0_VISIT_TEST_PHONE) and mock-trust-ai/.env.
- The mock keeps its farmers in Agrythm Connect's farmer tables (ACK-104), in that same local database file.
- Agrythm Connect runs on 127.0.0.1:8000 with its own SQLite file (mock-trust-ai/data/connect-demo.db), never the production
  Supabase database, and without the weather scheduler or the inbound-line watcher, so nothing else is called or changed.
  Weather calls stay simulated here; only advisory calls are real.
- The mock runs on 127.0.0.1:8090 and sends its signed events to that Connect. The shared secret and token come from the
  .env files, or are made up for this run when missing.
- A farmer is called on the team test phone set for them on the dashboard (TEAM_TEST_PHONES), only with consent, unless GATE0_VISIT_TEST_PHONE is set
  (then every call goes to that number).
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "gate0" / "backend"
sys.path[:0] = [str(BACKEND), str(HERE)]

import server as mock_server                                              # noqa: E402
from mock_trust_ai import MockTrustAI                                     # noqa: E402
from weathercall.adapters.dialers import make_visit_dialler               # noqa: E402
from weathercall.adapters.trust_ai_http import TrustAIHttp                # noqa: E402
from weathercall.cli import load_env_file                                 # noqa: E402
from weathercall.server import DEFAULT_ORIGINS, make_handler              # noqa: E402
from weathercall.service import DashboardService                          # noqa: E402
from weathercall.visits import VisitCalls                                 # noqa: E402


def mask(phone: str) -> str:
    digits = "".join(c for c in phone if c.isdigit())
    return ("******" + digits[-4:]) if digits else "(not set)"


def main(argv: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--simulate", action="store_true", help="no phone calls: simulated results")
    a.add_argument("--port", type=int, default=8000, help="Connect's port (default 8000)")
    a.add_argument("--mock-port", type=int, default=8090, help="the dashboard's port (default 8090)")
    args = a.parse_args(argv)

    mock_server.load_env(HERE / ".env")
    load_env_file(BACKEND.parent / ".env")
    env = dict(os.environ)
    secret = env.get("TRUST_AI_WEBHOOK_SECRET") or secrets.token_urlsafe(32)
    token = env.get("TRUST_AI_TOKEN") or secrets.token_urlsafe(32)
    env.update({"TRUST_AI_WEBHOOK_SECRET": secret, "TRUST_AI_TOKEN": token})
    if args.simulate:
        env["GATE0_TELEPHONY"] = "mock"

    dialler, note = make_visit_dialler(env)
    real = bool(getattr(dialler, "live", False))
    if real:
        mode = f"Calls: REAL - Sarvam Advisory agent v{getattr(dialler, 'app_version', '?')}"
    else:
        mode = "Calls: simulated (no phone rings)"
    test_phone = (env.get("GATE0_VISIT_TEST_PHONE") or "").strip()
    if real and test_phone:
        mode += f" - all calls to the test number {mask(test_phone)}"

    (HERE / "data").mkdir(exist_ok=True)
    service = DashboardService(str(HERE / "data" / "connect-demo.db"), env={**env, "GATE0_TELEPHONY": "mock"})
    trust = TrustAIHttp(f"http://127.0.0.1:{args.mock_port}", token)
    visits = VisitCalls(service, env=env, dialler=dialler, trust_ai=trust)
    connect = ThreadingHTTPServer(("127.0.0.1", args.port),
                                  make_handler(service, set(DEFAULT_ORIGINS.split(",")), token=env.get("GATE0_API_TOKEN", ""),
                                               require_auth=True, visits=visits))

    mock = MockTrustAI(db_target=service.db_path,       # the same tables Agrythm Connect uses (ACK-105)
                       env={"CONNECT_EVENTS_URL": f"http://127.0.0.1:{args.port}/api/trust-ai/events",
                            "TRUST_AI_WEBHOOK_SECRET": secret, "TRUST_AI_TOKEN": token, "MOCK_CALL_MODE": mode,
                            "TEAM_TEST_PHONES": env.get("TEAM_TEST_PHONES", ""),
                            "GATE0_VISIT_TEST_PHONE": env.get("GATE0_VISIT_TEST_PHONE", "")})
    dashboard = ThreadingHTTPServer(("127.0.0.1", args.mock_port), mock_server.make_handler(mock))

    for srv in (connect, dashboard):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"Agrythm Connect (demo) on http://127.0.0.1:{args.port}  - database: {service.db_path} (local file, not Supabase)")
    print(f"Trust AI mock dashboard: http://127.0.0.1:{args.mock_port}  - farmer data in the same file;"
          f" team test phones: {len(mock.team) or 'NONE, set TEAM_TEST_PHONES in mock-trust-ai/.env'}")
    print(mode + (f"  [{note}]" if note else ""))
    print("Press Ctrl+C to stop.", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        for srv in (connect, dashboard):
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
