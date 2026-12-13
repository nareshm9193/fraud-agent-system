"""fraudgen command line: generate | patterns | replay."""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from fraudgen.config import GeneratorConfig
from fraudgen.generator import generate
from fraudgen.output import iter_requests, read_transactions, write_dataset
from fraudgen.patterns import load_plugins


def _cmd_generate(a: argparse.Namespace) -> int:
    cfg = GeneratorConfig.from_yaml(a.config) if a.config else GeneratorConfig()
    for key in ("seed", "n_customers", "days"):
        if getattr(a, key) is not None:
            setattr(cfg, key, getattr(a, key))
    if a.patterns is not None:
        wanted = [p for p in a.patterns.split(",") if p]
        cfg.patterns = {p: cfg.patterns.get(p, {}) for p in wanted}
    cfg.__post_init__()
    t0 = time.perf_counter()
    ds = generate(cfg)
    manifest = write_dataset(ds, a.out, a.format)
    if a.json:
        print(json.dumps(manifest["summary"], indent=2))
    else:
        print(_summary_text(manifest["summary"], cfg, a.out, time.perf_counter() - t0))
    return 0


def _summary_text(s: dict, cfg: GeneratorConfig, out: Path, seconds: float) -> str:
    lines = [
        f"{s['transactions']:,} payments, {cfg.n_customers:,} customers, {cfg.days} days",
        f"{s['fraud_events']:,} fraudulent ({s['fraud_rate']:.2%})",
    ]
    for name, v in sorted(s["by_pattern"].items(), key=lambda kv: -kv[1]["events"]):
        lines.append(f"  {name.replace('_', ' '):<18}{v['events']:>5}")
    lines.append(f"saved to {out} in {seconds:.1f}s")
    return "\n".join(lines)


def _cmd_patterns(_: argparse.Namespace) -> int:
    for name, cls in sorted(load_plugins().items()):
        print(f"{name}\n  what:    {cls.description}\n  signals: {cls.signals}\n  params:  {cls.defaults}\n")
    return 0


def _cmd_replay(a: argparse.Namespace) -> int:
    df = read_transactions(a.data)
    if a.only_fraud:
        df = df[df["is_fraud"]]
    prev = None
    sent = errors = 0
    for req, labels in iter_requests(df):
        if a.limit and sent >= a.limit:
            break
        t = req["event_time"]
        if a.speed and prev is not None:
            gap = (_epoch(t) - _epoch(prev)) / a.speed
            time.sleep(min(max(gap, 0.0), a.max_sleep))
        prev = t
        if a.post:
            try:
                resp = _post(a.post, req)
                print(json.dumps({"event_id": req["event_id"], "truth": labels, "decision": resp}))
            except (urllib.error.URLError, TimeoutError) as exc:
                errors += 1
                print(json.dumps({"event_id": req["event_id"], "error": str(exc)}), file=sys.stderr)
        else:
            print(json.dumps(req if not a.with_labels else {**req, "_labels": labels}))
        sent += 1
    print(f"replayed {sent} events, {errors} errors", file=sys.stderr)
    return 1 if errors else 0


def _epoch(iso: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="fraudgen", description="Synthetic labelled payment-fraud data.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="generate a labelled dataset")
    g.add_argument("--config", type=Path, help="YAML config (default: built-in defaults)")
    g.add_argument("--seed", type=int)
    g.add_argument("--customers", dest="n_customers", type=int)
    g.add_argument("--days", type=int)
    g.add_argument("--patterns", help="comma-separated subset of patterns to inject ('' for none)")
    g.add_argument("--format", choices=["parquet", "csv"], default="parquet")
    g.add_argument("--out", type=Path, default=Path("data/default"))
    g.add_argument("--json", action="store_true", help="print the summary as JSON")
    g.set_defaults(func=_cmd_generate)

    p = sub.add_parser("patterns", help="list available fraud patterns")
    p.set_defaults(func=_cmd_patterns)

    r = sub.add_parser("replay", help="stream a dataset as Decision API requests (JSONL or HTTP POST)")
    r.add_argument("data", type=Path, help="dataset directory or transactions file")
    r.add_argument("--post", metavar="URL", help="POST each event, e.g. http://localhost:8000/v1/decisions")
    r.add_argument("--speed", type=float, default=0.0, help="time compression, e.g. 3600 = 1 h per second; 0 = no waiting")
    r.add_argument("--max-sleep", type=float, default=2.0, help="cap on any single wait, seconds")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--only-fraud", action="store_true")
    r.add_argument("--with-labels", action="store_true", help="include ground truth under _labels (JSONL mode only)")
    r.set_defaults(func=_cmd_replay)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
