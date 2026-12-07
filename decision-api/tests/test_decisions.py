from conftest import FakeFeatures, FakeModel, event


def post(client, **kw):
    r = client.post("/v1/decisions", json=event(**kw))
    assert r.status_code == 200, r.text
    return r.json()


def test_normal_payment_is_allowed(client):
    body = post(client)
    assert body["decision"] == "allow"
    assert body["degraded"] is False
    assert body["components"] == {"features": "not_configured", "rules": "ok", "model": "not_configured"}
    assert body["versions"]["ruleset"] == "v1"
    assert body["decision_id"].startswith("d_")


def test_sanctioned_country_blocked_with_reason(client):
    body = post(client, country="IR")
    assert body["decision"] == "block"
    assert body["reasons"][0]["code"] == "SANCTIONED_COUNTRY"
    assert body["reasons"][0]["text"]


def test_large_amount_reviewed(client):
    assert post(client, amount=15000)["decision"] == "review"


def test_new_account_large_transfer_reviewed(client):
    body = post(client, channel="bank_transfer", card_id=None, payee_id="payee_1", amount=2000,
                account_created_at="2026-01-08T00:00:00Z")
    assert body["decision"] == "review"
    assert "NEW_ACCOUNT_LARGE_TRANSFER" in [r["code"] for r in body["reasons"]]


def test_allow_list(client):
    assert post(client, account_id="acc_000001")["decision"] == "allow"


def test_block_beats_allow_list(client):
    assert post(client, account_id="acc_000001", country="KP")["decision"] == "block"


def test_reasons_capped_at_three(make_client):
    c = make_client(features=FakeFeatures({"card_txn_1m": 9, "device_distinct_cards_1h": 9}))
    body = post(c, country="IR", amount=20000)
    assert body["decision"] == "block"
    assert len(body["reasons"]) == 3


def test_velocity_rules_fire_once_features_exist(make_client):
    c = make_client(features=FakeFeatures({"card_txn_1m": 6}))
    body = post(c)
    assert body["decision"] == "block"
    assert body["reasons"][0]["code"] == "CARD_VELOCITY"


def test_shadow_rule_logged_but_does_not_act(make_client):
    c = make_client(features=FakeFeatures({"payee_new_senders_1h": 12}))
    body = post(c, channel="bank_transfer", card_id=None, payee_id="payee_scam", amount=300)
    assert body["decision"] == "allow"
    assert [h["rule_id"] for h in body["rule_hits"]] == ["R007"]
    assert body["rule_hits"][0]["mode"] == "shadow"
    assert c.get("/v1/rules").json()["shadow_hit_rate"] == {"R007": 1.0}


def test_model_score_thresholds(make_client):
    assert post(make_client(model=FakeModel(0.95)))["decision"] == "block"
    assert post(make_client(model=FakeModel(0.7)))["decision"] == "review"
    body = post(make_client(model=FakeModel(0.1)))
    assert body["decision"] == "allow" and body["score"] == 0.1 and body["versions"]["model"] == "lgbm-test"


def test_validation_rejects_bad_payloads(client):
    assert client.post("/v1/decisions", json=event(amount=-1)).status_code == 422
    assert client.post("/v1/decisions", json=event(currency="usd")).status_code == 422
    assert client.post("/v1/decisions", json=event(channel="bank_transfer", payee_id=None)).status_code == 422
    assert client.post("/v1/decisions", json=event(card_id=None)).status_code == 422
    assert client.post("/v1/decisions", json={**event(), "unexpected": 1}).status_code == 422


def test_idempotent_retry_returns_same_decision(client):
    a = post(client, event_id="evt_retry")
    b = post(client, event_id="evt_retry")
    assert a["decision_id"] == b["decision_id"]


def test_same_event_id_different_payload_conflicts(client):
    post(client, event_id="evt_dup")
    r = client.post("/v1/decisions", json=event(event_id="evt_dup", amount=999))
    assert r.status_code == 409
