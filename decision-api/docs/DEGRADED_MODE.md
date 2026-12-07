# Degraded mode: what happens when parts are missing, slow or down

Principle: **a payment always gets a decision inside the latency budget, and that decision is never made on silently wrong data.** When a check can't run, the decision says so (`degraded: true` plus per-component status), the log records it, and the policy gets more cautious for payments where being wrong is expensive.

## Per component

| What fails | How we notice | What the API does | Where it shows |
|---|---|---|---|
| **Real-time features** (Valkey down or slow) | Exception, or more than `FEATURES_TIMEOUT_MS` (10 ms) | Features sent to rules and model as `null` (never cached or stale values). Rules on the payment itself still run. Payments ≥ `DEGRADED_REVIEW_AMOUNT` go to **review**; smaller ones follow the rules | `components.features = error/timeout`, `degraded: true`, log `features_missing` |
| **Some features missing** (new card, cold key, late event) | Provider returns `null` + `missing` list | `null` never matches a rule condition. From W3 the model handles `null` natively (LightGBM learns a direction for missing values, and we train with missing values injected) | Log `features_missing` |
| **Rules engine**: bad edit | Reload validation fails (JSON, ZEN compile, smoke events, unknown action / reason) | New version rejected; **last-known-good keeps serving** | `GET /v1/rules → last_error`, 422 on reload |
| **Rules engine**: runtime error or timeout | Exception / more than `RULES_TIMEOUT_MS` | Model decides alone (W3); degraded rule applies to large amounts | `components.rules`, `degraded: true` |
| **Rules engine**: no ruleset at startup | Load fails at boot | API starts but `/readyz` returns 503 so the load balancer keeps traffic on healthy replicas | `/readyz` |
| **ML model** (W3): load failure | Model file fails to load or validate | Previous model version stays active | `versions.model` |
| **ML model**: runtime error or timeout | Exception / more than `MODEL_TIMEOUT_MS` | `score: null`; rules decide; degraded rule applies to large amounts | `components.model`, `degraded: true` |
| **Rules and model both unavailable** | Both not `ok` | `BLIND_ACTION`: `review` (fail closed, default) or `allow` (fail open) | Reason `NO_CHECKS_AVAILABLE` |
| **Decision log** sink slow or full | Bounded queue full / write error | Response is never delayed; records go to a spill file instead of being dropped | `/readyz → decision_log.spilled / write_errors` |

## Why rules on `null` don't fire, and why that matters

ZEN evaluates `null >= 5` as false. That's safe (no false blocks when Valkey is down), but it means a velocity rule silently stops protecting. So the API never relies on rules alone to notice missing data: it tracks component status itself and applies the degraded-amount rule. Tests: `tests/test_degraded_mode.py`.

## Decisions for the client

1. **`BLIND_ACTION`:** when nothing can run, should payments be held for review (fail closed, safer, more friction) or allowed and reviewed later (fail open, no customer impact)? Default: `review`. It can be set per business line once the W3 policy tables land.
2. **`DEGRADED_REVIEW_AMOUNT`:** the amount above which a payment with partial checks goes to review. Default 500.

## Production hardening (beyond the laptop quickstart)

- Valkey with a replica and Sentinel (or a managed Valkey) so the feature store survives a node loss.
- Circuit breaker around Valkey: after N consecutive failures, skip the call for a few seconds instead of paying the timeout every time.
- Alerting: a degraded-decision rate above 1% for 5 minutes pages on-call (OpenTelemetry metrics, W4).
