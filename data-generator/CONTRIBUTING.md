# Contributing a fraud pattern

New fraud patterns are the easiest way to contribute. One pattern is one file.

1. Create `src/fraudgen/patterns/<your_pattern>.py`:

```python
from fraudgen.events import make_event
from fraudgen.patterns.base import FraudPattern, PatternContext, PatternOutput, register


@register
class RefundAbuse(FraudPattern):
    name = "refund_abuse"
    description = "One line: what the fraudster does."
    signals = "One line: which clues should catch it."
    defaults = {"cases": 5, "refunds": [3, 6]}    # every param needs a default

    def inject(self, ctx: PatternContext) -> PatternOutput:
        out = PatternOutput()
        for k, victim in enumerate(ctx.pick_customers(self.params["cases"])):
            t = ctx.random_time()
            ...
            out.events.append(make_event(ts=t, ..., is_fraud=True,
                                         fraud_pattern=self.name, fraud_case_id=f"{self.name}:{k}"))
        return out
```

2. Import it in `src/fraudgen/patterns/__init__.py`.
3. Add it to `configs/default.yaml`.
4. Add a test in `tests/test_patterns.py` showing the events carry the clues named in `signals`.

## Rules

- Use only `ctx.rng` for randomness (never `random` or `np.random` globals), or reproducibility breaks.
- Use `ctx.world.hasher(...)` for any new card, device or IP identifier.
- Keep the fraud rate realistic (roughly 0.05–2% of payments overall).
- Don't copy code from GPL or BSL projects (PaySim, SDV). Ideas are fine.

## External plug-ins

A separate package can register patterns without forking:

```toml
[project.entry-points."fraudgen.patterns"]
refund_abuse = "my_pkg.patterns:RefundAbuse"
```
