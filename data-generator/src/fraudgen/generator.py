"""Orchestrates world -> normal behaviour -> injected fraud -> one sorted, labelled table."""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from faker import Faker

from fraudgen.config import GeneratorConfig
from fraudgen.events import LABEL_FIELDS, REQUEST_FIELDS
from fraudgen.normal import simulate_normal
from fraudgen.patterns import PatternContext, load_plugins
from fraudgen.world import Customer, build_world


@dataclass
class Dataset:
    transactions: pd.DataFrame
    accounts: pd.DataFrame
    config: GeneratorConfig
    summary: dict[str, Any] = field(default_factory=dict)


def _rng(seed: int, stream: str) -> np.random.Generator:
    """Independent, stable random stream per component."""
    return np.random.default_rng(np.random.SeedSequence([seed, zlib.crc32(stream.encode())]))


def generate(cfg: GeneratorConfig) -> Dataset:
    registry = load_plugins()
    unknown = set(cfg.patterns) - set(registry)
    if unknown:
        raise ValueError(f"unknown fraud patterns {sorted(unknown)}; available: {sorted(registry)}")

    faker = Faker()
    faker.seed_instance(cfg.seed)
    world = build_world(cfg, _rng(cfg.seed, "world"), faker)
    rows = simulate_normal(world, cfg, _rng(cfg.seed, "normal"))

    extra_accounts: list[Customer] = []
    for name in sorted(cfg.patterns):
        pattern = registry[name](**(cfg.patterns[name] or {}))
        result = pattern.inject(PatternContext(world=world, cfg=cfg, rng=_rng(cfg.seed, f"pattern:{name}")))
        rows.extend(result.events)
        extra_accounts.extend(result.accounts)

    tx = _to_frame(rows, cfg)
    accounts = _accounts_frame(world.customers + extra_accounts)
    return Dataset(transactions=tx, accounts=accounts, config=cfg, summary=summarise(tx, accounts))


def _to_frame(rows: list[dict], cfg: GeneratorConfig) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df = df[(df["ts"] >= cfg.start_ts) & (df["ts"] < cfg.end_ts)]
    # Deterministic order: time, then a stable tiebreak on content.
    df = df.sort_values(["ts", "account_id", "channel", "amount"], kind="mergesort").reset_index(drop=True)
    df.insert(0, "event_id", [f"evt_{i:09d}" for i in range(len(df))])
    df["event_time"] = pd.to_datetime(df["ts"], unit="s", utc=True)
    df["account_created_at"] = pd.to_datetime(df["account_created_at"], unit="s", utc=True)

    train_end = cfg.start_ts + int(cfg.days * cfg.split["train"]) * 86400
    valid_end = train_end + int(cfg.days * cfg.split["valid"]) * 86400
    df["split"] = np.select([df["ts"] < train_end, df["ts"] < valid_end], ["train", "valid"], "test")
    return df[list(REQUEST_FIELDS) + list(LABEL_FIELDS)]


def _accounts_frame(customers: list[Customer]) -> pd.DataFrame:
    return pd.DataFrame({
        "account_id": [c.account_id for c in customers],
        "created_at": pd.to_datetime([c.created_at for c in customers], unit="s", utc=True),
        "home_country": [c.home_country for c in customers],
        "n_cards": [len(c.cards) for c in customers],
        "n_devices": [len(c.devices) for c in customers],
        "is_mule": [c.is_mule for c in customers],
        "fraud_case_id": [c.fraud_case_id for c in customers],
    })


def summarise(tx: pd.DataFrame, accounts: pd.DataFrame) -> dict[str, Any]:
    by_pattern = tx[tx["is_fraud"]].groupby("fraud_pattern").agg(events=("event_id", "size"), cases=("fraud_case_id", "nunique"))
    return {
        "transactions": int(len(tx)),
        "accounts": int(len(accounts)),
        "fraud_events": int(tx["is_fraud"].sum()),
        "fraud_rate": round(float(tx["is_fraud"].mean()), 5),
        "by_pattern": {k: {"events": int(v.events), "cases": int(v.cases)} for k, v in by_pattern.iterrows()},
        "by_split": {k: int(v) for k, v in tx["split"].value_counts().sort_index().items()},
        "by_channel": {k: int(v) for k, v in tx["channel"].value_counts().sort_index().items()},
        "time_range": [tx["event_time"].min().isoformat(), tx["event_time"].max().isoformat()],
    }
