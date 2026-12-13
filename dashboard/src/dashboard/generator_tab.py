"""Fraud Data Generator page: make pretend shoppers and payments, see how many are fraud,
spot scam accounts, and send the payments to the Decision API.

Calls the real fraudgen package in-process; the dataset is saved under var/dataset.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from decision_api.schemas import PaymentEvent
from fraudgen.config import GeneratorConfig
from fraudgen.generator import generate
from fraudgen.output import iter_requests, read_transactions, write_dataset
from fraudgen.patterns import load_plugins

from dashboard import paths
from dashboard.decision_tab import TALLY

router = APIRouter(prefix="/api/generator", tags=["generator page"])

TRICKS = {
    "card_testing": {"name": "Card testing",
                     "words": "Many small charges on a stolen card in minutes, then one large one."},
    "account_takeover": {"name": "Account takeover",
                         "words": "A real account is accessed from a new device and spends heavily."},
    "mule_ring": {"name": "Mule ring",
                  "words": "New accounts sharing one device pass money to a single beneficiary."},
    "app_scam": {"name": "Authorised push payment scam",
                 "words": "Many victims suddenly pay the same new beneficiary."},
}


class State:
    tx: pd.DataFrame | None = None
    info: dict[str, Any] | None = None
    lock = asyncio.Lock()


STATE = State()


class RunIn(BaseModel):
    shoppers: int = Field(default=2000, ge=100, le=5000)
    days: int = Field(default=60, ge=7, le=90)
    lucky_number: int = Field(default=42, ge=0, le=999_999)
    tricks: list[str] = Field(default_factory=lambda: list(TRICKS))


def _load_existing() -> None:
    """Pick up the last dataset from disk after a restart."""
    if STATE.tx is None and (paths.DATASET / "transactions.parquet").exists():
        STATE.tx = read_transactions(paths.DATASET)
        STATE.info = {"shoppers": int(STATE.tx.account_id.nunique()), "seconds": None, "lucky_number": None}


def _summary(tx: pd.DataFrame) -> dict[str, Any]:
    fraud = tx[tx.is_fraud]
    by = fraud.fraud_pattern.value_counts().to_dict()
    days = tx.event_time.dt.floor("D")
    per_day = tx.groupby(days).size()
    fraud_day = fraud.groupby(fraud.event_time.dt.floor("D")).size().reindex(per_day.index, fill_value=0)
    return {
        "payments": int(len(tx)),
        "bad": int(len(fraud)),
        "bad_per_1000": round(len(fraud) / max(len(tx), 1) * 1000, 1),
        "days": int(per_day.size),
        "first_day": f"{per_day.index.min():%b %d}" if len(per_day) else None,
        "last_day": f"{per_day.index.max():%b %d}" if len(per_day) else None,
        "tricks": [{"id": k, **TRICKS[k], "count": int(by.get(k, 0))} for k in TRICKS if k in by or k in TRICKS],
        "per_day": [{"day": f"{d:%b %d}", "all": int(n), "bad": int(fraud_day[d])} for d, n in per_day.items()],
        "how": {
            "shop": int((tx.channel == "card_present").sum()),
            "online": int((tx.channel == "card_not_present").sum()),
            "transfer": int((tx.channel == "bank_transfer").sum()),
        },
    }


@router.get("/tricks")
def tricks() -> dict:
    available = load_plugins()
    return {"tricks": [{"id": k, **v} for k, v in TRICKS.items() if k in available]}


@router.post("/run")
async def run(body: RunIn) -> dict:
    unknown = set(body.tricks) - set(TRICKS)
    if unknown:
        raise HTTPException(422, f"unknown tricks: {sorted(unknown)}")
    defaults = GeneratorConfig().patterns
    cfg = GeneratorConfig(seed=body.lucky_number, n_customers=body.shoppers, days=body.days,
                          patterns={k: defaults.get(k, {}) for k in body.tricks})
    cfg.__post_init__()
    async with STATE.lock:
        t0 = time.perf_counter()
        ds = await asyncio.to_thread(generate, cfg)
        await asyncio.to_thread(write_dataset, ds, paths.DATASET)
        STATE.tx = ds.transactions
        STATE.info = {"shoppers": body.shoppers, "seconds": round(time.perf_counter() - t0, 2),
                      "lucky_number": body.lucky_number}
    return latest()


@router.get("/latest")
def latest() -> dict:
    _load_existing()
    if STATE.tx is None:
        return {"ready": False}
    return {"ready": True, **(STATE.info or {}), **_summary(STATE.tx)}


def _transfers() -> pd.DataFrame:
    _load_existing()
    if STATE.tx is None:
        raise HTTPException(409, "make some payments first")
    return STATE.tx[STATE.tx.channel == "bank_transfer"].copy()


@router.get("/suspects")
def suspects(top: int = 6) -> dict:
    """Who got paid by the most different accounts inside any 6-hour window?"""
    t = _transfers()
    if t.empty:
        return {"suspects": []}
    t["window"] = t.event_time.dt.floor("6h")
    peak = t.groupby(["payee_id", "window"]).account_id.nunique().groupby("payee_id").max()
    total = t.groupby("payee_id").account_id.nunique()
    first = t.groupby("payee_id").event_time.min()
    rows = []
    for payee in peak.sort_values(ascending=False).head(top).index:
        quick, ever = int(peak[payee]), int(total[payee])
        sudden = ever <= quick * 1.5  # nearly all payers arrived at once
        rows.append({"payee": payee, "quick": quick, "ever": ever, "first_paid": f"{first[payee]:%b %d}",
                     "sudden": sudden,
                     "verdict": "Sudden fan-in" if sudden else "Gradual build-up"})
    return {"suspects": rows}


@router.get("/suspects/{payee}")
def suspect(payee: str) -> dict:
    t = _transfers()
    rows = t[t.payee_id == payee].sort_values("event_time")
    if rows.empty:
        raise HTTPException(404, "no transfers to that beneficiary")
    span = rows.event_time.max() - rows.event_time.min()
    minutes = int(span.total_seconds() // 60)
    return {
        "payee": payee,
        "people": int(rows.account_id.nunique()),
        "minutes": minutes,
        "span_words": f"{minutes} minutes" if minutes < 180 else f"{round(span.total_seconds() / 86400)} days",
        "each_paid_once": bool(rows.account_id.is_unique),
        "payments": [{"when": f"{r.event_time:%b %d %H:%M}", "who": r.account_id, "amount": round(float(r.amount), 2),
                      "bad": bool(r.is_fraud)} for r in rows.head(40).itertuples()],
    }


class SendIn(BaseModel):
    count: int = Field(default=1000, ge=10, le=20000)
    only_bad: bool = False


@router.post("/send")
async def send(body: SendIn, request: Request) -> dict:
    """Replay payments from the dataset through the real decision service."""
    _load_existing()
    if STATE.tx is None:
        raise HTTPException(409, "make some payments first")
    df = STATE.tx[STATE.tx.is_fraud] if body.only_bad else STATE.tx
    if len(df) > body.count:
        df = df.sample(n=body.count, random_state=np.random.RandomState(7))
    return await replay_frame(df, request)


async def replay_frame(df: pd.DataFrame, request: Request) -> dict:
    """Send these dataset rows through the real decision service, in time order."""
    service = request.app.state.decision_app.state.service
    counts = {"allow": 0, "review": 0, "block": 0}
    bad = caught = 0
    t0 = time.perf_counter()
    run = uuid.uuid4().hex[:8]  # each replay gets its own event ids, even two in the same second
    for req, labels in iter_requests(df):
        req["event_id"] = f"{req['event_id']}_{run}"
        resp = await service.decide(PaymentEvent.model_validate(req))
        counts[resp.decision] += 1
        TALLY.add(resp.decision, resp.latency_ms)
        if labels["is_fraud"]:
            bad += 1
            caught += resp.decision != "allow"
    return {"sent": int(len(df)), "answers": counts, "bad": bad, "caught": int(caught),
            "seconds": round(time.perf_counter() - t0, 2)}


def sample_for_cases(legit: int) -> pd.DataFrame:
    """Every fraudulent payment plus `legit` random legitimate ones (fixed seed, so it repeats)."""
    _load_existing()
    if STATE.tx is None:
        raise HTTPException(409, "Generate a dataset first (Fraud Data Generator page).")
    tx = STATE.tx
    ok = tx[~tx.is_fraud]
    ok = ok.sample(n=min(legit, len(ok)), random_state=np.random.RandomState(11))
    return pd.concat([tx[tx.is_fraud], ok])
