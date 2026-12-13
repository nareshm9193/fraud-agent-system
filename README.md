# Fraud detection: W3 update

Everything in one place: the synthetic data generator, the Decision API and a dashboard on top of both.

```
fraud-agent-system/
  data-generator/   fraudgen package + CLI: labelled synthetic payments with injected fraud
  decision-api/     Decision API (FastAPI) + rules engine (GoRules ZEN)
  dashboard/        dashboard server (API + page) that drives both of the above
  docs/screenshots/ what the dashboard looks like, from the browser test
  var/              created at run time: datasets, decision log, working copy of the rules
  .github/          workflow that publishes the static preview
  site/             created by `make pages`: the static preview published to GitHub Pages
```

## Quickstart

```bash
make setup        # one .venv with all three packages
make dashboard    # open http://localhost:8800
make test         # 57 tests: generator 20, Decision API 29, dashboard 8
```

## The dashboard

**Live preview (static, no server):** https://nareshm9193.github.io/fraud-agent-system/

Two pages in a sidebar. Every decision is shown as a pipeline: the transaction, every rule with the value it checked, and the outcome with the policy line that produced it.

![Decision API page](docs/screenshots/02-car-rules-and-checks.png)

**Decision API: rules and decisions**
1. **Incoming transactions:** five sample payments (coffee, an order from a sanctioned country, a transfer from a 3-day-old account, a laptop, a car), or build a custom one (amount, country, channel, account age).
2. **Rules & Checks:** all 7 rules, each condition with the value it saw (`Amount >= 10000 · saw 15,000`). Matched rules are highlighted by action; rules that need the feature store show "no data" when it is offline.
3. **Decision:** Approved / Review / Decline, the policy line that decided it, the reasons, latency and rule set version. The model score slot is shown but not live until the model ships.
4. **Case timeline:** record a settlement, chargeback or analyst label. Entries are appended to the decision log, never edited.
5. **Resilience:** switch the real-time feature store off to see the fallback policy (under $500 approved, $500+ to review, decision flagged as degraded).
6. **Rule set:** the live decision table with action, mode (live or shadow), owner and hit counts. "Upload a rule set with a typo" shows a bad upload being refused while v1 stays live.

**Fraud Data Generator: synthetic payments**
1. **Scenario:** customers, days, seed and which fraud patterns to inject (card testing, account takeover, mule ring, authorised push payment scam).
2. **Results:** payments, customers, fraud count, fraud prevalence (1,000-payment grid), fraud by pattern, channels, daily volume.
3. **Fan-in detection:** beneficiaries ranked by distinct payers in any 6-hour window against all time. Scam accounts fill up at once; landlords build up over months. Click one for its payments.
4. **Replay:** send generated payments through the real decision service and see how much fraud was caught. Today that is 37 of 364 (10%), because most patterns need the feature store, which is the next piece of W3 work.

![Generator page](docs/screenshots/15-generator-full.png)

### How it works

`fraud-dashboard` is one process:

| Path | What |
|---|---|
| `/` | the dashboard page (plain HTML/CSS/JS, no build step) |
| `/api/decision/...` | dashboard API for the Decision API page |
| `/api/generator/...` | dashboard API for the generator page |
| `/decision-api/...` | the real Decision API, unchanged (`/v1/decisions`, `/v1/rules`, `/readyz`, ...) |

Dashboard endpoints call the real objects in-process (decision service, rules engine, decision log, `fraudgen.generate`). The only stand-in is the feature-store switch, because the Valkey feature provider is the next piece of W3 work.

### Static preview (GitHub Pages)

`make pages` writes a server-free copy to `site/`. The Decision API page runs the same rule table in the browser (`static/rules.js`); `dashboard/tests/test_static_parity.py` checks it against the Python service on ~2,000 payments, with the feature store on and off. The generator page shows a recorded run (2,000 customers, 60 days, seed 42) and recorded replays. `.github/workflows/pages.yml` rebuilds and publishes it on every push to `main`.

## Command line

Both CLIs work as before, from the shared venv:

```bash
.venv/bin/fraudgen generate --out var/demo          # readable summary; --json for scripts
.venv/bin/fraudgen replay var/demo --post http://localhost:8800/decision-api/v1/decisions --limit 500
make api                                            # Decision API alone on :8000
```

See each folder's README for details: [data-generator](data-generator/README.md), [decision-api](decision-api/README.md), [degraded mode](decision-api/docs/DEGRADED_MODE.md).

## Testing

- `make test`: unit and API tests for all three packages.
- `make e2e`: with the dashboard running, clicks through both pages in Chrome (Playwright, `channel="chrome"`), checks what's on screen at each step and saves screenshots to `docs/screenshots/`. Add `--url http://127.0.0.1:8801 --static` to run it against the static preview.
