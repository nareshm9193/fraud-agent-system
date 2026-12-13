"""Internal event rows. Times are integer epoch seconds until the final DataFrame."""

from __future__ import annotations

from typing import Any

REQUEST_FIELDS = (
    "event_id", "event_time", "account_id", "account_created_at", "channel", "amount", "currency",
    "country", "card_id", "device_id", "ip_hash", "merchant_id", "mcc", "payee_id",
)
LABEL_FIELDS = ("auth_result", "is_fraud", "fraud_pattern", "fraud_case_id", "split")


def make_event(
    *,
    ts: int,
    account_id: str,
    account_created_at: int,
    channel: str,
    amount: float,
    currency: str,
    country: str,
    card_id: str | None = None,
    device_id: str | None = None,
    ip_hash: str | None = None,
    merchant_id: str | None = None,
    mcc: str | None = None,
    payee_id: str | None = None,
    auth_result: str = "approved",
    is_fraud: bool = False,
    fraud_pattern: str | None = None,
    fraud_case_id: str | None = None,
) -> dict[str, Any]:
    if channel == "bank_transfer" and not payee_id:
        raise ValueError("bank_transfer needs payee_id")
    if channel != "bank_transfer" and not card_id:
        raise ValueError(f"{channel} needs card_id")
    return {
        "ts": int(ts),
        "account_id": account_id,
        "account_created_at": int(account_created_at),
        "channel": channel,
        "amount": round(max(float(amount), 0.01), 2),
        "currency": currency,
        "country": country,
        "card_id": card_id,
        "device_id": device_id,
        "ip_hash": ip_hash,
        "merchant_id": merchant_id,
        "mcc": mcc,
        "payee_id": payee_id,
        "auth_result": auth_result,
        "is_fraud": bool(is_fraud),
        "fraud_pattern": fraud_pattern,
        "fraud_case_id": fraud_case_id,
    }
