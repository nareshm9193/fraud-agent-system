"""Plain-text formatting for the demo commands."""

import json
import sys
import textwrap
from datetime import datetime

kind = sys.argv[1]
data = json.load(sys.stdin)

if kind == "decision":
    word = {"allow": "approved", "review": "review", "block": "blocked"}[data["decision"]]
    print(f"{word:<10}{data['latency_ms']:.1f} ms")
    for r in data["reasons"]:
        print(textwrap.fill(r["text"].lower(), 58, initial_indent="  ", subsequent_indent="  "))
    if data["degraded"]:
        print("  (feature store unavailable, decided in safe mode)")
elif kind == "history":
    for r in data:
        t = datetime.fromtimestamp(r["logged_at"]).strftime("%H:%M:%S")
        if r["type"] == "decision":
            print(f"{t}  decision  {r['decision']:<8}{', '.join(r['reasons']).lower().replace('_', ' ')}")
        elif r["type"] == "outcome":
            print(f"{t}  outcome   {r['status'].replace('_', ' ')}")
        else:
            print(f"{t}  label     {r['label']} (by {r['source']})")
elif kind == "reload":
    if "active_version" in data:
        print(f"loaded {data['active_version']}")
    else:
        err = data["detail"]["error"].split(": ", 1)[1].replace(" (add it to reasons.py)", "")
        print(f"rejected: {err}")
        print(f"still live: {data['detail']['still_active_version']}")
elif kind == "rules":
    n = len(json.load(open("demo/out/rules/fraud_rules.jdm.json"))["nodes"][1]["content"]["rules"])
    since = datetime.fromisoformat(data["loaded_at"]).astimezone().strftime("%H:%M")
    print(f"ruleset {data['version']}, {n} rules, live since {since}")
