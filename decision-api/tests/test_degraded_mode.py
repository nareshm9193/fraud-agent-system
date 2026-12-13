"""Client question: what happens when Valkey, the rules engine or the ML model is unavailable?"""

import json

from conftest import FakeFeatures, FakeModel, event


def post(client, **kw):
    r = client.post("/v1/decisions", json=event(**kw))
    assert r.status_code == 200, r.text
    return r.json()


def test_valkey_down_small_payment_still_decided_by_rules(make_client):
    c = make_client(features=FakeFeatures(fail=True))
    body = post(c, amount=40)
    assert body["components"]["features"] == "error"
    assert body["degraded"] is True
    assert body["decision"] == "allow"


def test_valkey_down_large_payment_goes_to_review(make_client):
    c = make_client(features=FakeFeatures(fail=True))
    body = post(c, amount=800)
    assert body["decision"] == "review"
    assert body["reasons"][-1]["code"] == "DEGRADED_CHECKS"


def test_valkey_down_hard_rules_still_block(make_client):
    c = make_client(features=FakeFeatures(fail=True))
    assert post(c, country="KP")["decision"] == "block"


def test_slow_valkey_times_out_rather_than_blowing_latency(make_client):
    c = make_client(features=FakeFeatures(delay=0.2), features_timeout_ms=10)
    body = post(c, amount=800)
    assert body["components"]["features"] == "timeout"
    assert body["decision"] == "review"
    assert body["latency_ms"] < 50


def test_missing_features_are_null_not_stale(make_client, tmp_path):
    c = make_client(features=FakeFeatures(fail=True))
    body = post(c)
    c.app.state.decision_log  # flushed on client exit below
    c.__exit__(None, None, None)
    rec = json.loads((tmp_path / "log" / "decisions.jsonl").read_text().splitlines()[0])
    assert rec["decision_id"] == body["decision_id"]
    assert all(v is None for v in rec["features"].values())
    assert "card_txn_1m" in rec["features_missing"]


def test_model_down_rules_still_run(make_client):
    c = make_client(model=FakeModel(fail=True))
    body = post(c, amount=900)
    assert body["components"]["model"] == "error"
    assert body["score"] is None
    assert body["decision"] == "review"  # degraded + amount >= 500
    assert post(c, event_id="e2", amount=20)["decision"] == "allow"


def test_rules_and_model_down_fail_closed_by_default(make_client, rules_dir):
    c = make_client(model=FakeModel(fail=True))
    c.app.state.rules.active = None  # simulate no ruleset at all
    body = post(c, amount=5)
    assert body["components"]["rules"] == "error"
    assert body["decision"] == "review"
    assert body["reasons"][-1]["code"] == "NO_CHECKS_AVAILABLE"


def test_rules_and_model_down_fail_open_when_configured(make_client):
    c = make_client(model=FakeModel(fail=True), blind_action="allow")
    c.app.state.rules.active = None
    assert post(c, amount=5)["decision"] == "allow"


def test_bad_rules_edit_keeps_last_known_good(client, rules_dir):
    assert client.post("/v1/rules/reload").json()["active_version"] == "v1"
    (rules_dir / "fraud_rules.jdm.json").write_text("{not json")
    (rules_dir / "manifest.json").write_text(json.dumps({"version": "v2", "file": "fraud_rules.jdm.json"}))
    r = client.post("/v1/rules/reload")
    assert r.status_code == 422
    assert r.json()["detail"]["still_active_version"] == "v1"
    status = client.get("/v1/rules").json()
    assert status["version"] == "v1" and "JSON" in status["last_error"]
    assert post(client, country="IR")["decision"] == "block"  # old rules still live


def test_rule_with_unknown_reason_code_rejected(client, rules_dir):
    path = rules_dir / "fraud_rules.jdm.json"
    path.write_text(path.read_text().replace('"\\"SANCTIONED_COUNTRY\\""', '"\\"TYPO_CODE\\""'))
    (rules_dir / "manifest.json").write_text(json.dumps({"version": "v3", "file": "fraud_rules.jdm.json"}))
    r = client.post("/v1/rules/reload")
    assert r.status_code == 422 and "TYPO_CODE" in r.json()["detail"]["error"]


def test_readyz_reports_not_ready_without_rules(make_client, rules_dir):
    (rules_dir / "manifest.json").unlink()
    c = make_client()
    assert c.get("/healthz").status_code == 200
    r = c.get("/readyz")
    assert r.status_code == 503 and r.json()["ready"] is False
    assert post(c)["decision"] == "review"  # BLIND_ACTION default
