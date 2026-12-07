from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    rules_dir: Path = field(default_factory=lambda: Path(_env("RULES_DIR", "rules")))
    decision_log_path: Path = field(default_factory=lambda: Path(_env("DECISION_LOG_PATH", "logs/decisions.jsonl")))

    # Per-step time budgets inside the 50 ms target. A step that overruns is treated as unavailable.
    features_timeout_ms: float = field(default_factory=lambda: float(_env("FEATURES_TIMEOUT_MS", "10")))
    rules_timeout_ms: float = field(default_factory=lambda: float(_env("RULES_TIMEOUT_MS", "10")))
    model_timeout_ms: float = field(default_factory=lambda: float(_env("MODEL_TIMEOUT_MS", "15")))

    # Degraded mode (see docs/DEGRADED_MODE.md).
    # When any configured check could not run, payments at or above this amount go to review.
    degraded_review_amount: float = field(default_factory=lambda: float(_env("DEGRADED_REVIEW_AMOUNT", "500")))
    # When neither rules nor model could run: "review" (fail closed) or "allow" (fail open). Client decision.
    blind_action: str = field(default_factory=lambda: _env("BLIND_ACTION", "review"))

    # Model thresholds (used from W3 when a model is configured).
    review_threshold: float = field(default_factory=lambda: float(_env("REVIEW_THRESHOLD", "0.6")))
    block_threshold: float = field(default_factory=lambda: float(_env("BLOCK_THRESHOLD", "0.9")))

    idempotency_cache_size: int = field(default_factory=lambda: int(_env("IDEMPOTENCY_CACHE_SIZE", "100000")))
    log_queue_size: int = field(default_factory=lambda: int(_env("LOG_QUEUE_SIZE", "10000")))

    def __post_init__(self) -> None:
        if self.blind_action not in ("review", "allow"):
            raise ValueError("BLIND_ACTION must be 'review' or 'allow'")
