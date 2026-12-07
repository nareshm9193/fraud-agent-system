"""The pretend world: customers, their cards/devices/IPs, merchants and payees."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import numpy as np
from faker import Faker

from fraudgen.config import GeneratorConfig

COUNTRIES = np.array(["US", "GB", "DE", "FR", "ES", "IN", "BR", "CA", "NL", "AU"])
COUNTRY_W = np.array([0.34, 0.14, 0.10, 0.08, 0.06, 0.08, 0.06, 0.06, 0.04, 0.04])

# MCC -> (label, weight, typical online?)
MCCS = {
    "5411": ("Grocery", 0.22),
    "5812": ("Restaurants", 0.18),
    "5999": ("Misc retail", 0.12),
    "4111": ("Transport", 0.10),
    "5311": ("Department store", 0.08),
    "4814": ("Telecom", 0.06),
    "5912": ("Pharmacy", 0.06),
    "5732": ("Electronics", 0.08),
    "5944": ("Jewellery", 0.04),
    "7995": ("Gambling", 0.06),
}
HIGH_RISK_MCCS = ("5732", "5944", "7995")


class Hasher:
    """Hashes raw identifiers (privacy by design): links survive, raw values do not."""

    def __init__(self, salt: str) -> None:
        self.salt = salt

    def __call__(self, kind: str, raw: str) -> str:
        digest = hashlib.sha256(f"{self.salt}:{kind}:{raw}".encode()).hexdigest()[:16]
        return f"{kind}_{digest}"


@dataclass
class Merchant:
    merchant_id: str
    name: str
    mcc: str
    country: str


@dataclass
class Customer:
    account_id: str
    home_country: str
    created_at: int
    cards: list[str]
    devices: list[str]
    ips: list[str]
    spend_mu: float
    spend_sigma: float
    tx_per_day: float
    online_share: float
    favourite_merchants: np.ndarray
    payees: list[str]
    transfers_per_day: float
    is_mule: bool = False
    fraud_case_id: str | None = None


@dataclass
class World:
    customers: list[Customer]
    merchants: list[Merchant]
    popular_payees: list[str]
    hasher: Hasher
    extra_accounts: list[Customer] = field(default_factory=list)

    def merchants_with_mcc(self, mccs: tuple[str, ...]) -> list[Merchant]:
        found = [m for m in self.merchants if m.mcc in mccs]
        return found or self.merchants


def build_world(cfg: GeneratorConfig, rng: np.random.Generator, faker: Faker) -> World:
    hasher = Hasher(cfg.hash_salt)
    mcc_codes = list(MCCS)
    mcc_w = np.array([w for _, w in MCCS.values()])
    mcc_w = mcc_w / mcc_w.sum()

    merchants = [
        Merchant(
            merchant_id=f"mer_{i:05d}",
            name=faker.company(),
            mcc=str(rng.choice(mcc_codes, p=mcc_w)),
            country=str(rng.choice(COUNTRIES, p=COUNTRY_W)),
        )
        for i in range(cfg.n_merchants)
    ]
    popular = [f"payee_pop{i:03d}" for i in range(cfg.n_popular_payees)]

    customers: list[Customer] = []
    for i in range(cfg.n_customers):
        acc = f"acc_{i:06d}"
        n_cards = 1 + int(rng.binomial(2, 0.25))
        n_dev = 1 + int(rng.binomial(2, 0.3))
        n_ip = 1 + int(rng.binomial(2, 0.4))
        payees = [f"payee_{int(p):06d}" for p in rng.choice(cfg.n_payees, size=1 + int(rng.integers(0, 3)), replace=False)]
        if popular and rng.random() < 0.5:
            payees.append(str(rng.choice(popular)))  # landlord / utility shared by many: legit fan-in
        customers.append(
            Customer(
                account_id=acc,
                home_country=str(rng.choice(COUNTRIES, p=COUNTRY_W)),
                created_at=cfg.start_ts - int(rng.uniform(30, 365 * 6) * 86400),
                cards=[hasher("card", f"{acc}:{k}") for k in range(n_cards)],
                devices=[hasher("device", f"{acc}:{k}") for k in range(n_dev)],
                ips=[hasher("ip", f"{acc}:{k}") for k in range(n_ip)],
                spend_mu=float(rng.normal(3.3, 0.6)),
                spend_sigma=float(rng.uniform(0.5, 0.9)),
                tx_per_day=float(rng.gamma(2.0, 0.6)),
                online_share=float(rng.beta(2, 3)),
                favourite_merchants=rng.choice(cfg.n_merchants, size=min(8, cfg.n_merchants), replace=False),
                payees=payees,
                transfers_per_day=float(rng.gamma(1.0, 0.08)),
            )
        )
    return World(customers=customers, merchants=merchants, popular_payees=popular, hasher=hasher)
