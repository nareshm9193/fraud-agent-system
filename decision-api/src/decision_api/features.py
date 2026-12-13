"""Feature providers.

W2 ships derived (payload-only) features computed in-process, plus the provider interface.
W3 adds the Valkey velocity/graph provider. Every feature set says whether it is complete,
so the policy can tell a real 0 from a missing value. Missing features are sent as null,
never as stale cached values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

from decision_api.schemas import PaymentEvent

# Names the W3 real-time provider will fill. Kept here so rules and logs see a stable shape.
REALTIME_FEATURES = (
    "card_txn_1m", "card_txn_1h", "card_txn_24h",
    "amount_vs_usual",
    "device_distinct_cards_1h",
    "card_countries_24h",
    "card_failed_1h",
    "seconds_since_last_card_txn",
    "payee_new_senders_1h", "payee_distinct_senders_24h", "payee_age_days", "first_time_payer_payee",
)


@dataclass
class FeatureSet:
    values: dict[str, Any]
    missing: list[str] = field(default_factory=list)
    computed_at: str | None = None
    source_version: str | None = None


class FeatureProvider(Protocol):
    name: str
    configured: bool

    async def get(self, event: PaymentEvent) -> FeatureSet: ...


class NotConfiguredFeatures:
    """W2 default: real-time features don't exist yet. Not a failure, so not 'degraded'."""

    name = "none"
    configured = False

    async def get(self, event: PaymentEvent) -> FeatureSet:
        return FeatureSet(values={k: None for k in REALTIME_FEATURES}, missing=list(REALTIME_FEATURES))


def derived_features(event: PaymentEvent) -> dict[str, Any]:
    """Cheap, always-available facts computed from the request itself."""
    age = None
    if event.account_created_at is not None:
        age = (event.event_time - event.account_created_at).total_seconds() / 86400
    t = event.event_time.astimezone(timezone.utc) if event.event_time.tzinfo else event.event_time
    return {
        "account_age_days": round(age, 3) if age is not None else None,
        "hour_utc": t.hour,
        "is_card_not_present": event.channel == "card_not_present",
    }


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
