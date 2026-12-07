"""The static preview (GitHub Pages) decides payments in the browser with static/rules.js.
Check it gives the same decision, rule hits and reasons as the real Python service."""

import itertools
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RULES_JS = Path(__file__).resolve().parents[1] / "src" / "dashboard" / "static" / "rules.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

RUNNER = r"""
const R = require(process.argv[1]);
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = input.cases.map((c) => {
  const tr = R.trace(input.rules, c.context);
  const d = R.decide(tr, c.context.transaction.amount, c.degraded, input.settings, input.reason_words);
  return {decision: d.decision, fired: tr.filter((t) => t.fired).map((t) => t.id), reasons: d.reasons.map((r) => r.code),
          policy: d.policy};
});
process.stdout.write(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    var = tmp_path_factory.mktemp("var")
    from dashboard import paths
    mp = pytest.MonkeyPatch()
    for name, sub in (("VAR", ""), ("LIVE_RULES", "rules"), ("DECISION_LOG", "decisions.jsonl"), ("DATASET", "dataset")):
        mp.setattr(paths, name, var / sub if sub else var)
    from dashboard.app import build
    with TestClient(build()) as c:
        yield c
    mp.undo()


def test_browser_rules_match_the_python_service(client):
    from dashboard.decision_tab import FEATURE_STORE, REASON_WORDS, PaymentIn, build_event
    from decision_api.features import REALTIME_FEATURES, derived_features
    from decision_api.settings import Settings

    rules = client.get("/api/decision/rules").json()["rules"]
    grid = itertools.product([6.2, 120, 499, 500, 900, 999, 1000, 2400, 9999, 10000, 15000],
                             ["US", "GB", "IR", "KP", "NG"], ["shop", "online", "transfer"], [0, 3, 6, 7, 30, 1300],
                             [True, False])
    cases, expected = [], []
    for amount, country, how, age, up in grid:
        client.post(f"/api/decision/helpers/{'up' if up else 'down'}", json={})
        body = {"amount": amount, "country": country, "how": how, "account_age_days": age}
        r = client.post("/api/decision/check", json=body).json()
        event, _ = build_event(PaymentIn(**body))
        features = {k: (0 if up else None) for k in REALTIME_FEATURES}
        context = {"transaction": event.model_dump(mode="json"), "derived": derived_features(event), "features": features}
        cases.append({"context": context, "degraded": not up})
        expected.append({"decision": r["decision"], "fired": [t["id"] for t in r["trace"] if t["fired"]],
                         "reasons": [x["code"] for x in r["reasons"] if x["code"] != "NO_RULE_FIRED"], "policy": r["policy"]})
    FEATURE_STORE.up = True

    payload = json.dumps({"rules": rules, "cases": cases, "settings": {"degraded_review_amount": Settings().degraded_review_amount},
                          "reason_words": REASON_WORDS})
    res = subprocess.run([NODE, "-e", RUNNER, str(RULES_JS)], input=payload, capture_output=True, text=True, check=True)
    got = json.loads(res.stdout)
    assert len(got) == len(expected) > 1000
    mismatches = [(c["context"]["transaction"], e, g) for c, e, g in zip(cases, expected, got) if e != g]
    assert not mismatches, mismatches[:3]
