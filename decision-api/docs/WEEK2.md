# Week 2: Person 2, Decision API (component 2) + rules engine (component 5)

## Deliverables

| # | Deliverable | Status | Where |
|---|---|---|---|
| 1 | `POST /v1/decisions`: validate → features → rules ∥ model → policy → respond | Done | `app.py`, `service.py` |
| 2 | PaymentEvent v1 Pydantic model, checked against the shared JSON schema | Done | `schemas.py`, `schema/` |
| 3 | Idempotency on `event_id` (retry = same decision; changed payload = 409) | Done (in-process; Valkey in W3) | `idempotency.py` |
| 4 | ZEN rules engine: JDM decision tables, owner / version / mode per rule, hit rates | Done | `rules_engine.py`, `rules/` |
| 5 | Shadow mode for rules | Done | `mode: shadow` |
| 6 | Safe reload with validation + last-known-good | Done | `POST /v1/rules/reload` |
| 7 | Stable reason-code catalogue, top 3 reasons | Done | `reasons.py` |
| 8 | Degraded mode: per-step time budgets, null-not-stale features, fallback policy | Done | `service.py`, `policy.py`, `docs/DEGRADED_MODE.md` |
| 9 | Async append-only decision log + outcome and feedback endpoints | Done (JSONL sink; PostgreSQL in W3) | `decision_log.py` |
| 10 | Feature-provider and model-scorer interfaces for W3 | Done | `features.py`, `model.py` |
| 11 | Health / readiness, Dockerfile, CI | Done | `/healthz`, `/readyz` |
| 12 | Tests: 29, including latency p99 < 50 ms | Done | `tests/` |

## Acceptance criteria

- [x] Valid payment → decision with reasons, versions and decision id.
- [x] Invalid payment → 422 with field errors (schema identical to the generator's).
- [x] Rules run in parallel with the model; one failing never fails the request.
- [x] A broken ruleset edit can't take rules offline.
- [x] Every decision, outcome and label is logged, keyed by `decision_id`, append-only.
- [x] In-process p99 < 50 ms (measured ~0.3 ms server-side over 3,000 replayed generator events).

End-to-end check: 3,000 events from `fraudgen` (tiny config) replayed into a live server gave 0 errors. Payload-only rules flagged 15 of 69 fraud events as review. That's expected for Week 2: the velocity and fan-in rules (R005–R007) only fire once the W3 features exist.

## Hand-off to Week 3 (Person 2)

- **ML scoring:** implement `ModelScorer` with LightGBM (`pred_contrib` → reason codes) and River HalfSpaceTrees; train with features randomly set to missing so degraded decisions stay sensible.
- **Decision policy:** move thresholds and `BLIND_ACTION` into ZEN decision tables per business line.
- **Decision log:** swap the JSONL sink for PostgreSQL behind the same `submit()` interface. Use a Valkey Stream as the durable buffer (consumer group, at-least-once, idempotent insert on `record_id`), then a nightly roll to Parquet after 30 days.
- **Idempotency:** Valkey `SET NX EX` so it holds across replicas.

Person 1 will deliver the `FeatureProvider` (Valkey) that plugs into `create_app(features=...)`.
