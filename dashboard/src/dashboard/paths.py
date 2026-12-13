"""Where things live. Everything the dashboard writes goes under var/ (git-ignored)."""

import os
from pathlib import Path

ROOT = Path(os.environ.get("W3_ROOT", Path(__file__).resolve().parents[3]))
DECISION_API = ROOT / "decision-api"
GOOD_RULES = DECISION_API / "rules"
TYPO_RULES = DECISION_API / "demo" / "typo-rules"

VAR = ROOT / "var"
LIVE_RULES = VAR / "rules"  # the copy the engine reads; the "broken upload" demo writes here
DECISION_LOG = VAR / "decisions.jsonl"
DATASET = VAR / "dataset"
RULE_VERSIONS = VAR / "rule-versions"  # every published rule set, so old decisions can still be explained
RULE_HISTORY = VAR / "rule-history.jsonl"  # who published what, append-only
