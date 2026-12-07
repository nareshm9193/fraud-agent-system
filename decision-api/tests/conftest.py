import asyncio
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from decision_api.app import create_app
from decision_api.features import REALTIME_FEATURES, FeatureSet
from decision_api.model import ModelResult
from decision_api.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


def event(**overrides):
    base = {
        "event_id": "evt_1",
        "event_time": "2026-01-10T12:00:00Z",
        "account_id": "acc_000100",
        "account_created_at": "2024-01-01T00:00:00Z",
        "channel": "card_not_present",
        "amount": 42.5,
        "currency": "USD",
        "country": "US",
        "card_id": "card_aaaaaaaaaaaaaaaa",
        "device_id": "device_bbbbbbbbbbbbbbbb",
        "ip_hash": "ip_cccccccccccccccc",
        "merchant_id": "mer_00001",
        "mcc": "5411",
        "payee_id": None,
    }
    base.update(overrides)
    return base


class FakeFeatures:
    name = "fake"
    configured = True

    def __init__(self, values=None, delay=0.0, fail=False):
        self.values, self.delay, self.fail = values or {}, delay, fail

    async def get(self, event):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise ConnectionError("valkey down")
        vals = {k: self.values.get(k) for k in REALTIME_FEATURES}
        return FeatureSet(values=vals, missing=[k for k, v in vals.items() if v is None], computed_at="now", source_version="fake-1")


class FakeModel:
    configured = True
    version = "lgbm-test"

    def __init__(self, score=0.1, delay=0.0, fail=False):
        self._score, self.delay, self.fail = score, delay, fail

    async def score(self, event, features):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("model file corrupt")
        return ModelResult(score=self._score, version=self.version, reasons=[("MODEL_HIGH_RISK", 1.0)] if self._score > 0.6 else [])


@pytest.fixture
def rules_dir(tmp_path):
    d = tmp_path / "rules"
    shutil.copytree(ROOT / "rules", d)
    return d


@pytest.fixture
def make_client(tmp_path, rules_dir):
    clients = []

    def _make(features=None, model=None, **settings_kw):
        s = Settings(rules_dir=rules_dir, decision_log_path=tmp_path / "log" / "decisions.jsonl", **settings_kw)
        c = TestClient(create_app(s, features=features, model=model))
        c.__enter__()
        clients.append(c)
        return c

    yield _make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()
