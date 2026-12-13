"""Dashboard server.

One process serves three things:
  /                 the dashboard page (static files)
  /api/...          dashboard API for the three pages (decisions, case review, generator)
  /decision-api/... the real Decision API, unchanged (same endpoints as running it alone)

    fraud-dashboard            # http://localhost:8800
"""

from __future__ import annotations

import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from decision_api.app import create_app
from decision_api.settings import Settings

from dashboard import __version__, paths, rule_editor
from dashboard.cases import router as cases_router
from dashboard.decision_tab import FEATURE_STORE
from dashboard.decision_tab import router as decision_router
from dashboard.generator_tab import router as generator_router

STATIC = Path(__file__).parent / "static"


def build() -> FastAPI:
    paths.VAR.mkdir(parents=True, exist_ok=True)
    # The engine reads a working copy of the rules, so the "broken upload" demo never touches the repo.
    # Published edits survive a restart; the repo's rules are only copied in the first time.
    if not (paths.LIVE_RULES / "manifest.json").exists():
        shutil.copytree(paths.GOOD_RULES, paths.LIVE_RULES, dirs_exist_ok=True)
    rule_editor.startup()
    decision_app = create_app(Settings(rules_dir=paths.LIVE_RULES, decision_log_path=paths.DECISION_LOG),
                              features=FEATURE_STORE)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # A mounted app's own startup doesn't run, so run it here: load rules, start the log writer.
        async with decision_app.router.lifespan_context(decision_app):
            yield

    app = FastAPI(title="Fraud dashboard", version=__version__, lifespan=lifespan)
    app.state.decision_app = decision_app
    app.include_router(decision_router)
    app.include_router(generator_router)
    app.include_router(cases_router)
    app.include_router(rule_editor.router)
    app.mount("/decision-api", decision_app)
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="page")
    return app


app = build()


def main() -> None:
    import uvicorn

    uvicorn.run("dashboard.app:app", host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8800")))
