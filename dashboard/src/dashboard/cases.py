"""Case review: every payment the Decision API declined or sent to review becomes a case.

Cases are read from the append-only decision log; nothing is stored anywhere else. An analyst's
work is appended to the same log:
  label  {label: fraud|legit, source: analyst, analyst, note}   closes the case (training labels)
  case   {action: escalate|note, analyst, note}                 escalates it, or adds a note
A case's status is worked out from those records, oldest first: the latest label or escalation wins.

The log can hold hundreds of thousands of decisions after a few replays, so `CaseIndex` reads it
incrementally: it remembers how far it has read and only parses the new lines on each request.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import numpy as np
import orjson
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from dashboard import paths
from dashboard.decision_tab import (COUNTRIES, OUTCOME_WORDS, REASON_WORDS, RULE_META, VERDICT, rule_table_from_doc,
                                    trace, txn_number)
from dashboard.rule_editor import doc_for_version

router = APIRouter(prefix="/api/cases", tags=["case review"])

CHANNEL_WORDS = {"card_present": "In store", "card_not_present": "Online card", "bank_transfer": "Bank transfer"}
STATUS_WORDS = {"open": "Open", "escalated": "Escalated", "fraud": "Confirmed fraud", "legit": "Legitimate"}
CLOSED = {"fraud", "legit"}
PATTERN_WORDS = {"card_testing": "Card testing", "account_takeover": "Account takeover", "mule_ring": "Mule ring",
                 "app_scam": "Authorised push payment scam"}
HISTORY_PER_ACCOUNT = 30
COUNTRY_NAMES = {**COUNTRIES, "FR": "France", "CA": "Canada", "ES": "Spain", "AU": "Australia", "NL": "Netherlands",
                 "IT": "Italy", "MX": "Mexico", "JP": "Japan", "SG": "Singapore", "AE": "United Arab Emirates",
                 "ZA": "South Africa", "PL": "Poland", "SE": "Sweden", "IE": "Ireland", "SY": "Syria", "CU": "Cuba"}


class CaseIndex:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.offset = 0
        self.cases: dict[str, dict[str, Any]] = {}
        self.events: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.accounts: dict[str, deque] = defaultdict(lambda: deque(maxlen=HISTORY_PER_ACCOUNT))

    def refresh(self) -> None:
        with self.lock:
            if not self.path.exists():
                self.reset()
                return
            size = self.path.stat().st_size
            if size < self.offset:  # the log was replaced (e.g. tests): start again
                self.reset()
            if size == self.offset:
                return
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                chunk = f.read(size - self.offset)
            end = chunk.rfind(b"\n") + 1  # only whole lines; a half-written one is read next time
            for line in chunk[:end].splitlines():
                if line.strip():
                    self._add(orjson.loads(line))
            self.offset += end

    def _add(self, rec: dict[str, Any]) -> None:
        kind = rec.get("type")
        if kind == "decision":
            req = rec.get("request") or {}
            self.accounts[req.get("account_id")].append({
                "decision_id": rec["decision_id"], "event_time": req.get("event_time"), "amount": req.get("amount"),
                "channel": req.get("channel"), "country": req.get("country"), "payee_id": req.get("payee_id"),
                "device_id": req.get("device_id"), "decision": rec["decision"]})
            if rec["decision"] in ("review", "block"):
                self.cases[rec["decision_id"]] = rec
        elif kind in ("label", "outcome", "case") and rec.get("decision_id"):
            self.events[rec["decision_id"]].append(rec)

    def status(self, decision_id: str) -> str:
        status = "open"
        for e in self.events.get(decision_id, ()):
            if e["type"] == "label" and e.get("source") == "analyst":
                status = e["label"]
            elif e["type"] == "case" and e.get("action") == "escalate":
                status = "escalated"
        return status


INDEX: dict[str, CaseIndex] = {}


def index_for(path: Path) -> CaseIndex:
    key = str(path)
    if key not in INDEX:
        INDEX[key] = CaseIndex(path)
    return INDEX[key]


async def fresh_index(request: Request) -> CaseIndex:
    log = request.app.state.decision_app.state.decision_log
    await log.flush()
    idx = index_for(log.path)
    await asyncio.to_thread(idx.refresh)
    return idx


# ------------------------------------------------------------------ shaping

def _fired(rec: dict, mode: str) -> list[str]:
    return [h["rule_id"] for h in rec.get("rule_hits") or [] if h.get("mode") == mode]


def priority(rec: dict) -> float:
    """No model score yet, so: declines before reviews, then larger amounts first."""
    return (1 if rec["decision"] == "block" else 0) * 1e12 + float((rec.get("request") or {}).get("amount") or 0)


def _ago(ts: float) -> str:
    s = max(0, int(datetime.now(timezone.utc).timestamp() - ts))
    return f"{s}s" if s < 60 else f"{s // 60}m" if s < 3600 else f"{s // 3600}h" if s < 86400 else f"{s // 86400}d"


def summary(rec: dict, status: str) -> dict[str, Any]:
    req = rec.get("request") or {}
    codes = rec.get("reasons") or []
    return {
        "id": rec["decision_id"], "txn": txn_number(rec["event_id"]), "decision": rec["decision"],
        **{k: VERDICT[rec["decision"]][k] for k in ("label", "tone")},
        "amount": req.get("amount"), "currency": req.get("currency", "USD"), "country": req.get("country"),
        "channel": CHANNEL_WORDS.get(req.get("channel"), req.get("channel")), "account_id": req.get("account_id"),
        "event_time": req.get("event_time"), "logged_at": rec.get("logged_at"), "age": _ago(rec.get("logged_at", 0)),
        "rules": _fired(rec, "active"), "shadow": _fired(rec, "shadow"),
        "reason": REASON_WORDS.get(codes[0], codes[0]) if codes else "",
        "status": status, "status_words": STATUS_WORDS[status], "degraded": rec.get("degraded", False),
    }


SORTS = {
    "priority": (lambda r: priority(r), True),
    "newest": (lambda r: r.get("logged_at", 0), True),
    "oldest": (lambda r: r.get("logged_at", 0), False),
    "amount": (lambda r: float((r.get("request") or {}).get("amount") or 0), True),
}


def _timeline(idx: CaseIndex, rec: dict) -> list[dict[str, Any]]:
    def at(ts: float) -> str:
        return datetime.fromtimestamp(ts or 0, tz=timezone.utc).strftime("%b %d %H:%M:%S")

    v = VERDICT[rec["decision"]]
    out = [{"at": at(rec.get("logged_at")), "kind": "decision", "tone": v["tone"], "text": f"Decision: {v['label']}",
            "detail": f"ruleset {rec['versions'].get('ruleset')} · {rec['latency_ms']} ms", "note": None}]
    for e in idx.events.get(rec["decision_id"], ()):
        who = e.get("analyst") or e.get("source") or ""
        if e["type"] == "outcome":
            out.append({"at": at(e.get("logged_at")), "kind": "outcome", "text": OUTCOME_WORDS[e["status"]],
                        "tone": "red" if e["status"] == "charged_back" else "blue", "detail": "payment outcome", "note": None})
        elif e["type"] == "label":
            fraud = e["label"] == "fraud"
            out.append({"at": at(e.get("logged_at")), "kind": "label", "tone": "red" if fraud else "green",
                        "text": "Confirmed fraud" if fraud else "Marked legitimate", "detail": who, "note": e.get("note")})
        elif e["type"] == "case":
            esc = e["action"] == "escalate"
            out.append({"at": at(e.get("logged_at")), "kind": "case", "tone": "amber" if esc else "blue",
                        "text": "Escalated" if esc else "Note added", "detail": who, "note": e.get("note")})
    return out


def detail(idx: CaseIndex, rec: dict) -> dict[str, Any]:
    req = rec.get("request") or {}
    version = (rec.get("versions") or {}).get("ruleset")
    doc = doc_for_version(version)
    context = {"transaction": req, "derived": rec.get("derived") or {}, "features": rec.get("features") or {}}
    hits = [SimpleNamespace(rule_id=h["rule_id"]) for h in rec.get("rule_hits") or []]
    tr = trace(rule_table_from_doc(doc), context, hits) if doc else []
    if not tr:  # a version we never archived: show what the log says fired
        tr = [{"id": h["rule_id"], "name": RULE_META.get(h["rule_id"], (h["rule_id"],))[0], "description": "",
               "action": h["action"], "mode": h["mode"], "owner": h.get("owner", ""), "needs_features": False,
               "fired": True, "conditions": []} for h in rec.get("rule_hits") or []]
    account = req.get("account_id")
    history = []
    for h in reversed(idx.accounts.get(account, ())):
        st = idx.status(h["decision_id"]) if h["decision_id"] in idx.cases else None
        history.append({**h, "channel": CHANNEL_WORDS.get(h["channel"], h["channel"]), "this": h["decision_id"] == rec["decision_id"],
                        "tone": VERDICT[h["decision"]]["tone"], "label": VERDICT[h["decision"]]["label"],
                        "case_status": STATUS_WORDS.get(st) if st else None})
    status = idx.status(rec["decision_id"])
    derived = rec.get("derived") or {}
    return {
        **summary(rec, status),
        "event_id": rec["event_id"], "ruleset": version,
        "fields": [
            ["Amount", f"${float(req.get('amount') or 0):,.2f} {req.get('currency', 'USD')}"],
            ["Country", f"{COUNTRY_NAMES.get(req.get('country'), req.get('country'))} ({req.get('country')})"],
            ["Channel", CHANNEL_WORDS.get(req.get("channel"), req.get("channel"))],
            ["Payment time (UTC)", (req.get("event_time") or "").replace("T", " ").replace("Z", "")],
            ["Account", account],
            ["Account age", f"{derived['account_age_days']:,.1f} days" if derived.get("account_age_days") is not None else "unknown"],
            ["Payee", req.get("payee_id") or "–"], ["Card", req.get("card_id") or "–"], ["Device", req.get("device_id") or "–"],
        ],
        "reasons": [REASON_WORDS.get(c, c) for c in rec.get("reasons") or []],
        "trace": tr,
        "history": history,
        "timeline": _timeline(idx, rec),
        "closed": status in CLOSED,
    }


# ------------------------------------------------------------------ routes

@router.get("")
async def queue(request: Request, status: Literal["open", "escalated", "closed", "all"] = "open",
                rule: str | None = None, sort: Literal["priority", "newest", "oldest", "amount"] = "priority",
                limit: int = 200) -> dict:
    idx = await fresh_index(request)
    counts = {"open": 0, "escalated": 0, "fraud": 0, "legit": 0}
    rules: set[str] = set()
    rows = []
    for rec in idx.cases.values():
        st = idx.status(rec["decision_id"])
        counts[st] += 1
        fired = _fired(rec, "active")
        rules.update(fired)
        if status == "closed" and st not in CLOSED or status in ("open", "escalated") and st != status:
            continue
        if rule and rule not in fired:
            continue
        rows.append((rec, st))
    key, reverse = SORTS[sort]
    rows.sort(key=lambda x: key(x[0]), reverse=reverse)
    reviewed = counts["fraud"] + counts["legit"]
    return {
        "counts": {**counts, "closed": reviewed, "all": len(idx.cases)},
        "precision": round(counts["fraud"] / reviewed, 3) if reviewed else None,
        "matching": len(rows),
        "cases": [summary(rec, st) for rec, st in rows[: max(1, min(limit, 500))]],
        "rules": [{"id": r, "name": RULE_META.get(r, (r,))[0]} for r in sorted(rules)],
    }


@router.get("/quality")
async def quality(request: Request) -> dict:
    """Per rule: how many of its cases analysts confirmed as fraud, and how many were false alarms."""
    idx = await fresh_index(request)
    per: dict[str, dict[str, int]] = defaultdict(lambda: {"cases": 0, "open": 0, "escalated": 0, "fraud": 0, "legit": 0})
    for rec in idx.cases.values():
        st = idx.status(rec["decision_id"])
        for rid in set(_fired(rec, "active") + _fired(rec, "shadow")) or {"(policy)"}:
            row = per[rid]
            row["cases"] += 1
            row[st] += 1
    out = []
    for rid, row in sorted(per.items()):
        reviewed = row["fraud"] + row["legit"]
        out.append({"id": rid, "name": RULE_META.get(rid, ("Fallback policy" if rid == "(policy)" else rid,))[0], **row,
                    "reviewed": reviewed, "precision": round(row["fraud"] / reviewed, 3) if reviewed else None})
    return {"rules": out}


@router.get("/{decision_id}")
async def get_case(decision_id: str, request: Request) -> dict:
    idx = await fresh_index(request)
    rec = idx.cases.get(decision_id)
    if rec is None:
        raise HTTPException(404, "no case with that id (only declined and review decisions are cases)")
    return detail(idx, rec)


class ActionIn(BaseModel):
    action: Literal["fraud", "legit", "escalate", "note"]
    note: str = Field(default="", max_length=500)
    analyst: str = Field(default="analyst", min_length=1, max_length=40)


@router.post("/{decision_id}/action")
async def act(decision_id: str, body: ActionIn, request: Request) -> dict:
    idx = await fresh_index(request)
    if decision_id not in idx.cases:
        raise HTTPException(404, "no case with that id")
    note = body.note.strip() or None
    if body.action == "note" and not note:
        raise HTTPException(422, "write a note first")
    if body.action == "escalate" and not note:
        raise HTTPException(422, "say why you are escalating it")
    log = request.app.state.decision_app.state.decision_log
    if body.action in ("fraud", "legit"):
        log.submit({"type": "label", "record_id": "l_" + uuid.uuid4().hex[:16], "decision_id": decision_id,
                    "label": body.action, "source": "analyst", "analyst": body.analyst, "note": note})
    else:
        log.submit({"type": "case", "record_id": "c_" + uuid.uuid4().hex[:16], "decision_id": decision_id,
                    "action": body.action, "analyst": body.analyst, "note": note})
    return await get_case(decision_id, request)


@router.get("/{decision_id}/truth")
async def truth(decision_id: str, request: Request) -> dict:
    """What the generator injected for this payment. Only exists because the data is synthetic:
    a real analyst never gets this, so the page hides it behind a button."""
    from dashboard.generator_tab import STATE, _load_existing

    idx = await fresh_index(request)
    rec = idx.cases.get(decision_id)
    if rec is None:
        raise HTTPException(404, "no case with that id")
    _load_existing()
    tx = STATE.tx
    if tx is None:
        return {"known": False}
    eid = rec["event_id"]
    candidates = [eid, eid.rsplit("_", 1)[0]]  # replays add a run suffix to the dataset's event id
    for c in candidates:
        hit = np.flatnonzero(tx.event_id.to_numpy() == c)
        if hit.size:
            row = tx.iloc[hit[0]]
            pattern = row.fraud_pattern if isinstance(row.fraud_pattern, str) else None
            return {"known": True, "is_fraud": bool(row.is_fraud), "pattern": PATTERN_WORDS.get(pattern, pattern)}
    return {"known": False}


class SeedIn(BaseModel):
    legit: int = Field(default=3000, ge=0, le=20000)


@router.post("/seed")
async def seed(body: SeedIn, request: Request) -> dict:
    """Fill the queue: replay every fraudulent payment in the dataset plus a random sample of
    legitimate ones through the real decision service, in time order."""
    from dashboard.generator_tab import STATE, RunIn, _load_existing, replay_frame, run, sample_for_cases

    _load_existing()
    generated = STATE.tx is None
    if generated:  # nothing to replay yet: make the default dataset first
        await run(RunIn())
    before = len((await fresh_index(request)).cases)
    df = sample_for_cases(body.legit)
    result = await replay_frame(df, request)
    after = len((await fresh_index(request)).cases)
    return {**result, "new_cases": after - before, "generated": generated}
