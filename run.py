"""Start SkillGap: python run.py  (then open http://localhost:8000 — it opens automatically)."""
import argparse
import threading
import webbrowser

import uvicorn

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to let phones on the same Wi-Fi open it")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    if not a.no_browser:
        threading.Timer(2.5, lambda: webbrowser.open(f"http://localhost:{a.port}")).start()
    print(f"SkillGap is starting on http://localhost:{a.port} (first start builds the synthetic data, ~10 s)")
    uvicorn.run("server.main:app", host=a.host, port=a.port, log_level="warning")
