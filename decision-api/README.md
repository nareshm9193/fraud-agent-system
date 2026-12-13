# decision-api: real-time fraud Decision API + rules engine

**Week 2 deliverable, Person 2 (components 2 and 5 in the architecture).**

One entry point: send a payment and get back `allow` / `review` / `block`, the top 3 reasons and a decision id, well inside 50 ms. Rules are JSON decision tables (GoRules ZEN) that analysts can change without a deploy. The Decision API exposes the hooks that real-time features and the ML model plug into in Week 3, and it already handles any of those parts being down.

```
POST /v1/decisions
  -> validate (PaymentEvent v1)  -> idempotency check (event_id)
  -> features (W3: Valkey)       [time budget 10 ms]
  -> rules (ZEN)  ||  model (W3) [10 ms / 15 ms, in parallel]
  -> policy -> response
  -> decision log (async, append-only; never slows the response)
```

## Quickstart

```bash
uv venv -p 3.12 && uv pip install -e ".[dev]"
uvicorn decision_api.app:app --reload          # http://localhost:8000/docs
pytest -q

curl -s localhost:8000/v1/decisions -H 'content-type: application/json' -d '{
  "event_id": "evt_1", "event_time": "2026-01-10T12:00:00Z",
  "account_id": "acc_000100", "account_created_at": "2024-01-01T00:00:00Z",
  "channel": "card_not_present", "amount": 15000, "currency": "USD", "country": "US",
  "card_id": "card_aaaaaaaaaaaaaaaa", "device_id": "device_bbbbbbbbbbbbbbbb"}'
```

```json
{
  "decision_id": "d_187c9…", "event_id": "evt_1", "decision": "review", "score": null,
  "reasons": [{"code": "LARGE_AMOUNT", "text": "Unusually large amount", "source": "rule"}],
  "rule_hits": [{"rule_id": "R003", "action": "review", "reason_code": "LARGE_AMOUNT", "mode": "active", "owner": "fraud-ops"}],
  "degraded": false,
  "components": {"features": "not_configured", "rules": "ok", "model": "not_configured"},
  "versions": {"api": "0.2.0", "ruleset": "v1", "model": null, "features": null},
  "latency_ms": 0.21
}
```

Drive it with synthetic traffic from Person 1's generator:

```bash
fraudgen generate --config configs/tiny.yaml --out data/tiny
fraudgen replay data/tiny --post http://localhost:8000/v1/decisions
```

## Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/decisions` | Score one payment. Idempotent on `event_id`: a retry returns the original decision; the same id with a different payload returns 409 |
| POST | `/v1/decisions/{id}/outcome` | Record what happened next: `succeeded` / `failed` / `refunded` / `charged_back` |
| POST | `/v1/feedback` | Label a decision `fraud` / `legit` (source: analyst, customer, chargeback, random_sample) for retraining |
| GET | `/v1/rules` | Active ruleset version, last load error, hit rate per rule (active and shadow) |
| POST | `/v1/rules/reload` | Load rules from disk. If validation fails, the previous version stays live (422) |
| GET | `/healthz` | Liveness |
| GET | `/readyz` | Readiness: ruleset loaded, which components are configured, decision-log queue / spill counters |

## Rules

- `rules/fraud_rules.jdm.json` is a GoRules JDM decision table (hit policy `collect`). It opens in the GoRules JDM React editor, which the W4 dashboard embeds.
- `rules/manifest.json` holds the ruleset version, author and notes.
- Each rule outputs `rule_id`, `action` (allow / review / block), `reason_code` (must exist in `reasons.py`), `mode` (`active` or `shadow`) and `owner`.
- **Shadow mode:** the rule is evaluated and its hits are counted and logged, but it never changes a decision. Measure a rule first, then switch it to `active`.
- **Safe reload:** before going live, a new ruleset must parse, compile in ZEN, and evaluate a set of smoke events with valid outputs. Otherwise the last-known-good ruleset keeps serving and the error shows on `GET /v1/rules`.

Starter ruleset v1:

| Rule | Condition | Action | Mode |
|---|---|---|---|
| R001 | Country in sanctioned list | block | active |
| R002 | Account on allow-list | allow | active |
| R003 | Amount ≥ 10,000 | review | active |
| R004 | Bank transfer ≥ 1,000 from an account < 7 days old | review | active |
| R005 | ≥ 5 payments on the card in 1 min *(needs W3 features)* | block | active |
| R006 | ≥ 4 cards on the device in 1 h *(needs W3 features)* | block | active |
| R007 | ≥ 5 new senders to this payee in 1 h *(needs W3 features)* | review | **shadow** |

R007 is the starting point for the client's question about suddenly seeing many accounts send to the same beneficiary.

## When parts are down

See [docs/DEGRADED_MODE.md](docs/DEGRADED_MODE.md). In short:

- Every step has a time budget and can never fail the request.
- Missing features are sent as `null`, never filled with stale values.
- Hard rules still apply.
- Large payments go to review.
- If no check could run at all, `BLIND_ACTION` applies (`review` by default).
- Every response says `degraded: true/false` and the status of each component, and the log records it.

## Configuration (env vars)

| Variable | Default | Meaning |
|---|---|---|
| `RULES_DIR` | `rules` | Ruleset directory |
| `DECISION_LOG_PATH` | `logs/decisions.jsonl` | Append-only log (W3: PostgreSQL + Parquet) |
| `FEATURES_TIMEOUT_MS` / `RULES_TIMEOUT_MS` / `MODEL_TIMEOUT_MS` | 10 / 10 / 15 | Per-step budgets |
| `DEGRADED_REVIEW_AMOUNT` | 500 | In degraded mode, payments at or above this go to review |
| `BLIND_ACTION` | `review` | When neither rules nor model ran: `review` (fail closed) or `allow` (fail open) |
| `REVIEW_THRESHOLD` / `BLOCK_THRESHOLD` | 0.6 / 0.9 | Model score cut-offs (W3) |

## Week 2 status

See [docs/WEEK2.md](docs/WEEK2.md).

## Licence

Apache-2.0 for now. The project licence is still an open decision. Dependencies are MIT/BSD/Apache only (FastAPI, Pydantic, uvicorn, orjson, zen-engine).
