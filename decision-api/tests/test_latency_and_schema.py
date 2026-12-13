import json
import statistics
import time

import jsonschema
from decision_api.schemas import PaymentEvent

from conftest import ROOT, event


def test_p99_latency_under_50ms_in_process(client):
    times = []
    for i in range(500):
        t = time.perf_counter()
        r = client.post("/v1/decisions", json=event(event_id=f"lat_{i}", amount=10 + i))
        times.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200
    p99 = statistics.quantiles(times, n=100)[98]
    assert p99 < 50, f"p99 {p99:.1f} ms"


def test_pydantic_model_matches_shared_json_schema():
    schema = json.loads((ROOT / "schema" / "payment_event.v1.json").read_text())
    assert set(schema["properties"]) == set(PaymentEvent.model_fields)
    assert set(schema["required"]) == {k for k, f in PaymentEvent.model_fields.items() if f.is_required()}
    jsonschema.validate(event(), schema)
