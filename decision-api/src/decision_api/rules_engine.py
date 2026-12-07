"""Rules engine (component 5): GoRules ZEN decision tables, loaded from JSON with last-known-good fallback.

Lifecycle:
  load -> parse JSON -> compile in ZEN -> validate outputs on smoke events -> atomic swap.
If any step fails, the previously active ruleset stays live and the error is reported via
GET /v1/rules and /readyz. A bad edit can never take the rules down.
"""

from __future__ import annotations

import json
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import zen

from decision_api.reasons import REASONS

VALID_ACTIONS = {"allow", "review", "block"}
VALID_MODES = {"active", "shadow"}

# Events the ruleset must evaluate without error before it can go live.
SMOKE_CONTEXTS: list[dict[str, Any]] = [
    {"transaction": {"channel": "card_present", "amount": 10.0, "country": "US", "account_id": "smoke"},
     "derived": {"account_age_days": 400}, "features": {}},
    {"transaction": {"channel": "bank_transfer", "amount": 50000.0, "country": "IR", "account_id": "smoke"},
     "derived": {"account_age_days": 1}, "features": {"card_txn_1m": 9, "device_distinct_cards_1h": 9, "payee_new_senders_1h": 9}},
    {"transaction": {"channel": "card_not_present", "amount": 1.0, "country": "GB", "account_id": "smoke"},
     "derived": {"account_age_days": None}, "features": {"card_txn_1m": None}},
]


class RulesetError(Exception):
    pass


@dataclass
class LoadedRuleset:
    version: str
    manifest: dict[str, Any]
    decision: Any
    loaded_at: str
    rule_ids: list[str]


@dataclass
class RulesEngine:
    rules_dir: Path
    active: LoadedRuleset | None = None
    last_error: str | None = None
    last_error_at: str | None = None
    hits: Counter = field(default_factory=Counter)
    shadow_hits: Counter = field(default_factory=Counter)
    evaluations: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    configured = True

    @property
    def version(self) -> str | None:
        return self.active.version if self.active else None

    def reload(self) -> LoadedRuleset:
        """Load from disk. On failure, keep serving the last-known-good ruleset and raise."""
        try:
            candidate = self._build()
        except Exception as exc:  # noqa: BLE001 - every failure must keep LKG live
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_error_at = _now()
            raise RulesetError(self.last_error) from exc
        with self._lock:
            if self.active is None or candidate.version != self.active.version:
                self.hits.clear()
                self.shadow_hits.clear()
                self.evaluations = 0
            self.active = candidate
            self.last_error = None
        return candidate

    def _build(self) -> LoadedRuleset:
        manifest = json.loads((self.rules_dir / "manifest.json").read_text())
        for key in ("version", "file"):
            if not manifest.get(key):
                raise RulesetError(f"manifest.json missing {key!r}")
        content = (self.rules_dir / manifest["file"]).read_text()
        json.loads(content)  # clear error message for malformed JSON
        decision = zen.ZenEngine().create_decision(content)
        rule_ids: set[str] = set()
        for ctx in SMOKE_CONTEXTS:
            for hit in _as_list(decision.evaluate(ctx)["result"]):
                _validate_hit(hit)
                rule_ids.add(hit["rule_id"])
        return LoadedRuleset(version=str(manifest["version"]), manifest=manifest, decision=decision,
                             loaded_at=_now(), rule_ids=sorted(rule_ids))

    async def evaluate(self, context: dict[str, Any]) -> list[dict[str, Any]]:
        ruleset = self.active
        if ruleset is None:
            raise RulesetError("no ruleset loaded")
        result = await ruleset.decision.async_evaluate(context)
        hits = _as_list(result["result"])
        for hit in hits:
            _validate_hit(hit)
        self.evaluations += 1
        for hit in hits:
            (self.hits if hit["mode"] == "active" else self.shadow_hits)[hit["rule_id"]] += 1
        return hits

    def status(self) -> dict[str, Any]:
        n = max(self.evaluations, 1)
        return {
            "loaded": self.active is not None,
            "version": self.version,
            "manifest": self.active.manifest if self.active else None,
            "loaded_at": self.active.loaded_at if self.active else None,
            "last_error": self.last_error,
            "last_error_at": self.last_error_at,
            "evaluations": self.evaluations,
            "hit_rate": {k: round(v / n, 6) for k, v in sorted(self.hits.items())},
            "shadow_hit_rate": {k: round(v / n, 6) for k, v in sorted(self.shadow_hits.items())},
        }


def _as_list(result: Any) -> list[dict[str, Any]]:
    if result is None:
        return []
    if isinstance(result, dict):
        return [result] if result else []
    return list(result)


def _validate_hit(hit: dict[str, Any]) -> None:
    missing = {"rule_id", "action", "reason_code", "mode"} - set(hit)
    if missing:
        raise RulesetError(f"rule output missing {sorted(missing)}: {hit}")
    if hit["action"] not in VALID_ACTIONS:
        raise RulesetError(f"rule {hit['rule_id']}: invalid action {hit['action']!r}")
    if hit["mode"] not in VALID_MODES:
        raise RulesetError(f"rule {hit['rule_id']}: invalid mode {hit['mode']!r}")
    if hit["reason_code"] not in REASONS:
        raise RulesetError(f"rule {hit['rule_id']}: unknown reason code {hit['reason_code']!r} (add it to reasons.py)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
