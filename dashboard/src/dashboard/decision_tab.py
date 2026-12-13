"""Decision API page: try a payment, see the answer and why, follow what happened next,
see the rules in plain words, and watch what happens when a helper system breaks.

Everything here calls the real Decision API objects (the same service, rules engine and
decision log the HTTP API uses); nothing is simulated except the feature-store switch.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

import orjson
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from decision_api.features import REALTIME_FEATURES, FeatureSet, derived_features, now_iso
from decision_api.rules_engine import RulesetError
from decision_api.schemas import PaymentEvent

from dashboard import paths

router = APIRouter(prefix="/api/decision", tags=["decision page"])


class SwitchableFeatureStore:
    """Stand-in for the real-time feature store (Valkey) that can be switched off for the demo."""

    name = "valkey"
    configured = True
    up = True

    async def get(self, event) -> FeatureSet:
        if not self.up:
            raise ConnectionError("feature store: connection refused")
        return FeatureSet(values={k: 0 for k in REALTIME_FEATURES}, missing=[], computed_at=now_iso(), source_version="demo")


FEATURE_STORE = SwitchableFeatureStore()

# ------------------------------------------------------------------ words

VERDICT = {
    "allow": {"label": "Approved", "title": "Approved", "tone": "green"},
    "review": {"label": "Review", "title": "Sent to manual review", "tone": "amber"},
    "block": {"label": "Declined", "title": "Declined", "tone": "red"},
}

REASON_WORDS = {
    "SANCTIONED_COUNTRY": "Payment originates from a sanctioned country.",
    "ALLOW_LIST": "Customer is on the allow-list.",
    "LARGE_AMOUNT": "Amount is at or above the large-payment review limit.",
    "NEW_ACCOUNT_LARGE_TRANSFER": "A newly opened account is sending a large transfer.",
    "CARD_VELOCITY": "Card used many times within a minute.",
    "DEVICE_MANY_CARDS": "Several different cards used on this device within an hour.",
    "PAYEE_FAN_IN": "Many new senders paid this beneficiary within an hour.",
    "MODEL_HIGH_RISK": "Fraud model score is above the threshold.",
    "DEGRADED_CHECKS": "Some checks were unavailable, so larger payments go to review.",
    "NO_CHECKS_AVAILABLE": "No checks could run, so the safe default was applied.",
}

# id -> (name, description, needs feature store). Thresholds are left out on purpose: they live in the
# rule table and can be changed in the rule editor, and the page always shows the live condition.
RULE_META = {
    "R001": ("Sanctioned country", "Decline payments from sanctioned countries.", False),
    "R002": ("Allow-list", "Always approve allow-listed customers.", False),
    "R003": ("Large transaction amount", "Review unusually large payments.", False),
    "R004": ("New account, large transfer", "Review large transfers from newly opened accounts.", False),
    "R005": ("Card velocity", "Decline a card used many times in a minute.", True),
    "R006": ("Many cards on one device", "Decline a device that used several cards in an hour.", True),
    "R007": ("Beneficiary fan-in", "Review when many new senders pay one beneficiary in an hour.", True),
}

ACTION_WORDS = {"allow": "Approve", "review": "Review", "block": "Decline"}

OUTCOME_WORDS = {
    "succeeded": "Payment settled",
    "failed": "Payment failed",
    "refunded": "Payment refunded",
    "charged_back": "Chargeback received",
}

# ------------------------------------------------------------------ example payments

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


EXAMPLES: dict[str, dict[str, Any]] = {
    "coffee": {"title": "Coffee shop purchase", "line": "Known customer, in store",
               "amount": 6.20, "country": "US", "how": "shop", "account_age_days": 1300},
    "far-away": {"title": "Online order from Iran", "line": "Known customer, online",
                 "amount": 120, "country": "IR", "how": "online", "account_age_days": 1300},
    "new-account": {"title": "Transfer from new account", "line": "Account opened 3 days ago",
                    "amount": 2400, "country": "GB", "how": "transfer", "account_age_days": 3},
    "laptop": {"title": "Laptop purchase", "line": "Known customer, online",
               "amount": 900, "country": "US", "how": "online", "account_age_days": 1300},
    "car": {"title": "Car payment", "line": "Known customer, bank transfer",
            "amount": 15000, "country": "US", "how": "transfer", "account_age_days": 1300},
}

COUNTRIES = {
    "US": "United States", "GB": "United Kingdom", "DE": "Germany", "IN": "India",
    "BR": "Brazil", "NG": "Nigeria", "IR": "Iran", "KP": "North Korea",
}
HOW = {"shop": ("In store", "card_present"), "online": ("Online card", "card_not_present"),
       "transfer": ("Bank transfer", "bank_transfer")}


class PaymentIn(BaseModel):
    example: str | None = None
    amount: float = Field(default=50, gt=0, le=1_000_000)
    country: str = "US"
    how: Literal["shop", "online", "transfer"] = "online"
    account_age_days: int = Field(default=365, ge=0, le=20000)


def build_event(p: PaymentIn) -> tuple[PaymentEvent, dict[str, Any]]:
    if p.example:
        if p.example not in EXAMPLES:
            raise HTTPException(404, "unknown example")
        ex = EXAMPLES[p.example]
        p = PaymentIn(amount=ex["amount"], country=ex["country"], how=ex["how"], account_age_days=ex["account_age_days"])
    if p.country not in COUNTRIES:
        raise HTTPException(422, "unknown country")
    now = NOW()
    channel = HOW[p.how][1]
    acc = "acc_dash_new" if p.account_age_days < 30 else "acc_004211"
    body: dict[str, Any] = {
        "event_id": f"evt_dash_{uuid.uuid4().hex[:12]}",
        "event_time": _iso(now),
        "account_id": acc,
        "account_created_at": _iso(now - timedelta(days=p.account_age_days)),
        "channel": channel,
        "amount": round(p.amount, 2),
        "currency": "USD",
        "country": p.country,
    }
    if channel == "bank_transfer":
        body["payee_id"] = "payee_771203"
    else:
        body["card_id"] = "card_5f1c09a2b7e3d4c1"
    if channel != "card_present":
        body["device_id"] = "device_8a2e1f4c9b0d7e36"
    summary = {"amount": body["amount"], "currency": "USD", "country": p.country, "country_name": COUNTRIES[p.country],
               "how": HOW[p.how][0], "channel": channel, "account_age_days": p.account_age_days,
               "event_id": body["event_id"], "account_id": acc}
    return PaymentEvent.model_validate(body), summary


# ------------------------------------------------------------------ rule table + trace

def rule_table(engine) -> dict[str, Any] | None:
    """The live decision table (inputs + rules) as plain data, from the files the engine loaded."""
    active = engine.active
    if active is None:
        return None
    return rule_table_from_doc(json.loads((paths.LIVE_RULES / active.manifest["file"]).read_text()))


def rule_table_from_doc(doc: dict[str, Any]) -> dict[str, Any]:
    table = next(n for n in doc["nodes"] if n["type"] == "decisionTableNode")["content"]
    inputs = [{"id": i["id"], "field": i["field"], "name": i["name"]} for i in table["inputs"]]
    rules = []
    for r in table["rules"]:
        rid = r["rule_id"].strip('"')
        name, desc, needs = RULE_META.get(rid, (r.get("_description", rid), "", False))
        rules.append({
            "id": rid, "name": name, "description": desc, "needs_features": needs,
            "action": r["action"].strip('"'), "mode": r["mode"].strip('"'), "owner": r["owner"].strip('"'),
            "reason": r["reason"].strip('"'),
            "conditions": [{"input": i["id"], "name": i["name"], "field": i["field"], "test": r[i["id"]].strip()}
                           for i in inputs if r.get(i["id"], "").strip()],
        })
    return {"inputs": inputs, "rules": rules}


def _lookup(context: dict[str, Any], field: str) -> Any:
    cur: Any = context
    for part in field.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


_OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, "<": lambda a, b: a < b}


def eval_cell(test: str, value: Any) -> bool | None:
    """Evaluate one decision-table cell for display. Supports the forms the rule table uses:
    a quoted list ('KP', 'IR'), a single quoted value, or a comparison (>= 10000).
    Returns None when the value is missing (the engine treats that as not matching)."""
    if value is None:
        return None
    t = test.strip()
    for op in (">=", "<=", ">", "<"):
        if t.startswith(op):
            try:
                return _OPS[op](float(value), float(t[len(op):].strip()))
            except (TypeError, ValueError):
                return False
    options = [x.strip().strip("'\"") for x in t.split(",")]
    return str(value) in options


def trace(table: dict[str, Any] | None, context: dict[str, Any], hits: list[Any]) -> list[dict[str, Any]]:
    """Per-rule, per-condition breakdown: what each rule checked, the value it saw, and whether it fired.
    `fired` comes from the engine; `conditions` are re-evaluated here only to show the working."""
    if table is None:
        return []
    fired = {h.rule_id for h in hits}
    out = []
    for r in table["rules"]:
        conds = []
        for c in r["conditions"]:
            value = _lookup(context, c["field"])
            conds.append({"name": c["name"], "test": c["test"], "value": value, "pass": eval_cell(c["test"], value)})
        out.append({**{k: r[k] for k in ("id", "name", "description", "action", "mode", "owner", "needs_features")},
                    "fired": r["id"] in fired, "conditions": conds})
    return out


def policy_step(resp) -> str:
    """Which line of the decision policy produced the answer (mirrors decision_api.policy)."""
    active = {h.action for h in resp.rule_hits if h.mode == "active"}
    codes = {r.code for r in resp.reasons}
    if "block" in active:
        return "An active rule said decline"
    if "allow" in active:
        return "Allow-list rule approved it"
    if "review" in active:
        return "An active rule asked for review"
    if "NO_CHECKS_AVAILABLE" in codes:
        return "No checks ran: safe default applied"
    if "DEGRADED_CHECKS" in codes:
        return "Checks unavailable and amount ≥ $500: review"
    return "No rule fired: approve"


# ------------------------------------------------------------------ helpers

class Tally:
    """Decisions made since the dashboard started (any page)."""

    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()
        self.latency: list[float] = []

    def add(self, decision: str, ms: float | None = None) -> None:
        self.counts[decision] += 1
        if ms is not None:
            self.latency = (self.latency + [ms])[-500:]


TALLY = Tally()


def txn_number(event_id: str) -> int:
    return int(uuid.uuid5(uuid.NAMESPACE_OID, event_id).hex[:6], 16) % 9000 + 1000


def friendly(resp, summary: dict | None = None, table: dict | None = None, context: dict | None = None) -> dict[str, Any]:
    reasons = [{"code": r.code, "words": REASON_WORDS.get(r.code, r.text), "source": r.source} for r in resp.reasons]
    if not reasons and resp.decision == "allow":
        reasons = [{"code": "NO_RULE_FIRED", "words": "No rule fired.", "source": "rule"}]
    return {
        "decision_id": resp.decision_id,
        "txn": txn_number(resp.event_id),
        "decision": resp.decision,
        **VERDICT[resp.decision],
        "reasons": reasons,
        "ms": resp.latency_ms,
        "safe_mode": resp.degraded,
        "score": resp.score,
        "components": resp.components,
        "versions": resp.versions,
        "policy": policy_step(resp),
        "shadow_hits": [h.rule_id for h in resp.rule_hits if h.mode == "shadow"],
        "trace": trace(table, context or {}, resp.rule_hits),
        "payment": summary,
    }


def _service(request: Request):
    return request.app.state.decision_app.state.service


def _rules(request: Request):
    return request.app.state.decision_app.state.rules


def _log(request: Request):
    return request.app.state.decision_app.state.decision_log


# ------------------------------------------------------------------ routes

@router.get("/examples")
def examples() -> dict:
    return {"examples": [{"id": k, **v} for k, v in EXAMPLES.items()],
            "countries": [{"code": k, "name": v} for k, v in COUNTRIES.items()],
            "how": [{"id": k, "name": v[0]} for k, v in HOW.items()]}


@router.post("/check")
async def check(p: PaymentIn, request: Request) -> dict:
    event, summary = build_event(p)
    resp = await _service(request).decide(event)
    TALLY.add(resp.decision, resp.latency_ms)
    features = ({k: 0 for k in REALTIME_FEATURES} if FEATURE_STORE.up else {k: None for k in REALTIME_FEATURES})
    context = {"transaction": event.model_dump(mode="json"), "derived": derived_features(event), "features": features}
    return friendly(resp, summary, rule_table(_rules(request)), context)


class OutcomeIn(BaseModel):
    status: Literal["succeeded", "failed", "refunded", "charged_back"]


@router.post("/{decision_id}/outcome")
async def outcome(decision_id: str, body: OutcomeIn, request: Request) -> dict:
    _log(request).submit({"type": "outcome", "record_id": "o_" + uuid.uuid4().hex[:16],
                          "decision_id": decision_id, "status": body.status, "occurred_at": None, "detail": None})
    return await story(decision_id, request)


class LabelIn(BaseModel):
    label: Literal["fraud", "legit"]


@router.post("/{decision_id}/label")
async def label(decision_id: str, body: LabelIn, request: Request) -> dict:
    _log(request).submit({"type": "label", "record_id": "l_" + uuid.uuid4().hex[:16], "decision_id": decision_id,
                          "label": body.label, "source": "analyst", "note": None})
    return await story(decision_id, request)


@router.get("/{decision_id}/story")
async def story(decision_id: str, request: Request) -> dict:
    """Everything the append-only log knows about one payment, oldest first (times in UTC)."""
    log = _log(request)
    await log.flush()
    # The scan reads the whole file, so keep it off the event loop.
    records = await asyncio.to_thread(_records_for, log.path, decision_id)
    events = []
    for rec in records:
        at = datetime.fromtimestamp(rec.get("logged_at", 0), tz=timezone.utc).strftime("%H:%M:%S")
        if rec["type"] == "decision":
            v = VERDICT[rec["decision"]]
            events.append({"at": at, "kind": "decision", "text": f"Decision: {v['label']}", "tone": v["tone"],
                           "detail": f"ruleset {rec['versions'].get('ruleset')} \u00b7 {rec['latency_ms']} ms"})
        elif rec["type"] == "outcome":
            events.append({"at": at, "kind": "outcome", "text": OUTCOME_WORDS[rec["status"]],
                           "tone": "red" if rec["status"] == "charged_back" else "blue", "detail": "payment outcome"})
        elif rec["type"] == "label":
            fraud = rec["label"] == "fraud"
            events.append({"at": at, "kind": "label", "tone": "red" if fraud else "green",
                           "text": "Labelled fraud" if fraud else "Labelled legitimate", "detail": "analyst review"})
    return {"decision_id": decision_id, "events": events}


def _records_for(path, decision_id: str) -> list[dict]:
    needle = decision_id.encode()
    out = []
    if path.exists():
        with open(path, "rb") as f:
            for line in f:
                if needle in line:
                    rec = orjson.loads(line)
                    if rec.get("decision_id") == decision_id:
                        out.append(rec)
    return out


@router.get("/rules")
def rules(request: Request) -> dict:
    engine = _rules(request)
    table = rule_table(engine)
    rows = []
    for r in (table or {"rules": []})["rules"]:
        used = engine.hits.get(r["id"], 0) if r["mode"] == "active" else engine.shadow_hits.get(r["id"], 0)
        rows.append({**r, "action_words": ACTION_WORDS[r["action"]], "practice": r["mode"] == "shadow", "used": used})
    return {"version": engine.version, "loaded_at": engine.active.loaded_at if engine.active else None,
            "checked": engine.evaluations, "rules": rows}


@router.post("/rules/try-broken")
async def try_broken(request: Request) -> dict:
    """Upload a ruleset with a spelling mistake. The engine must refuse it and keep the old one."""
    engine = _rules(request)
    before = engine.version
    # Keep the running files (which may be a version published from the rule editor), not the repo's v1.
    saved = {f.name: f.read_bytes() for f in paths.LIVE_RULES.iterdir() if f.is_file()}
    for f in paths.TYPO_RULES.iterdir():
        shutil.copy(f, paths.LIVE_RULES / f.name)
    try:
        engine.reload()
        accepted, problem = True, None
    except RulesetError as exc:
        accepted, problem = False, str(exc)
    finally:
        for name, data in saved.items():  # put the running files back on disk
            (paths.LIVE_RULES / name).write_bytes(data)
    mistake = None
    if problem and "'" in problem:
        mistake = problem.split("'")[1]
    return {"accepted": accepted, "still_running": engine.version, "was_running": before,
            "mistake": mistake, "problem": problem}


@router.post("/helpers/{state}")
def helpers(state: Literal["up", "down"]) -> dict:
    FEATURE_STORE.up = state == "up"
    return status_body()


def status_body() -> dict:
    lat = sorted(TALLY.latency)
    return {"memory_box": "up" if FEATURE_STORE.up else "down",
            "answers": {k: TALLY.counts.get(k, 0) for k in ("allow", "review", "block")},
            "p50_ms": lat[len(lat) // 2] if lat else None}


@router.get("/status")
def status() -> dict:
    return status_body()
