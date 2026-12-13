from __future__ import annotations

import math

from fraudgen.events import make_event
from fraudgen.patterns.base import FraudPattern, PatternContext, PatternOutput, register


@register
class AppScam(FraudPattern):
    """Authorised push payment (APP) scam: sudden fan-in to one new beneficiary.

    Unlike a mule ring, the victims are unrelated, genuine customers paying from their own
    usual phone and country: nothing looks wrong per account. The only clue is the
    relationship change: many accounts that never paid this beneficiary before start
    paying it within hours, and the beneficiary itself is brand new.
    """

    name = "app_scam"
    description = "Unrelated genuine customers are tricked into paying the same brand-new beneficiary within a few hours (sudden fan-in)."
    signals = "Graph/relationship: distinct new senders to a payee in 1 h / 24 h vs its baseline; first-time payer-payee pair; payee age."
    defaults = {
        "campaigns": 3,
        "victims": [8, 20],
        "burst_hours": [1, 6],
        "multiplier": [2, 8],
    }

    def inject(self, ctx: PatternContext) -> PatternOutput:
        p, rng, cfg = self.params, ctx.rng, ctx.cfg
        out = PatternOutput()
        for k in range(p["campaigns"]):
            case = f"{self.name}:{k}"
            payee = f"payee_scam{k:03d}"
            t0 = ctx.random_time()
            burst = ctx.span(p["burst_hours"]) * 3600
            for victim in ctx.pick_customers(ctx.span(p["victims"])):
                t = t0 + int(rng.integers(0, burst))
                amount = math.exp(victim.spend_mu + 1.5) * ctx.uniform(p["multiplier"])
                out.events.append(make_event(
                    ts=t, account_id=victim.account_id, account_created_at=victim.created_at,
                    channel="bank_transfer", amount=amount, currency=cfg.currency, country=victim.home_country,
                    device_id=victim.devices[0], ip_hash=victim.ips[0], payee_id=payee,
                    is_fraud=True, fraud_pattern=self.name, fraud_case_id=case))
        return out
