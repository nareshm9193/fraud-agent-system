"""Rule editor: change a rule's thresholds, action or mode, test the change against the whole
generated dataset, then publish it as a new rule-set version.

Publishing goes through the real rules engine (`RulesEngine.reload`): the new file is compiled
and smoke-tested, and if anything is wrong the running version stays live. Every published
version is archived under var/rule-versions/ so decisions made with an older version can still
be explained, and every publish is appended to var/rule-history.jsonl.

The backtest evaluates the decision table over every payment in the dataset at once with pandas
(the real engine takes ~0.25 ms a payment, about 40 s for 150,000). It supports the cell forms
the editor accepts (a comparison such as `>= 1000`, or a quoted list such as `'KP', 'IR'`), and
tests/test_cases.py checks it against the ZEN engine.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
import time
from typing import Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from decision_api.features import REALTIME_FEATURES
from decision_api.rules_engine import RulesetError

from dashboard import paths
from dashboard.decision_tab import ACTION_WORDS, RULE_META, rule_table_from_doc

router = APIRouter(prefix="/api/rules", tags=["rule editor"])

COMPARISON = re.compile(r"^(>=|<=|>|<)\s*-?\d+(\.\d+)?$")
QUOTED_LIST = re.compile(r"^'[^',]+'(\s*,\s*'[^',]+')*$")
_LOCK = asyncio.Lock()


# ------------------------------------------------------------------ versions on disk

def _table_node(doc: dict) -> dict:
    return next(n for n in doc["nodes"] if n["type"] == "decisionTableNode")["content"]


def live_doc() -> tuple[dict, dict]:
    manifest = json.loads((paths.LIVE_RULES / "manifest.json").read_text())
    return manifest, json.loads((paths.LIVE_RULES / manifest["file"]).read_text())


def archive_live() -> None:
    """Keep a copy of the running version, so its decisions stay explainable after a change."""
    manifest, doc = live_doc()
    paths.RULE_VERSIONS.mkdir(parents=True, exist_ok=True)
    target = paths.RULE_VERSIONS / f"{manifest['version']}.jdm.json"
    if not target.exists():
        target.write_text(json.dumps(doc, indent=2))


def doc_for_version(version: str | None) -> dict | None:
    """The decision table a given version used (None if we never saw that version)."""
    if version:
        f = paths.RULE_VERSIONS / f"{version}.jdm.json"
        if f.exists():
            return json.loads(f.read_text())
    return None


def next_version() -> str:
    seen = [int(m.group(1)) for f in paths.RULE_VERSIONS.glob("v*.jdm.json")
            if (m := re.match(r"v(\d+)\.jdm\.json$", f.name))]
    return f"v{max(seen, default=1) + 1}"


def history() -> list[dict]:
    if not paths.RULE_HISTORY.exists():
        return []
    return [json.loads(line) for line in paths.RULE_HISTORY.read_text().splitlines() if line.strip()][::-1]


# ------------------------------------------------------------------ edits

class RuleEdit(BaseModel):
    id: str
    cells: dict[str, str] = Field(default_factory=dict)  # input id -> test, only for conditions the rule already has
    action: str | None = None
    mode: str | None = None


class DraftIn(BaseModel):
    rules: list[RuleEdit]
    note: str = Field(default="", max_length=300)


def check_cell(test: str) -> str:
    t = test.strip()
    if not (COMPARISON.match(t) or QUOTED_LIST.match(t)):
        raise HTTPException(422, f"“{test}” is not a condition the editor understands. Use a comparison such as "
                                 f">= 1000, or a quoted list such as 'KP', 'IR'.")
    return re.sub(r"\s*,\s*", ", ", re.sub(r"^(>=|<=|>|<)\s*", r"\1 ", t))


def apply_edits(doc: dict, edits: list[RuleEdit]) -> tuple[dict, list[dict]]:
    """Return a new document with the edits applied, plus a plain list of what changed."""
    new = copy.deepcopy(doc)
    table = _table_node(new)
    inputs = {i["id"]: i for i in table["inputs"]}
    by_id = {r["rule_id"].strip('"'): r for r in table["rules"]}
    changes: list[dict] = []
    for e in edits:
        if e.id not in by_id:
            raise HTTPException(422, f"unknown rule {e.id}")
        row = by_id[e.id]
        for cell, test in e.cells.items():
            if cell not in inputs:
                raise HTTPException(422, f"{e.id}: unknown input {cell}")
            if not row.get(cell, "").strip():
                raise HTTPException(422, f"{e.id} has no {inputs[cell]['name']} condition to change")
            clean = check_cell(test)
            if clean != row[cell].strip():
                changes.append({"rule": e.id, "what": inputs[cell]["name"], "from": row[cell].strip(), "to": clean})
                row[cell] = clean
        for key, allowed in (("action", ACTION_WORDS), ("mode", {"active": 1, "shadow": 1})):
            value = getattr(e, key)
            if value is None:
                continue
            if value not in allowed:
                raise HTTPException(422, f"{e.id}: {key} must be one of {sorted(allowed)}")
            if value != row[key].strip('"'):
                changes.append({"rule": e.id, "what": key, "from": row[key].strip('"'), "to": value})
                row[key] = f'"{value}"'
    return new, changes


# ------------------------------------------------------------------ backtest

class Frame:
    """The dataset as the rules see it (transaction.*, derived.*, features.*), built once per dataset."""

    def __init__(self, tx: pd.DataFrame) -> None:
        self.source = tx
        age = (tx.event_time - tx.account_created_at).dt.total_seconds() / 86400
        cols: dict[str, Any] = {f"transaction.{c}": tx[c] for c in ("channel", "amount", "country", "account_id")}
        cols["derived.account_age_days"] = age.round(3)
        # The live feature store is still the W3 stand-in, which reports 0 for every feature.
        for k in REALTIME_FEATURES:
            cols[f"features.{k}"] = 0
        self.ctx = pd.DataFrame(cols, index=tx.index)
        self.is_fraud = tx.is_fraud.to_numpy(bool)
        self.pattern = tx.fraud_pattern


_FRAME: dict[int, Frame] = {}


def frame_for(tx: pd.DataFrame) -> Frame:
    key = id(tx)
    if key not in _FRAME:
        _FRAME.clear()
        _FRAME[key] = Frame(tx)
    return _FRAME[key]


def cell_mask(test: str, values: pd.Series) -> np.ndarray:
    t = test.strip()
    if not t:
        return np.ones(len(values), bool)
    m = re.match(r"^(>=|<=|>|<)\s*(-?\d+(?:\.\d+)?)$", t)
    if m:
        v = pd.to_numeric(values, errors="coerce").to_numpy(float)
        b = float(m.group(2))
        with np.errstate(invalid="ignore"):
            out = {">=": v >= b, "<=": v <= b, ">": v > b, "<": v < b}[m.group(1)]
        return np.where(np.isnan(v), False, out)
    options = [x.strip().strip("'\"") for x in t.split(",")]
    return values.isin(options).to_numpy(bool)


def evaluate(doc: dict, frame: Frame) -> dict[str, Any]:
    """Which rules fire on every payment, and the decision the policy would make (no model, not degraded)."""
    table = _table_node(doc)
    n = len(frame.ctx)
    fired: dict[str, np.ndarray] = {}
    meta: dict[str, tuple[str, str]] = {}
    for r in table["rules"]:
        rid = r["rule_id"].strip('"')
        mask = np.ones(n, bool)
        for i in table["inputs"]:
            test = r.get(i["id"], "").strip()
            if test:
                mask &= cell_mask(test, frame.ctx[i["field"]])
        fired[rid] = mask
        meta[rid] = (r["action"].strip('"'), r["mode"].strip('"'))
    live = lambda action: np.any([m for rid, m in fired.items() if meta[rid] == (action, "active")] or [np.zeros(n, bool)], axis=0)  # noqa: E731
    block, allow, review = live("block"), live("allow"), live("review")
    decision = np.where(block, "block", np.where(allow, "allow", np.where(review, "review", "allow")))
    return {"fired": fired, "meta": meta, "decision": decision}


def summarise(result: dict[str, Any], frame: Frame) -> dict[str, Any]:
    d = result["decision"]
    flagged = d != "allow"
    fraud = frame.is_fraud
    return {
        "review": int((d == "review").sum()),
        "block": int((d == "block").sum()),
        "flagged": int(flagged.sum()),
        "fraud_caught": int((flagged & fraud).sum()),
        "false_alarms": int((flagged & ~fraud).sum()),
    }


def backtest(current: dict, draft: dict, tx: pd.DataFrame) -> dict[str, Any]:
    t0 = time.perf_counter()
    frame = frame_for(tx)
    a, b = evaluate(current, frame), evaluate(draft, frame)
    fraud = frame.is_fraud
    per_rule = []
    for rid in a["fired"]:
        fa, fb = a["fired"][rid], b["fired"].get(rid, np.zeros(len(fraud), bool))
        per_rule.append({
            "id": rid, "name": RULE_META.get(rid, (rid,))[0],
            "current": {"hits": int(fa.sum()), "fraud": int((fa & fraud).sum())},
            "draft": {"hits": int(fb.sum()), "fraud": int((fb & fraud).sum())},
            "mode": b["meta"][rid][1], "action": b["meta"][rid][0],
        })
    flipped = a["decision"] != b["decision"]
    newly = flipped & (b["decision"] != "allow") & (a["decision"] == "allow")
    dropped = flipped & (b["decision"] == "allow") & (a["decision"] != "allow")
    examples = []
    for idx in np.flatnonzero(flipped)[:8]:
        row = tx.iloc[idx]
        examples.append({"event_id": row.event_id, "amount": round(float(row.amount), 2), "channel": row.channel,
                         "country": row.country, "from": str(a["decision"][idx]), "to": str(b["decision"][idx]),
                         "fraud": bool(row.is_fraud)})
    return {
        "payments": int(len(tx)), "fraud": int(fraud.sum()),
        "current": summarise(a, frame), "draft": summarise(b, frame),
        "changed": {"decisions": int(flipped.sum()), "newly_flagged": int(newly.sum()),
                    "newly_flagged_fraud": int((newly & fraud).sum()),
                    "no_longer_flagged": int(dropped.sum()), "no_longer_flagged_fraud": int((dropped & fraud).sum())},
        "per_rule": per_rule, "examples": examples, "ms": round((time.perf_counter() - t0) * 1000, 1),
        "features_note": "Real-time features are the W3 stand-in (all 0), the same as the live service.",
    }


# ------------------------------------------------------------------ publish

def publish_doc(engine, doc: dict, note: str, changes: list[dict], by: str = "analyst") -> dict[str, Any]:
    """Write `doc` as the next version and ask the engine to load it. The engine refuses a bad
    rule set and keeps the running one; in that case the files on disk are put back too."""
    old_manifest, old_doc = live_doc()
    version = next_version()
    manifest = {**old_manifest, "version": version, "updated_at": time.strftime("%Y-%m-%d"), "updated_by": by,
                "notes": note or "Edited in the dashboard rule editor."}
    (paths.LIVE_RULES / manifest["file"]).write_text(json.dumps(doc, indent=2))
    (paths.LIVE_RULES / "manifest.json").write_text(json.dumps(manifest, indent=2))
    try:
        engine.reload()
    except RulesetError as exc:
        (paths.LIVE_RULES / old_manifest["file"]).write_text(json.dumps(old_doc, indent=2))
        (paths.LIVE_RULES / "manifest.json").write_text(json.dumps(old_manifest, indent=2))
        return {"published": False, "problem": str(exc), "still_running": engine.version}
    archive_live()
    entry = {"version": version, "previous": old_manifest["version"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "by": by, "note": manifest["notes"], "changes": changes}
    with open(paths.RULE_HISTORY, "a") as f:
        f.write(json.dumps(entry) + "\n")
    return {"published": True, "version": version, "entry": entry}


# ------------------------------------------------------------------ routes

def _engine(request: Request):
    return request.app.state.decision_app.state.rules


def _dataset() -> pd.DataFrame:
    from dashboard.generator_tab import STATE, _load_existing

    _load_existing()
    if STATE.tx is None:
        raise HTTPException(409, "Generate a dataset first (Fraud Data Generator page): the test runs the change over it.")
    return STATE.tx


@router.get("/editor")
def editor(request: Request) -> dict:
    engine = _engine(request)
    manifest, doc = live_doc()
    table = rule_table_from_doc(doc)
    return {"version": engine.version, "manifest": manifest, "inputs": table["inputs"],
            "rules": [{**r, "action_words": ACTION_WORDS[r["action"]]} for r in table["rules"]],
            "history": history()}


@router.post("/backtest")
async def run_backtest(body: DraftIn) -> dict:
    _, doc = live_doc()
    draft, changes = apply_edits(doc, body.rules)
    tx = _dataset()
    result = await asyncio.to_thread(backtest, doc, draft, tx)
    return {**result, "edits": changes}


@router.post("/publish")
async def publish(body: DraftIn, request: Request) -> dict:
    async with _LOCK:
        _, doc = live_doc()
        draft, changes = apply_edits(doc, body.rules)
        if not changes:
            raise HTTPException(422, "Nothing changed: edit a rule first.")
        result = await asyncio.to_thread(publish_doc, _engine(request), draft, body.note, changes)
    return {**result, "editor": editor(request)}


@router.post("/restore")
async def restore(request: Request) -> dict:
    """Publish the original rule set again, as a new version (history is never rewritten)."""
    async with _LOCK:
        manifest = json.loads((paths.GOOD_RULES / "manifest.json").read_text())
        original = json.loads((paths.GOOD_RULES / manifest["file"]).read_text())
        _, doc = live_doc()
        if _table_node(doc) == _table_node(original):
            raise HTTPException(422, "The original rules are already live.")
        result = await asyncio.to_thread(publish_doc, _engine(request), original,
                                         f"Restored the original rules ({manifest['version']}).",
                                         [{"rule": "all", "what": "restore", "from": "", "to": manifest["version"]}])
    return {**result, "editor": editor(request)}


def startup() -> None:
    """Called when the dashboard starts: make sure the running version is archived."""
    archive_live()
