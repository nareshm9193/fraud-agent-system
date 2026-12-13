"""End-to-end through the dashboard API, using the real Decision API and generator."""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(tmp_path_factory, monkeypatch_module):
    var = tmp_path_factory.mktemp("var")
    from dashboard import paths
    for name, sub in (("VAR", ""), ("LIVE_RULES", "rules"), ("DECISION_LOG", "decisions.jsonl"), ("DATASET", "dataset")):
        monkeypatch_module.setattr(paths, name, var / sub if sub else var)
    from dashboard.app import build
    with TestClient(build()) as c:
        yield c


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_examples_give_the_expected_answers(client):
    want = {"coffee": "allow", "far-away": "block", "new-account": "review", "laptop": "allow", "car": "review"}
    for ex, decision in want.items():
        r = client.post("/api/decision/check", json={"example": ex}).json()
        assert r["decision"] == decision, ex
        assert r["reasons"] and r["label"] and r["policy"]
        # the trace agrees with the engine: a rule fired exactly when all its conditions passed
        for t in r["trace"]:
            assert t["fired"] == all(c["pass"] for c in t["conditions"]), (ex, t["id"])


def test_story_outcome_and_label_are_logged(client):
    d = client.post("/api/decision/check", json={"example": "new-account"}).json()["decision_id"]
    client.post(f"/api/decision/{d}/outcome", json={"status": "charged_back"})
    s = client.post(f"/api/decision/{d}/label", json={"label": "fraud"}).json()
    assert [e["kind"] for e in s["events"]] == ["decision", "outcome", "label"]
    assert [e["tone"] for e in s["events"]] == ["amber", "red", "red"]


def test_broken_rules_are_refused_and_v1_keeps_running(client):
    r = client.post("/api/decision/rules/try-broken", json={}).json()
    assert r["accepted"] is False and r["still_running"] == "v1" and r["mistake"] == "SANCTIONED_CUNTRY"
    assert client.post("/api/decision/check", json={"example": "far-away"}).json()["decision"] == "block"
    rules = client.get("/api/decision/rules").json()
    assert len(rules["rules"]) == 7 and any(x["practice"] for x in rules["rules"])


def test_memory_box_down_means_safe_mode(client):
    client.post("/api/decision/helpers/down", json={})
    try:
        assert client.post("/api/decision/check", json={"example": "coffee"}).json()["decision"] == "allow"
        laptop = client.post("/api/decision/check", json={"example": "laptop"}).json()
        assert laptop["decision"] == "review" and laptop["safe_mode"]
        assert any(c["pass"] is None for t in laptop["trace"] for c in t["conditions"])  # features show "no data"
    finally:
        client.post("/api/decision/helpers/up", json={})


def test_custom_payment(client):
    r = client.post("/api/decision/check", json={"amount": 25, "country": "KP", "how": "shop", "account_age_days": 900}).json()
    assert r["decision"] == "block"


def test_generator_run_suspects_and_send(client):
    r = client.post("/api/generator/run", json={"shoppers": 300, "days": 14, "lucky_number": 7,
                                                "tricks": ["app_scam", "card_testing"]}).json()
    assert r["ready"] and r["payments"] > 1000 and r["bad"] > 0
    assert {t["id"] for t in r["tricks"] if t["count"]} <= {"app_scam", "card_testing"}
    s = client.get("/api/generator/suspects").json()["suspects"]
    assert s and s[0]["sudden"]
    d = client.get(f"/api/generator/suspects/{s[0]['payee']}").json()
    assert d["people"] >= 5
    sent = client.post("/api/generator/send", json={"count": 200}).json()
    assert sent["sent"] == 200 and sum(sent["answers"].values()) == 200


def test_real_decision_api_is_mounted(client):
    assert client.get("/decision-api/healthz").json()["status"] == "ok"
    assert client.get("/decision-api/v1/rules").json()["version"] == "v1"
