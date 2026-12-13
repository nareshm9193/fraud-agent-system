from __future__ import annotations

from fraudgen.events import make_event
from fraudgen.patterns.base import FraudPattern, PatternContext, PatternOutput, register
from fraudgen.world import COUNTRIES


@register
class CardTesting(FraudPattern):
    name = "card_testing"
    description = "One attacker device probes several stolen cards with tiny charges in minutes, then cashes out with one big charge per card."
    signals = "Real-time: payments per card per minute; distinct cards per device in 1 h; failed payments in 1 h."
    defaults = {
        "campaigns": 4,
        "cards_per_campaign": [4, 8],
        "probes_per_card": [3, 8],
        "probe_amount": [0.5, 2.0],
        "decline_rate": 0.4,
        "cashout_amount": [250, 1500],
    }

    def inject(self, ctx: PatternContext) -> PatternOutput:
        p, rng, w, cfg = self.params, ctx.rng, ctx.world, ctx.cfg
        out = PatternOutput()
        online_merchants = w.merchants_with_mcc(("5999", "5732", "4814"))
        for k in range(p["campaigns"]):
            case = f"{self.name}:{k}"
            device = w.hasher("device", f"attacker:{case}")
            ip = w.hasher("ip", f"attacker:{case}")
            country = str(rng.choice(COUNTRIES))
            merchant = online_merchants[int(rng.integers(len(online_merchants)))]
            t = ctx.random_time()
            for victim in ctx.pick_customers(ctx.span(p["cards_per_campaign"])):
                card = victim.cards[0]
                common = dict(account_id=victim.account_id, account_created_at=victim.created_at,
                              channel="card_not_present", currency=cfg.currency, country=country,
                              card_id=card, device_id=device, ip_hash=ip, is_fraud=True,
                              fraud_pattern=self.name, fraud_case_id=case)
                for _ in range(ctx.span(p["probes_per_card"])):
                    t += int(rng.integers(2, 40))
                    out.events.append(make_event(
                        ts=t, amount=ctx.uniform(p["probe_amount"]), merchant_id=merchant.merchant_id, mcc=merchant.mcc,
                        auth_result="declined" if rng.random() < p["decline_rate"] else "approved", **common))
                t += int(rng.integers(30, 600))
                big = w.merchants_with_mcc(("5732", "5944"))
                m = big[int(rng.integers(len(big)))]
                out.events.append(make_event(ts=t, amount=ctx.uniform(p["cashout_amount"]),
                                             merchant_id=m.merchant_id, mcc=m.mcc, **common))
        return out
