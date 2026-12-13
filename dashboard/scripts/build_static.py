"""Build the static preview of the dashboard (for GitHub Pages).

    python dashboard/scripts/build_static.py [OUT_DIR]      # default: site/

There is no server on GitHub Pages, so:
  * the Decision API page runs the live rule table in the browser (static/rules.js),
    using the rule table, wording and settings exported here from the real service;
  * the generator page shows one recorded run of the real generator (2,000 customers,
    60 days, seed 42) and recorded replays through the real decision service.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATIC = HERE.parent / "src" / "dashboard" / "static"
SEND_COUNTS = (500, 1000, 2000, 5000, 10000)


def record() -> dict:
    from dashboard import paths

    tmp = Path(tempfile.mkdtemp(prefix="dash-static-"))
    paths.VAR, paths.LIVE_RULES = tmp, tmp / "rules"
    paths.DECISION_LOG, paths.DATASET = tmp / "decisions.jsonl", tmp / "dataset"

    from fastapi.testclient import TestClient

    from dashboard.app import build
    from dashboard.decision_tab import REASON_WORDS, VERDICT
    from decision_api.features import REALTIME_FEATURES
    from decision_api.settings import Settings

    with TestClient(build()) as c:
        data = {
            "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "examples": c.get("/api/decision/examples").json(),
            "rules": c.get("/api/decision/rules").json(),
            "reason_words": REASON_WORDS,
            "verdicts": VERDICT,
            "settings": {"degraded_review_amount": Settings().degraded_review_amount},
            "realtime_features": list(REALTIME_FEATURES),
            "broken": c.post("/api/decision/rules/try-broken", json={}).json(),
        }
        print("generating dataset (2,000 customers, 60 days, seed 42)...", flush=True)
        latest = c.post("/api/generator/run", json={"shoppers": 2000, "days": 60, "lucky_number": 42}).json()
        latest["seconds"] = None
        suspects = c.get("/api/generator/suspects").json()
        details = {s["payee"]: c.get(f"/api/generator/suspects/{s['payee']}").json() for s in suspects["suspects"]}
        sends = {}
        for only_bad in (False, True):
            for n in SEND_COUNTS:
                r = c.post("/api/generator/send", json={"count": n, "only_bad": only_bad}).json()
                r["seconds"] = None
                sends[f"{n}|{str(only_bad).lower()}"] = r
                print(f"  replay {n:>6} only_bad={only_bad}: caught {r['caught']}/{r['bad']}", flush=True)
        data["generator"] = {"tricks": c.get("/api/generator/tricks").json()["tricks"], "latest": latest,
                             "suspects": suspects, "suspect_details": details, "sends": sends}
    shutil.rmtree(tmp, ignore_errors=True)
    return data


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "site").resolve()
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(STATIC, out)
    data = record()
    (out / "static-data.js").write_text("window.STATIC_DATA = " + json.dumps(data, separators=(",", ":")) + ";\n")
    index = out / "index.html"
    html = index.read_text()
    html = html.replace('<script src="rules.js"></script>', '<script src="static-data.js"></script>\n  <script src="rules.js"></script>')
    index.write_text(html)
    (out / ".nojekyll").write_text("")
    print(f"static preview written to {out}")


if __name__ == "__main__":
    main()
