"""FastAPI app: POST /v1/decisions and supporting endpoints."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from decision_api import __version__
from decision_api.decision_log import DecisionLog
from decision_api.features import FeatureProvider, NotConfiguredFeatures
from decision_api.idempotency import IdempotencyCache, IdempotencyConflict
from decision_api.model import ModelScorer, NotConfiguredModel
from decision_api.rules_engine import RulesEngine, RulesetError
from decision_api.schemas import Accepted, DecisionResponse, FeedbackIn, OutcomeIn, PaymentEvent
from decision_api.service import DecisionService, new_decision_id
from decision_api.settings import Settings

log = logging.getLogger("decision_api")


def create_app(settings: Settings | None = None, features: FeatureProvider | None = None,
               model: ModelScorer | None = None) -> FastAPI:
    settings = settings or Settings()
    rules = RulesEngine(settings.rules_dir)
    decision_log = DecisionLog(settings.decision_log_path, settings.log_queue_size)
    idem = IdempotencyCache(settings.idempotency_cache_size)
    # event_id -> (fingerprint, future) for decisions still being made, so a retry that arrives
    # while the first call is in flight waits for that answer instead of scoring the event again.
    in_flight: dict[str, tuple[str, asyncio.Future]] = {}
    service = DecisionService(settings, rules, features or NotConfiguredFeatures(), model or NotConfiguredModel(), decision_log)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            rules.reload()
        except RulesetError:
            # Start anyway: decisions run in degraded mode and /readyz reports not ready.
            log.exception("no valid ruleset at startup")
        await decision_log.start()
        yield
        await decision_log.stop()

    app = FastAPI(title="Fraud Decision API", version=__version__, lifespan=lifespan)
    app.state.service = service
    app.state.rules = rules
    app.state.decision_log = decision_log

    @app.post("/v1/decisions", response_model=DecisionResponse)
    async def create_decision(event: PaymentEvent, request: Request) -> DecisionResponse:
        fp = IdempotencyCache.fingerprint(event.model_dump(mode="json"))
        conflict = HTTPException(409, f"event_id {event.event_id} was already used with a different payload")
        try:
            cached = idem.get(event.event_id, fp)
        except IdempotencyConflict:
            raise conflict
        if cached is not None:
            return cached
        pending = in_flight.get(event.event_id)
        if pending is not None:
            if pending[0] != fp:
                raise conflict
            return await asyncio.shield(pending[1])
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        in_flight[event.event_id] = (fp, future)
        try:
            response = await service.decide(event)
            idem.put(event.event_id, fp, response)
            future.set_result(response)
            return response
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
                future.exception()  # mark retrieved: no waiter is fine
            raise
        finally:
            in_flight.pop(event.event_id, None)

    @app.post("/v1/decisions/{decision_id}/outcome", status_code=202, response_model=Accepted)
    async def record_outcome(decision_id: str, body: OutcomeIn) -> Accepted:
        rid = new_decision_id().replace("d_", "o_")
        decision_log.submit({"type": "outcome", "record_id": rid, "decision_id": decision_id, **body.model_dump(mode="json")})
        return Accepted(record_id=rid)

    @app.post("/v1/feedback", status_code=202, response_model=Accepted)
    async def record_feedback(body: FeedbackIn) -> Accepted:
        rid = new_decision_id().replace("d_", "l_")
        decision_log.submit({"type": "label", "record_id": rid, **body.model_dump(mode="json")})
        return Accepted(record_id=rid)

    @app.get("/v1/rules")
    async def rules_status() -> dict:
        return rules.status()

    @app.post("/v1/rules/reload")
    async def rules_reload() -> dict:
        try:
            loaded = rules.reload()
        except RulesetError as exc:
            raise HTTPException(422, {"error": str(exc), "still_active_version": rules.version})
        return {"active_version": loaded.version, "loaded_at": loaded.loaded_at}

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok", "version": __version__}

    @app.get("/readyz")
    async def readyz() -> JSONResponse:
        ready = rules.active is not None
        body = {"ready": ready, "rules": {"version": rules.version, "last_error": rules.last_error},
                "features": {"configured": service.features.configured},
                "model": {"configured": service.model.configured, "version": service.model.version},
                "decision_log": decision_log.status()}
        return JSONResponse(body, status_code=200 if ready else 503)

    return app


app = create_app()
