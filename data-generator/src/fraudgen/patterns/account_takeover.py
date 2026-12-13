from __future__ import annotations

import math

from fraudgen.events import make_event
from fraudgen.patterns.base import FraudPattern, PatternContext, PatternOutput, register
from fraudgen.world import COUNTRIES, HIGH_RISK_MCCS


@register
class AccountTakeover(FraudPattern):
    name = "account_takeover"
    description = "A fraudster logs into a real account from a new device and country, then spends or transfers far above the customer's usual."
    signals = "Real-time: new device; amount vs customer's usual; new country; new payee."
    defaults = {
        "victims": 12,
        "spends": [2, 5],
        "multiplier": [5, 15],
        "transfer_share": 0.5,
    }

    def inject(self, ctx: PatternContext) -> PatternOutput:
        p, rng, w, cfg = self.params, ctx.rng, ctx.world, ctx.cfg
        out = PatternOutput()
        merchants = w.merchants_with_mcc(HIGH_RISK_MCCS)
        for k, victim in enumerate(ctx.pick_customers(p["victims"])):
            case = f"{self.name}:{k}"
            device = w.hasher("device", f"ato:{case}")
            ip = w.hasher("ip", f"ato:{case}")
            country = str(rng.choice([c for c in COUNTRIES if c != victim.home_country]))
            payee = f"payee_ato{k:03d}"
            usual = math.exp(victim.spend_mu)
            t = ctx.random_time()
            for _ in range(ctx.span(p["spends"])):
                t += int(rng.integers(60, 3 * 3600))
                amount = usual * ctx.uniform(p["multiplier"])
                common = dict(ts=t, account_id=victim.account_id, account_created_at=victim.created_at,
                              currency=cfg.currency, country=country, device_id=device, ip_hash=ip,
                              is_fraud=True, fraud_pattern=self.name, fraud_case_id=case)
                if rng.random() < p["transfer_share"]:
                    out.events.append(make_event(channel="bank_transfer", amount=amount * 3, payee_id=payee, **common))
                else:
                    m = merchants[int(rng.integers(len(merchants)))]
                    out.events.append(make_event(channel="card_not_present", amount=amount, card_id=victim.cards[0],
                                                 merchant_id=m.merchant_id, mcc=m.mcc, **common))
        return out
