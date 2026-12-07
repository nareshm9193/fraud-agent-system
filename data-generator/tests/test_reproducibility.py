import copy

import pandas as pd

from fraudgen import generate


def test_same_seed_same_dataset(tiny_cfg, tiny):
    again = generate(copy.deepcopy(tiny_cfg))
    pd.testing.assert_frame_equal(tiny.transactions, again.transactions)
    pd.testing.assert_frame_equal(tiny.accounts, again.accounts)


def test_different_seed_different_dataset(tiny_cfg, tiny):
    cfg = copy.deepcopy(tiny_cfg)
    cfg.seed += 1
    other = generate(cfg)
    assert not tiny.transactions[["account_id", "amount"]].equals(other.transactions[["account_id", "amount"]])


def test_removing_a_pattern_does_not_change_the_others(tiny_cfg, tiny):
    cfg = copy.deepcopy(tiny_cfg)
    del cfg.patterns["app_scam"]
    without = generate(cfg)
    cols = ["event_time", "account_id", "amount", "card_id", "device_id", "fraud_case_id"]
    for pattern in ("card_testing", "account_takeover", "mule_ring"):
        a = tiny.transactions.loc[tiny.transactions.fraud_pattern == pattern, cols].reset_index(drop=True)
        b = without.transactions.loc[without.transactions.fraud_pattern == pattern, cols].reset_index(drop=True)
        pd.testing.assert_frame_equal(a, b)
    assert "app_scam" not in set(without.transactions.fraud_pattern.dropna())
