"""Try the farmer Consultation feature on this laptop, with nothing real behind it.

    python mock-trust-ai/consultation_demo.py                 Gemini is a stand-in that gives a fixed answer
    python mock-trust-ai/consultation_demo.py --real-gemini   asks the real Gemini (GEMINI_API_KEY in gate0/.env)

Then open http://127.0.0.1:8095. Consultation is at the top of the page (on a phone: in the bar below).

Everything is made up and kept in a new scratch database, deleted when it stops: no Supabase, no Sarvam, no phone rings, no
email is sent. Of gate0/.env it reads only the Gemini key, and only with --real-gemini.
"""
from __future__ import annotations

import argparse
import io
import math
import struct
import sys
import tempfile
import threading
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "gate0" / "backend"
sys.path[:0] = [str(BACKEND), str(BACKEND / "trust_ai_demo")]

import server as mock_server                                              # noqa: E402
from mock_trust_ai import MockTrustAI                                     # noqa: E402
from weathercall.adapters.farm_data_reader import FarmDataReader          # noqa: E402
from weathercall.consultation import Consultations                        # noqa: E402
from weathercall.preonboarding import PreOnboarding                       # noqa: E402

ANSWERS = {"en": "This is a sample answer. Choose a variety that sells well in your market, and sow when the nights are no longer cold.",
           "hi": "यह एक नमूना जवाब है। अपने बाज़ार में अच्छी बिकने वाली किस्म चुनें, और जब रातें ठंडी न रहें तब बुवाई करें।",
           "kn": "ಇದು ಮಾದರಿ ಉತ್ತರ. ನಿಮ್ಮ ಮಾರುಕಟ್ಟೆಯಲ್ಲಿ ಚೆನ್ನಾಗಿ ಮಾರಾಟವಾಗುವ ತಳಿ ಆರಿಸಿ, ರಾತ್ರಿಯ ಚಳಿ ಕಡಿಮೆಯಾದಾಗ ಬಿತ್ತನೆ ಮಾಡಿ.",
           "te": "ఇది నమూనా సమాధానం. మీ మార్కెట్‌లో బాగా అమ్ముడయ్యే రకం ఎంచుకోండి, రాత్రి చలి తగ్గినప్పుడు విత్తండి."}


def sample_gemini(question: str, context: dict, lang: str) -> dict:
    return {"risk": "safe", "reason": "", "answer": ANSWERS[lang], "summary": "The farmer asked about varieties and sowing time (sample).",
            "model": "gemini-3.5-flash-lite", "input_tokens": 420, "output_tokens": 110, "cost_usd": 0.000401}


def tone() -> bytes:
    """Two seconds of a quiet tone: stands for a recording."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(4000 * math.sin(i * 0.35))) for i in range(16000)))
    return out.getvalue()


def samples(c: Consultations) -> None:
    """One call of every kind, so each page has something to show."""
    farmers = c.subscribers()
    a, b, n = (f["farmer_id"] for f in farmers[:3])
    c.set_plan(a, "starter", "demo")
    c.set_plan(b, "standard", "demo")
    for i in range(9):
        c.ask(b, f"Sample question {i + 1}: when should I sow?", call_id=f"demo-{i}")
        c.call_ended([b], f"demo-{i}", c.now(), 60 + i * 7, {"call_summary": "The farmer asked when to sow.", "transcript": [
            {"speaker": "Farmer", "text": "When should I sow?"}, {"speaker": "Agent", "text": ANSWERS["en"]}]})
    for fid, q in ((a, "Which tomato variety should I sow in January?"), (a, "ಟೊಮೆಟೊ ಎಲೆ ಹಳದಿ ಆಗಿದೆ, ಏನು ಮಾಡಬೇಕು?"), (b, "मेरे पत्तों पर धब्बे हैं, कौन सी दवा डालूं?"), (n, "ఏ విత్తనం మంచిది?")):
        c.try_call(fid, [q])


def main(argv: list[str] | None = None) -> None:
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--port", type=int, default=8095)
    a.add_argument("--real-gemini", action="store_true", help="ask the real Gemini; needs GEMINI_API_KEY in gate0/.env")
    a.add_argument("--empty", action="store_true", help="no sample calls")
    args = a.parse_args(argv)
    env: dict[str, str] = {}
    if args.real_gemini:
        env_file = BACKEND.parent / ".env"
        for line in env_file.read_text(encoding="utf-8").splitlines() if env_file.is_file() else []:
            name, _, value = line.partition("=")
            if name.strip() in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GEMINI_CONSULTATION_MODEL"):
                env[name.strip()] = value.strip().strip("\"'")
        if not (env.get("GEMINI_API_KEY") or env.get("GOOGLE_API_KEY")):
            raise SystemExit("No GEMINI_API_KEY in gate0/.env. Add it there yourself, then start again.")
    (HERE / "data").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=HERE / "data", prefix="consultation-", ignore_cleanup_errors=True) as folder:
        target = str(Path(folder) / "demo.db")
        app = MockTrustAI(db_target=target, env={"MOCK_CALL_MODE": "Calls: simulated (no phone rings)"}, state_path=Path(folder) / "none.json", background=False)
        app.pre = PreOnboarding(target, env={})
        app.consult = Consultations(target, FarmDataReader(target, include_demo=True), env=env, gemini=None if args.real_gemini else sample_gemini)
        app.consult.recording_of = lambda attempt: tone()
        if not args.empty:
            real, app.consult.gemini = app.consult.gemini, sample_gemini          # the sample calls never cost anything
            samples(app.consult)
            app.consult.gemini = real
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port), mock_server.make_handler(app))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        print(f"Consultation demo on http://127.0.0.1:{args.port}  (Gemini: {'REAL' if args.real_gemini else 'sample answers'}; calls simulated; nothing is saved)\n"
              "Press Ctrl+C to stop.", flush=True)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            print("\nstopped")
        finally:
            httpd.shutdown()
            httpd.server_close()
            app.consult.close()
            app.close()


if __name__ == "__main__":
    main()
