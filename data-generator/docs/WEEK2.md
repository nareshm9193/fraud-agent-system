# Week 2: Person 1, synthetic data generator (component 12)

## Deliverables

| # | Deliverable | Status | Where |
|---|---|---|---|
| 1 | Canonical PaymentEvent v1 schema (W1 agreement, shared with Decision API) | Done | `schema/payment_event.v1.json` |
| 2 | World simulation: customers, cards, devices, IPs, merchants, payees | Done | `src/fraudgen/world.py` |
| 3 | Normal behaviour over time (time-of-day, amounts, online share, travel, transfers) | Done | `src/fraudgen/normal.py` |
| 4 | Plug-in fraud pattern API + entry-point discovery | Done | `src/fraudgen/patterns/base.py` |
| 5 | Patterns: card testing, account takeover, mule ring, APP-scam fan-in | Done | `src/fraudgen/patterns/` |
| 6 | Labelled Parquet / CSV output + manifest with hashes | Done | `src/fraudgen/output.py` |
| 7 | Chronological train / valid / test split | Done | `split` column |
| 8 | Replay stream for demos (JSONL or POST to Decision API) | Done | `fraudgen replay` |
| 9 | Tests + CI with byte-level reproducibility check | Done | `tests/`, `.github/workflows/ci.yml` |
| 10 | Medium post #1 draft: "No public fraud data, so we built a generator" | **To do (Person 1)** | Uses `fraudgen patterns` output + summary numbers |

## Acceptance criteria

- [x] `fraudgen generate` on defaults finishes in seconds on a laptop (~150k rows in ~1 s).
- [x] Same seed: byte-identical Parquet. Different seed: different data.
- [x] Removing one pattern leaves every other pattern's events unchanged.
- [x] Every request row validates against `payment_event.v1.json`.
- [x] No raw card, device or IP values in output.
- [x] Each pattern has a test proving it leaves the clues the architecture relies on.
- [x] Overall fraud rate stays in a realistic band (0.05–2%).

## Hand-off to Week 3 (real-time features, Person 1)

- Build the 1 min / 1 h / 24 h velocity features in one Python module that runs on **Valkey** (live) and **DuckDB over `transactions.parquet`** (offline). Use `auth_result` for the "failed payments" feature.
- Check the features separate the patterns: card testing → cards per device per hour; ATO → amount vs usual and new device.
- Add **payee fan-in features** for the client's relationship-change question: distinct senders to a payee in 1 h / 24 h, the share of them that are first-time payers, and payee age. `app_scam` and the popular legitimate payees are the positive and negative test cases.
- Store each feature with an `available` flag and a computed-at timestamp, so the Decision API can tell a real 0 from a missing value (see the Decision API repo, `docs/DEGRADED_MODE.md`).

## Open points

- Single currency (USD) in v1. Multi-currency needs FX handling in the "amount vs usual" feature.
- Late chargeback labels aren't simulated yet (every fraud label is known immediately). Add a `label_available_at` column before the W3 training work so the "late labels" trap can be tested.
- IBM AMLSim (Apache-2.0) laundering topologies could be added as patterns later, with attribution.
