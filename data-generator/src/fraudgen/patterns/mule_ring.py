from __future__ import annotations

import numpy as np

from fraudgen.events import make_event
from fraudgen.patterns.base import FraudPattern, PatternContext, PatternOutput, register
from fraudgen.world import Customer


@register
class MuleRing(FraudPattern):
    name = "mule_ring"
    description = "Several freshly opened accounts, run from one phone and IP, look normal briefly, then all send money to one cash-out payee."
    signals = "Graph: accounts sharing a device / IP; many senders to one payee; young accounts; hops to confirmed fraud."
    defaults = {
        "rings": 3,
        "size": [4, 8],
        "transfers_per_mule": [2, 5],
        "transfer_amount": [400, 3000],
        "warmup_purchases": [1, 3],
    }

    def inject(self, ctx: PatternContext) -> PatternOutput:
        p, rng, w, cfg = self.params, ctx.rng, ctx.world, ctx.cfg
        out = PatternOutput()
        for k in range(p["rings"]):
            case = f"{self.name}:{k}"
            device = w.hasher("device", f"mule:{case}")
            ip = w.hasher("ip", f"mule:{case}")
            payee = f"payee_mule{k:03d}"
            country = str(rng.choice(["GB", "US", "NL"]))
            t0 = ctx.random_time(margin_s=3 * 86400)
            for j in range(ctx.span(p["size"])):
                acc = f"acc_mule{k:02d}{j:02d}"
                created = t0 - int(rng.integers(1, 10) * 86400)
                mule = Customer(
                    account_id=acc, home_country=country, created_at=created,
                    cards=[w.hasher("card", f"{acc}:0")], devices=[device], ips=[ip],
                    spend_mu=3.0, spend_sigma=0.5, tx_per_day=0.0, online_share=1.0,
                    favourite_merchants=np.array([], dtype=int), payees=[payee], transfers_per_day=0.0,
                    is_mule=True, fraud_case_id=case,
                )
                out.accounts.append(mule)
                common = dict(account_id=acc, account_created_at=created, currency=cfg.currency, country=country,
                              device_id=device, ip_hash=ip, is_fraud=True, fraud_pattern=self.name, fraud_case_id=case)
                t = t0 - int(rng.integers(3600, 86400))
                for _ in range(ctx.span(p["warmup_purchases"])):
                    m = w.merchants[int(rng.integers(len(w.merchants)))]
                    t += int(rng.integers(600, 6 * 3600))
                    out.events.append(make_event(ts=t, channel="card_not_present", amount=float(np.exp(rng.normal(3.0, 0.5))),
                                                 card_id=mule.cards[0], merchant_id=m.merchant_id, mcc=m.mcc, **common))
                t = t0 + int(rng.integers(0, 12 * 3600))
                for _ in range(ctx.span(p["transfers_per_mule"])):
                    t += int(rng.integers(300, 8 * 3600))
                    out.events.append(make_event(ts=t, channel="bank_transfer", amount=ctx.uniform(p["transfer_amount"]),
                                                 payee_id=payee, **common))
        return out
