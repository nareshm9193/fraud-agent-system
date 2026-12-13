# fraudgen: synthetic payment-fraud data generator

**Week 2 deliverable, Person 1 (component 12 in the architecture).**

Banks don't share real fraud data, so this repo builds a pretend world instead: thousands of customers with cards, phones and IPs, shopping and sending money normally for weeks, with known fraud injected on top. Because we put the fraud there, every payment comes out labelled.

- **Seeded and reproducible.** The same config and seed produce byte-identical files. CI checks this on every push.
- **Fraud patterns are plug-ins.** Each pattern is one small class. They make good first issues for contributors.
- **Standalone package.** It has no dependency on the rest of the platform.
- **Same schema as the Decision API.** `fraudgen replay --post` streams the data straight into `/v1/decisions`.

## Quickstart

```bash
uv venv -p 3.12 && uv pip install -e ".[dev]"

fraudgen generate --out data/default                      # ~150k payments, 60 days, ~0.24% fraud, ~1 s
fraudgen generate --config configs/tiny.yaml --out data/tiny
fraudgen patterns                                         # list fraud patterns, their params and clues
fraudgen replay data/tiny --limit 5                       # JSONL Decision API requests (labels stripped)
fraudgen replay data/tiny --post http://localhost:8000/v1/decisions --speed 3600   # 1 h of traffic per second
pytest -q
```

## Output

`data/<name>/` contains:

| File | Contents |
|---|---|
| `transactions.parquet` (or `.csv`) | One row per payment: request fields + labels |
| `accounts.parquet` | Every account: created_at, home country, mule flag, fraud case |
| `manifest.json` | Config, seed, summary counts and a sha256 hash of each file |

### transactions columns

| Column | Notes |
|---|---|
| `event_id` … `payee_id` | Exactly the canonical **PaymentEvent v1** ([schema/payment_event.v1.json](schema/payment_event.v1.json)), which is what the Decision API receives |
| `auth_result` | `approved` / `declined` (processor outcome; feeds the "failed payments" feature) |
| `is_fraud`, `fraud_pattern`, `fraud_case_id` | Ground truth. A case groups the events of one attack (one ring, one campaign) |
| `split` | Chronological `train` / `valid` / `test` (70 / 15 / 15 % of days). `valid` is the calibration "practice month" |

Cards, devices and IPs are **hashed** (salted sha256): links survive and raw values never appear. Change `hash_salt` for private datasets.

## Fraud patterns (built in)

| Pattern | What is injected | Clues that should catch it (W3/W4) |
|---|---|---|
| `card_testing` | One attacker device probes 4–8 stolen cards with $0.50–2 charges seconds apart (~40% declined), then one big charge per card | Payments per card per minute; cards per device per hour; failures per hour |
| `account_takeover` | New device and country on a real account, then 2–5 spends/transfers at 5–15× the usual amount | New device; amount vs usual; new country; new payee |
| `mule_ring` | 4–8 new accounts on one phone and IP warm up with small purchases, then all transfer to one cash-out payee | Graph: shared device/IP, young accounts, many senders to one payee |
| `app_scam` | 8–20 **unrelated, genuine** customers pay the same **brand-new** beneficiary within 1–6 h, from their own usual phones | **Relationship change:** new senders to a payee vs its baseline; first-time payer→payee pair; payee age |

`app_scam` answers the client's follow-up question about detecting several accounts suddenly sending to the same beneficiary. It is the hard case: each account looks normal on its own and they share no device, so a mule-ring check won't catch it. To keep it from being trivial, the world also has **popular legitimate payees** (landlords, utilities) that 60+ customers pay normally. With the default config, popular payees reach 4–7 distinct senders per 6 h and scam payees 10–18. A fixed count threshold would struggle; comparing new senders against the payee's own history and age catches it. The W4 graph features are designed around that.

## Configuration

See [configs/default.yaml](configs/default.yaml). Pattern params accept a number or a `[low, high]` range:

```yaml
seed: 42
n_customers: 2000
days: 60
patterns:
  card_testing: {campaigns: 4, cards_per_campaign: [4, 8]}
  app_scam:     {campaigns: 3, victims: [8, 20], burst_hours: [1, 6]}
```

CLI flags override the file: `--seed`, `--customers`, `--days`, `--patterns card_testing,app_scam`, `--format csv`.

## How reproducibility works

Each component draws from its own random stream, derived from `(seed, component name)`. Adding, removing or retuning one fraud pattern never changes normal traffic or any other pattern; `tests/test_reproducibility.py` checks this. Rows are sorted with a stable tie-break before `event_id`s are assigned.

## Adding a fraud pattern

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: subclass `FraudPattern`, decorate it with `@register`, return labelled events, and add a test proving the pattern leaves the clues you claim. Third-party packages can ship patterns through the `fraudgen.patterns` entry point.

## Week 2 status

See [docs/WEEK2.md](docs/WEEK2.md) for the deliverable checklist, acceptance criteria and the hand-off to Week 3 (real-time features).

## Licence

Apache-2.0 for now. The project licence (Apache-2.0 vs GPL-3.0) is still an open decision. Every dependency is MIT/BSD/Apache, so either choice works. Per the architecture's licence guardrails, no PaySim (GPL) or SDV (BSL) code is used.
