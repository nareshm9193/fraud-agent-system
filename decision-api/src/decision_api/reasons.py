"""Stable reason-code catalogue: analysts, customers and auditors always see the same wording."""

REASONS: dict[str, str] = {
    "SANCTIONED_COUNTRY": "Payment from a country we cannot accept payments from",
    "ALLOW_LIST": "Account is on the allow-list",
    "LARGE_AMOUNT": "Unusually large amount",
    "NEW_ACCOUNT_LARGE_TRANSFER": "Large transfer from an account opened in the last 7 days",
    "CARD_VELOCITY": "Many payments on this card in the last minute",
    "DEVICE_MANY_CARDS": "Several different cards used on this device in the last hour",
    "PAYEE_FAN_IN": "Many new senders paying this beneficiary in the last hour",
    "MODEL_HIGH_RISK": "Fraud model score is high",
    "DEGRADED_CHECKS": "Some fraud checks were unavailable, so this payment is held for review",
    "NO_CHECKS_AVAILABLE": "Fraud checks were unavailable; fallback policy applied",
}


def text(code: str) -> str:
    return REASONS.get(code, code.replace("_", " ").capitalize())
