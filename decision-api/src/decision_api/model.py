"""Model scorer interface. LightGBM + TreeSHAP + River arrive in W3; W2 ships the contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from decision_api.schemas import PaymentEvent


@dataclass
class ModelResult:
    score: float                      # calibrated probability 0-1
    version: str
    reasons: list[tuple[str, float]] = field(default_factory=list)  # (reason_code, contribution), from TreeSHAP


class ModelScorer(Protocol):
    configured: bool
    version: str | None

    async def score(self, event: PaymentEvent, features: dict[str, Any]) -> ModelResult: ...


class NotConfiguredModel:
    configured = False
    version = None

    async def score(self, event: PaymentEvent, features: dict[str, Any]) -> ModelResult:
        raise RuntimeError("no model configured")
