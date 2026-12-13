"""Orchestration: features -> (rules || model) -> policy -> response, then async log."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Awaitable

from decision_api import __version__
from decision_api.decision_log import DecisionLog
from decision_api.features import FeatureProvider, FeatureSet, derived_features, now_iso
from decision_api.model import ModelResult, ModelScorer
from decision_api.policy import decide
from decision_api.rules_engine import RulesEngine
from decision_api.schemas import DecisionResponse, PaymentEvent, RuleHit
from decision_api.settings import Settings

log = logging.getLogger("decision_api.service")


def new_decision_id() -> str:
    # time-ordered: sortable in logs and Postgres
    return f"d_{time.time_ns():x}{os.urandom(3).hex()}"


async def guarded(name: str, coro: Awaitable[Any], timeout_ms: float) -> tuple[str, Any]:
    """Run one step inside its time budget. Never raises: returns (status, value)."""
    try:
        return "ok", await asyncio.wait_for(coro, timeout_ms / 1000)
    except asyncio.TimeoutError:
        log.warning("%s timed out after %.1f ms", name, timeout_ms)
        return "timeout", None
    except Exception:  # noqa: BLE001 - a broken component must not fail the payment
        log.exception("%s failed", name)
        return "error", None


class DecisionService:
    def __init__(self, settings: Settings, rules: RulesEngine, features: FeatureProvider,
                 model: ModelScorer, decision_log: DecisionLog) -> None:
        self.settings = settings
        self.rules = rules
        self.features = features
        self.model = model
        self.decision_log = decision_log

    async def decide(self, event: PaymentEvent) -> DecisionResponse:
        t0 = time.perf_counter()
        s = self.settings
        components: dict[str, str] = {}

        # 1. Features (W3: Valkey). Missing -> null + listed, never stale values.
        if self.features.configured:
            status, fs = await guarded("features", self.features.get(event), s.features_timeout_ms)
            components["features"] = status
            if fs is None:
                fs = await _not_available(self.features)
        else:
            components["features"] = "not_configured"
            fs = await self.features.get(event)
        derived = derived_features(event)

        # 2. Rules and model in parallel.
        context = {"transaction": event.model_dump(mode="json"), "derived": derived, "features": fs.values}
        rules_coro = guarded("rules", self.rules.evaluate(context), s.rules_timeout_ms)
        if self.model.configured:
            model_coro = guarded("model", self.model.score(event, {**fs.values, **derived}), s.model_timeout_ms)
        else:
            model_coro = _const(("not_configured", None))
        (rules_status, hits), (model_status, model_res) = await asyncio.gather(rules_coro, model_coro)
        components["rules"] = rules_status
        components["model"] = model_status

        # 3. Policy.
        result = decide(event, hits, model_res, components, s)
        response = DecisionResponse(
            decision_id=new_decision_id(),
            event_id=event.event_id,
            decision=result.decision,  # type: ignore[arg-type]
            score=model_res.score if isinstance(model_res, ModelResult) else None,
            reasons=result.reasons,
            rule_hits=[RuleHit(**h) for h in (hits or [])],
            degraded=result.degraded,
            components=components,  # type: ignore[arg-type]
            versions={"api": __version__, "ruleset": self.rules.version, "model": self.model.version,
                      "features": fs.source_version},
            latency_ms=round((time.perf_counter() - t0) * 1000, 3),
        )

        # 4. Log asynchronously (non-blocking put).
        self.decision_log.submit({
            "type": "decision",
            "decision_id": response.decision_id,
            "event_id": event.event_id,
            "request": context["transaction"],
            "derived": derived,
            "features": fs.values,
            "features_missing": fs.missing,
            "features_computed_at": fs.computed_at,
            "rule_hits": hits or [],
            "score": response.score,
            "decision": response.decision,
            "reasons": [r.code for r in response.reasons],
            "degraded": response.degraded,
            "components": components,
            "versions": response.versions,
            "latency_ms": response.latency_ms,
        })
        return response


async def _const(value: Any) -> Any:
    return value


async def _not_available(provider: FeatureProvider) -> FeatureSet:
    from decision_api.features import REALTIME_FEATURES
    return FeatureSet(values={k: None for k in REALTIME_FEATURES}, missing=list(REALTIME_FEATURES), computed_at=now_iso())
