"""Demo server with a switchable stand-in for the real-time feature store.

    POST /demo/valkey/down   simulate the feature store being unreachable
    POST /demo/valkey/up     bring it back
"""

from fastapi import FastAPI

from decision_api.app import create_app
from decision_api.features import REALTIME_FEATURES, FeatureSet, now_iso


class SwitchableFeatureStore:
    name = "valkey"
    configured = True
    up = True

    async def get(self, event) -> FeatureSet:
        if not self.up:
            raise ConnectionError("valkey: connection refused")
        values = {k: 0 for k in REALTIME_FEATURES}
        return FeatureSet(values=values, missing=[], computed_at=now_iso(), source_version="demo")


store = SwitchableFeatureStore()
app: FastAPI = create_app(features=store)


@app.post("/demo/valkey/{state}")
async def set_valkey(state: str) -> dict:
    store.up = state == "up"
    return {"valkey": "up" if store.up else "down"}
