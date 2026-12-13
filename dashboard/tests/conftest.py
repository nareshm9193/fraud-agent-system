"""Shared test helpers: every test app writes under its own temporary var/ folder."""

PATHS = (("VAR", ""), ("LIVE_RULES", "rules"), ("DECISION_LOG", "decisions.jsonl"), ("DATASET", "dataset"),
         ("RULE_VERSIONS", "rule-versions"), ("RULE_HISTORY", "rule-history.jsonl"))


def point_paths_at(mp, var) -> None:
    from dashboard import paths
    from dashboard.generator_tab import STATE

    for name, sub in PATHS:
        mp.setattr(paths, name, var / sub if sub else var)
    mp.setattr(STATE, "tx", None)  # the generator keeps the last dataset in memory: start without one
    mp.setattr(STATE, "info", None)
