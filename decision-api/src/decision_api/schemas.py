"""Request/response models. PaymentEvent mirrors schema/payment_event.v1.json exactly."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Channel = Literal["card_present", "card_not_present", "bank_transfer"]
Action = Literal["allow", "review", "block"]
ComponentStatus = Literal["ok", "timeout", "error", "not_configured"]


class PaymentEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=128)
    event_time: datetime
    account_id: str = Field(min_length=1, max_length=128)
    account_created_at: datetime | None = None
    channel: Channel
    amount: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    country: str = Field(pattern=r"^[A-Z]{2}$")
    card_id: str | None = None
    device_id: str | None = None
    ip_hash: str | None = None
    merchant_id: str | None = None
    mcc: str | None = Field(default=None, pattern=r"^[0-9]{4}$")
    payee_id: str | None = None

    @field_validator("event_time", "account_created_at")
    @classmethod
    def _naive_means_utc(cls, v: datetime | None) -> datetime | None:
        # Timestamps without an offset are read as UTC, so naive and aware values can be compared.
        if v is not None and v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v

    @model_validator(mode="after")
    def _channel_fields(self) -> "PaymentEvent":
        if self.channel == "bank_transfer" and not self.payee_id:
            raise ValueError("bank_transfer requires payee_id")
        if self.channel != "bank_transfer" and not self.card_id:
            raise ValueError(f"{self.channel} requires card_id")
        return self


class Reason(BaseModel):
    code: str
    text: str
    source: Literal["rule", "model", "system"]


class RuleHit(BaseModel):
    rule_id: str
    action: Action
    reason_code: str
    mode: Literal["active", "shadow"]
    owner: str | None = None


class DecisionResponse(BaseModel):
    decision_id: str
    event_id: str
    decision: Action
    score: float | None = Field(description="Calibrated fraud probability 0-1; null until a model is configured (W3).")
    reasons: list[Reason] = Field(description="Top 3 reasons, most important first.")
    rule_hits: list[RuleHit]
    degraded: bool = Field(description="True if a configured check could not run for this payment.")
    components: dict[str, ComponentStatus]
    versions: dict[str, str | None]
    latency_ms: float


class OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["succeeded", "failed", "refunded", "charged_back"]
    occurred_at: datetime | None = None
    detail: str | None = Field(default=None, max_length=500)


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision_id: str
    label: Literal["fraud", "legit"]
    source: Literal["analyst", "customer", "chargeback", "random_sample"]
    note: str | None = Field(default=None, max_length=1000)


class Accepted(BaseModel):
    accepted: bool = True
    record_id: str
    extra: dict[str, Any] | None = None
