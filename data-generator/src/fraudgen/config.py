from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import yaml

DEFAULT_PATTERNS: dict[str, dict[str, Any]] = {
    "card_testing": {"campaigns": 4},
    "account_takeover": {"victims": 12},
    "mule_ring": {"rings": 3},
    "app_scam": {"campaigns": 3},
}


@dataclass
class GeneratorConfig:
    """Everything that shapes a dataset. Same config + same seed = same dataset."""

    seed: int = 42
    n_customers: int = 2000
    n_merchants: int = 300
    n_payees: int = 1500
    n_popular_payees: int = 10
    start: date = date(2026, 1, 1)
    days: int = 60
    currency: str = "USD"
    hash_salt: str = "fraudgen-public-demo-salt"
    split: dict[str, float] = field(default_factory=lambda: {"train": 0.70, "valid": 0.15, "test": 0.15})
    patterns: dict[str, dict[str, Any]] = field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_PATTERNS.items()})

    def __post_init__(self) -> None:
        if isinstance(self.start, str):
            self.start = date.fromisoformat(self.start)
        if self.n_customers < 20:
            raise ValueError("n_customers must be at least 20")
        if self.days < 2:
            raise ValueError("days must be at least 2")
        total = sum(self.split.values())
        if abs(total - 1.0) > 1e-9 or set(self.split) != {"train", "valid", "test"}:
            raise ValueError("split must have train/valid/test fractions summing to 1")

    @property
    def start_ts(self) -> int:
        return int(datetime(self.start.year, self.start.month, self.start.day, tzinfo=timezone.utc).timestamp())

    @property
    def end_ts(self) -> int:
        return self.start_ts + self.days * 86400

    @classmethod
    def from_yaml(cls, path: str | Path) -> "GeneratorConfig":
        data = yaml.safe_load(Path(path).read_text()) or {}
        return cls(**data)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "n_customers": self.n_customers,
            "n_merchants": self.n_merchants,
            "n_payees": self.n_payees,
            "n_popular_payees": self.n_popular_payees,
            "start": self.start.isoformat(),
            "days": self.days,
            "currency": self.currency,
            "split": self.split,
            "patterns": self.patterns,
        }
