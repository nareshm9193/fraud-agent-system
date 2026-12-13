# Fraud detection: W4 update

Everything in one place: the synthetic data generator, the Decision API and a dashboard on top of both.

**New in W4: case review.** Every payment the Decision API declines or sends to review becomes a case. An analyst sees why it was flagged, decides (fraud, legitimate or escalate), and the label goes back into the decision log for training. A rule editor shows how each rule performs in review, tests a threshold change against every generated payment, and publishes it as a new rule-set version.

**Demo video (4 min, with narration):** [dashboard/demo/case-review-demo.mp4](dashboard/demo/case-review-demo.mp4). It shows the queue, one case, an analyst decision, and a rule change that is tested, published and rolled back.

```
fraud-agent-system/
  data-generator/   fraudgen package + CLI: labelled synthetic payments with injected fraud
  decision-api/     Decision API (FastAPI) + rules engine (GoRules ZEN)
  dashboard/        dashboard server (API + page) that drives both of the above; demo/ has the video
  docs/screenshots/ what the dashboard looks like, from the browser test
  var/              created at run time: datasets, decision log, live rules, rule versions and their history
  .github/          workflow that publishes the static preview
  site/             created by `make pages`: the static preview published to GitHub Pages
```

## Quickstart

```bash
make setup        # one .venv with all three packages
make dashboard    # open http://localhost:8800
make test         # 77 tests: generator 22, Decision API 35, dashboard 20
```

## The dashboard

**Live preview (static, no server):** https://nareshm9193.github.io/fraud-agent-system/

Four pages in a sidebar. Every decision is shown as a pipeline: the transaction, every rule with the value it checked, and the outcome with the policy line that produced it.

![Decision API page](docs/screenshots/02-car-rules-and-checks.png)

**Decision API: rules and decisions**
1. **Incoming transactions:** five sample payments (coffee, an order from a sanctioned country, a transfer from a 3-day-old account, a laptop, a car), or build a custom one (amount, country, channel, account age).
2. **Rules & Checks:** all 7 rules, each condition with the value it saw (`Amount >= 10000 · saw 15,000`). Matched rules are highlighted by action; rules that need the feature store show "no data" when it is offline.
3. **Decision:** Approved / Review / Decline, the policy line that decided it, the reasons, latency and rule set version. The model score slot is shown but not live until the model ships.
4. **Case timeline:** record a settlement, chargeback or analyst label. Entries are appended to the decision log, never edited.
5. **Resilience:** switch the real-time feature store off to see the fallback policy (under $500 approved, $500+ to review, decision flagged as degraded).
6. **Rule set:** the live decision table with action, mode (live or shadow), owner and hit counts. "Upload a rule set with a typo" shows a bad upload being refused while v1 stays live.

**Case review: the analyst queue (W4)**

![Case review](docs/screenshots/18-case-detail.png)

1. **Queue:** declined and review decisions from the decision log, with open / escalated / closed / all tabs, a rule filter, and sorting by priority (declines first, then amount), age or amount. The sidebar shows how many cases are open. "Replay payments into the queue" sends every fraudulent payment in the dataset plus 3,000 legitimate ones through the real decision service (it generates the default dataset first if there is none).
2. **Case:** the payment, every rule with the value it saw (using the rule-set version the payment was decided with, so old cases still make sense after a rule change), the reasons, and the account's recent decisions.
3. **Decide:** Confirm fraud, Legitimate, Escalate (needs a note) or Add note. Keyboard: `F`, `L`, `E`, and `J`/`K` for next/previous. Each action is a new line in the decision log (`label` or `case` records); nothing is edited. After a decision the next case opens.
4. **Generator's answer:** because the data is synthetic, a button shows whether the generator injected this payment as fraud, and which pattern. A real analyst never has this, so it stays hidden until clicked.

**Rule editor: test before you publish (W4)**

![Rule editor](docs/screenshots/19-rule-editor-test.png)

1. **Rule quality:** per rule, its cases, how many are still open, confirmed fraud, false alarms and precision (confirmed fraud ÷ closed cases).
2. **Edit:** change a condition (a comparison such as `>= 1000`, or a quoted list such as `'KP', 'IR'`), the action, or live/shadow mode. Anything else is refused with a plain message.
3. **Test change:** runs the live rules and the edited rules over every payment in the generated dataset and shows the difference: flagged, fraud caught, false alarms, hits per rule, and examples of payments whose decision changes. On the default dataset (150,820 payments, 364 fraud), lowering R003 from $10,000 to $1,000 flags 174 more payments, 46 of them fraud and 128 legitimate. R003 never fires at $10,000 because the largest generated payment is $3,895.
4. **Publish:** only after a test of exactly these edits. The new version goes through the rules engine (compiled and smoke-tested; a bad rule set is refused and the running one stays live), is archived under `var/rule-versions/`, and is logged in `var/rule-history.jsonl` with the note and the changes. "Restore original rules" publishes the repo's rules again as a new version; history is never rewritten. Published versions survive a restart.

The test evaluates the decision table over the whole dataset at once with pandas (about 40 ms for 150,820 payments; the engine itself would take about 40 s). `dashboard/tests/test_cases.py` checks it against the GoRules engine payment by payment, for the original rules and for an edited set.

**Fraud Data Generator: synthetic payments**
1. **Scenario:** customers, days, seed and which fraud patterns to inject (card testing, account takeover, mule ring, authorised push payment scam).
2. **Results:** payments, customers, fraud count, fraud prevalence (1,000-payment grid), fraud by pattern, channels, daily volume.
3. **Fan-in detection:** beneficiaries ranked by distinct payers in any 6-hour window against all time. Scam accounts fill up at once; landlords build up over months. Click one for its payments.
4. **Replay:** send generated payments through the real decision service and see how much fraud was caught. Today that is 37 of 364 (10%), because most patterns need the real-time feature store, which is not built yet.

![Generator page](docs/screenshots/15-generator-full.png)

### How it works

`fraud-dashboard` is one process:

| Path | What |
|---|---|
| `/` | the dashboard page (plain HTML/CSS/JS, no build step) |
| `/api/decision/...` | dashboard API for the Decision API page |
| `/api/cases/...` | case queue, case detail, analyst actions, rule quality, replay into the queue |
| `/api/rules/...` | rule editor: current rules, test a change, publish, restore |
| `/api/generator/...` | dashboard API for the generator page |
| `/decision-api/...` | the real Decision API, unchanged (`/v1/decisions`, `/v1/rules`, `/readyz`, ...) |

Dashboard endpoints call the real objects in-process (decision service, rules engine, decision log, `fraudgen.generate`). The only stand-in is the feature-store switch, because the Valkey feature provider is not built yet.

### Static preview (GitHub Pages)

`make pages` writes a server-free copy to `site/`. The Decision API page runs the same rule table in the browser (`static/rules.js`); `dashboard/tests/test_static_parity.py` checks it against the Python service on ~2,000 payments, with the feature store on and off. The generator page shows a recorded run (2,000 customers, 60 days, seed 42) and recorded replays. The case review page shows a recorded queue (the dataset replayed with the original rules, then again with R003 lowered to $1,000); analyst actions work but are kept in the browser tab only, and testing or publishing rule changes needs the server. `.github/workflows/pages.yml` rebuilds and publishes it on every push to `main`.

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
- `make e2e`: with the dashboard running, clicks through all four pages in Chrome (Playwright, `channel="chrome"`), checks what's on screen at each step and saves screenshots to `docs/screenshots/`. Add `--url http://127.0.0.1:8801 --static` to run it against the static preview.

## Known gaps

- **Real-time features are still a stand-in** that reports 0 for every feature, so R005 to R007 can't fire on generated data. With the original rules the queue is mostly R004 (new account, large transfer), and every one of those 37 cases is a mule-ring payment, so precision looks perfect until a rule is loosened. The rule editor's test uses the same stand-in.
- **No model score yet**, so queue priority is "declines first, then amount".
- **No accounts or roles.** The analyst name is a plain field (default `analyst`) saved with each action; cases aren't assigned to anyone.
- **The rule editor changes existing conditions, actions and modes.** It doesn't add or delete rules or conditions. The plan mentioned embedding the GoRules visual editor (a React component); that needs a build step, so this week has a threshold table instead.
- **The case index lives in memory.** It reads the decision log once at start-up and then only new lines; a very large log means a slower first request.
