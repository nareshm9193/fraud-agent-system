"""Plug-in contract for fraud patterns.

A pattern receives the world and its own random generator and returns labelled events
(and optionally new accounts it created, e.g. mule accounts). Each pattern gets a seed
derived from (global seed, pattern name), so adding or removing one pattern never
changes the events of another.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import Any, ClassVar

import numpy as np

from fraudgen.config import GeneratorConfig
from fraudgen.world import Customer, World


@dataclass
class PatternContext:
    world: World
    cfg: GeneratorConfig
    rng: np.random.Generator

    def random_time(self, margin_s: int = 86400) -> int:
        """A start time that leaves `margin_s` before the end of the simulation."""
        return int(self.rng.integers(self.cfg.start_ts, self.cfg.end_ts - margin_s))

    def pick_customers(self, n: int) -> list[Customer]:
        n = min(n, len(self.world.customers))
        idx = self.rng.choice(len(self.world.customers), size=n, replace=False)
        return [self.world.customers[int(i)] for i in idx]

    def span(self, value: Any) -> int:
        """Params may be an int or a [low, high] range (inclusive)."""
        if isinstance(value, (list, tuple)):
            return int(self.rng.integers(value[0], value[1] + 1))
        return int(value)

    def uniform(self, value: Any) -> float:
        if isinstance(value, (list, tuple)):
            return float(self.rng.uniform(value[0], value[1]))
        return float(value)


@dataclass
class PatternOutput:
    events: list[dict] = field(default_factory=list)
    accounts: list[Customer] = field(default_factory=list)


class FraudPattern(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    signals: ClassVar[str]  # which clues should catch it (documentation + tests)
    defaults: ClassVar[dict[str, Any]] = {}

    def __init__(self, **params: Any) -> None:
        unknown = set(params) - set(self.defaults)
        if unknown:
            raise ValueError(f"{self.name}: unknown parameters {sorted(unknown)}")
        self.params = {**self.defaults, **params}

    @abstractmethod
    def inject(self, ctx: PatternContext) -> PatternOutput: ...


REGISTRY: dict[str, type[FraudPattern]] = {}


def register(cls: type[FraudPattern]) -> type[FraudPattern]:
    if cls.name in REGISTRY:
        raise ValueError(f"pattern {cls.name!r} already registered")
    REGISTRY[cls.name] = cls
    return cls


def load_plugins() -> dict[str, type[FraudPattern]]:
    """Built-ins plus third-party patterns exposed via the `fraudgen.patterns` entry point."""
    for ep in entry_points(group="fraudgen.patterns"):
        cls = ep.load()
        if cls.name not in REGISTRY:
            register(cls)
    return REGISTRY
