"""Decision policy (component 8, W2 version): rule actions + model score + degraded-mode fallback.

Order of precedence:
  1. Any active BLOCK rule                -> block
  2. Allow-list rule                      -> allow
  3. Any active REVIEW rule               -> review
  4. Model score >= block / review        -> block / review
  5. Neither rules nor model ran          -> BLIND_ACTION (fail closed = review, or fail open = allow)
  6. A configured check failed and amount >= DEGRADED_REVIEW_AMOUNT -> review
  7. Otherwise                            -> allow
Shadow-mode rule hits are logged but never change the decision.
"""

from __future__ import annotations

from dataclasses import dataclass

from decision_api.model import ModelResult
from decision_api.reasons import text
from decision_api.schemas import PaymentEvent, Reason
from decision_api.settings import Settings

SEVERITY = {"block": 0, "review": 1, "allow": 2}


@dataclass
class PolicyResult:
    decision: str
    reasons: list[Reason]
    degraded: bool


def decide(
    event: PaymentEvent,
    rule_hits: list[dict] | None,
    model: ModelResult | None,
    components: dict[str, str],
    settings: Settings,
) -> PolicyResult:
    active = sorted((h for h in (rule_hits or []) if h["mode"] == "active"), key=lambda h: SEVERITY[h["action"]])
    failed = [name for name, status in components.items() if status in ("timeout", "error")]
    degraded = bool(failed)
    rule_reasons = [Reason(code=h["reason_code"], text=text(h["reason_code"]), source="rule")
                    for h in active if h["action"] != "allow"]
    model_reasons = [Reason(code=c, text=text(c), source="model") for c, _ in (model.reasons if model else [])]

    def result(decision: str, extra: list[Reason] | None = None) -> PolicyResult:
        reasons = _dedupe(rule_reasons + model_reasons + (extra or []))[:3]
        return PolicyResult(decision=decision, reasons=reasons, degraded=degraded)

    actions = {h["action"] for h in active}
    if "block" in actions:
        return result("block")
    if "allow" in actions:
        return PolicyResult("allow", [Reason(code="ALLOW_LIST", text=text("ALLOW_LIST"), source="rule")], degraded)
    if "review" in actions:
        return result("review")

    if model is not None:
        if model.score >= settings.block_threshold:
            return result("block", [Reason(code="MODEL_HIGH_RISK", text=text("MODEL_HIGH_RISK"), source="model")])
        if model.score >= settings.review_threshold:
            return result("review", [Reason(code="MODEL_HIGH_RISK", text=text("MODEL_HIGH_RISK"), source="model")])

    rules_ran = components.get("rules") == "ok"
    model_ran = components.get("model") == "ok"
    if not rules_ran and not model_ran:
        return result(settings.blind_action,
                      [Reason(code="NO_CHECKS_AVAILABLE", text=text("NO_CHECKS_AVAILABLE"), source="system")])
    if degraded and event.amount >= settings.degraded_review_amount:
        return result("review", [Reason(code="DEGRADED_CHECKS", text=text("DEGRADED_CHECKS"), source="system")])
    return result("allow")


def _dedupe(reasons: list[Reason]) -> list[Reason]:
    seen: set[str] = set()
    out = []
    for r in reasons:
        if r.code not in seen:
            seen.add(r.code)
            out.append(r)
    return out
