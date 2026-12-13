"""Edge cases from review: timezones, retries (re-serialised and concurrent) and a failing log writer."""

import asyncio
import json

import httpx
import pytest
from conftest import FakeFeatures, event

from decision_api.app import create_app
from decision_api.decision_log import DecisionLog
from decision_api.settings import Settings


def test_naive_and_aware_timestamps_are_both_accepted(client):
    r = client.post("/v1/decisions", json=event(event_id="evt_tz", event_time="2026-01-01T10:00:00Z",
                                                 account_created_at="2026-01-01T00:00:00"))
    assert r.status_code == 200
    assert r.json()["decision"] == "allow"


def test_naive_timestamp_is_read_as_utc(client, make_client):
    # 3-day-old account sending a large transfer: R004 must fire whichever way the dates are written
    body = event(event_id="evt_tz_new", event_time="2026-01-10T12:00:00", account_created_at="2026-01-07T12:00:00Z",
                 channel="bank_transfer", payee_id="payee_1", card_id=None, amount=2000)
    r = client.post("/v1/decisions", json=body).json()
    assert r["decision"] == "review" and [h["rule_id"] for h in r["rule_hits"]] == ["R004"]


def test_retry_with_reordered_keys_and_float_spelling_is_the_same_event(client):
    first = client.post("/v1/decisions", json=event(event_id="evt_reorder", amount=120)).json()
    body = dict(reversed(list(event(event_id="evt_reorder", amount=120.0).items())))
    raw = json.dumps(body, indent=2)  # different whitespace and key order, same event
    again = client.post("/v1/decisions", content=raw, headers={"content-type": "application/json"})
    assert again.status_code == 200
    assert again.json()["decision_id"] == first["decision_id"]


@pytest.mark.anyio
async def test_concurrent_retries_are_scored_once(tmp_path, rules_dir):
    log_path = tmp_path / "log" / "decisions.jsonl"
    app = create_app(Settings(rules_dir=rules_dir, decision_log_path=log_path, features_timeout_ms=500),
                     features=FakeFeatures(delay=0.05))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            body = event(event_id="evt_race")
            a, b = await asyncio.gather(c.post("/v1/decisions", json=body), c.post("/v1/decisions", json=body))
            clash = await asyncio.gather(c.post("/v1/decisions", json=event(event_id="evt_race2")),
                                         c.post("/v1/decisions", json=event(event_id="evt_race2", amount=999)))
        await app.state.decision_log.flush()
    assert a.status_code == b.status_code == 200
    assert a.json()["decision_id"] == b.json()["decision_id"]
    assert sorted(r.status_code for r in clash) == [200, 409]
    decisions = [json.loads(x) for x in log_path.read_text().splitlines()]
    assert [d["event_id"] for d in decisions if d["type"] == "decision"].count("evt_race") == 1


@pytest.mark.anyio
async def test_log_writer_survives_a_failing_batch(tmp_path, monkeypatch):
    log = DecisionLog(tmp_path / "decisions.jsonl")
    real_append = log._append
    calls = {"n": 0}

    def flaky(batch):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TypeError("Type is not JSON serializable")
        real_append(batch)

    monkeypatch.setattr(log, "_append", flaky)
    await log.start()
    log.submit({"type": "decision", "decision_id": "d_1"})
    await asyncio.wait_for(log.flush(), 2)
    log.submit({"type": "decision", "decision_id": "d_2"})
    await asyncio.wait_for(log.stop(), 2)  # must not hang
    assert log.write_errors == 1 and "TypeError" in log.status()["last_error"]
    assert "d_1" in log.spill_path.read_text()  # the failed batch was spilled, not lost
    assert "d_2" in log.path.read_text()  # and the writer kept going


def test_numpy_values_are_logged(tmp_path):
    np = pytest.importorskip("numpy")
    log = DecisionLog(tmp_path / "decisions.jsonl")
    log._append([{"decision_id": "d_np", "features": {"card_txn_1m": np.int64(3), "amount_vs_usual": np.float32(1.5)}}])
    assert json.loads(log.path.read_text())["features"]["card_txn_1m"] == 3


@pytest.fixture
def anyio_backend():
    return "asyncio"
