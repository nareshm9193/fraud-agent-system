"""Normal (legitimate) behaviour over time."""

from __future__ import annotations

import numpy as np

from fraudgen.config import GeneratorConfig
from fraudgen.events import make_event
from fraudgen.world import COUNTRIES, Customer, World

# People pay in the day and evening, rarely at 3 a.m.
HOUR_W = np.array([0.4, 0.2, 0.1, 0.1, 0.1, 0.3, 1.0, 2.0, 3.0, 3.5, 4.0, 4.5,
                   5.5, 5.0, 4.5, 4.5, 5.0, 5.5, 6.0, 5.5, 4.5, 3.0, 2.0, 1.0])
HOUR_P = HOUR_W / HOUR_W.sum()


def _times(rng: np.random.Generator, counts: np.ndarray, start_ts: int) -> np.ndarray:
    n = int(counts.sum())
    day_idx = np.repeat(np.arange(len(counts)), counts)
    secs = rng.choice(24, size=n, p=HOUR_P) * 3600 + rng.integers(0, 3600, size=n)
    return start_ts + day_idx * 86400 + secs


def simulate_customer(c: Customer, world: World, cfg: GeneratorConfig, rng: np.random.Generator) -> list[dict]:
    rows: list[dict] = []
    n_merchants = len(world.merchants)

    counts = rng.poisson(c.tx_per_day, size=cfg.days)
    n = int(counts.sum())
    if n:
        ts = _times(rng, counts, cfg.start_ts)
        amounts = np.exp(rng.normal(c.spend_mu, c.spend_sigma, n)).clip(0.5, None)
        online = rng.random(n) < c.online_share
        fav = rng.random(n) < 0.8
        merchant_idx = np.where(fav, rng.choice(c.favourite_merchants, n), rng.integers(0, n_merchants, n))
        travelling = rng.random(n) < 0.02
        travel_country = rng.choice(COUNTRIES, n)
        declined = rng.random(n) < 0.01
        card_pick = rng.integers(0, len(c.cards), n)
        dev_pick = rng.choice(len(c.devices), n, p=_primary_weights(len(c.devices)))
        ip_pick = rng.choice(len(c.ips), n, p=_primary_weights(len(c.ips)))
        for k in range(n):
            m = world.merchants[int(merchant_idx[k])]
            is_online = bool(online[k])
            rows.append(make_event(
                ts=int(ts[k]),
                account_id=c.account_id,
                account_created_at=c.created_at,
                channel="card_not_present" if is_online else "card_present",
                amount=float(amounts[k]),
                currency=cfg.currency,
                country=str(travel_country[k]) if (travelling[k] and not is_online) else c.home_country,
                card_id=c.cards[int(card_pick[k])],
                device_id=c.devices[int(dev_pick[k])] if is_online else None,
                ip_hash=c.ips[int(ip_pick[k])] if is_online else None,
                merchant_id=m.merchant_id,
                mcc=m.mcc,
                auth_result="declined" if declined[k] else "approved",
            ))

    t_counts = rng.poisson(c.transfers_per_day, size=cfg.days)
    t_n = int(t_counts.sum())
    if t_n and c.payees:
        ts = _times(rng, t_counts, cfg.start_ts)
        amounts = np.exp(rng.normal(c.spend_mu + 1.5, c.spend_sigma, t_n)).clip(1.0, None)
        payee_pick = rng.integers(0, len(c.payees), t_n)
        for k in range(t_n):
            rows.append(make_event(
                ts=int(ts[k]),
                account_id=c.account_id,
                account_created_at=c.created_at,
                channel="bank_transfer",
                amount=float(amounts[k]),
                currency=cfg.currency,
                country=c.home_country,
                device_id=c.devices[0],
                ip_hash=c.ips[0],
                payee_id=c.payees[int(payee_pick[k])],
            ))
    return rows


def _primary_weights(n: int) -> np.ndarray:
    """Most activity comes from the first (primary) device / IP."""
    w = np.array([0.85] + [0.15 / (n - 1)] * (n - 1)) if n > 1 else np.array([1.0])
    return w / w.sum()


def simulate_normal(world: World, cfg: GeneratorConfig, rng: np.random.Generator) -> list[dict]:
    rows: list[dict] = []
    for c in world.customers:
        rows.extend(simulate_customer(c, world, cfg, rng))
    return rows
