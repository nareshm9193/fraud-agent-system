"""Each pattern must leave the clues the architecture says will catch it."""

import pandas as pd
import pytest

from fraudgen import GeneratorConfig, generate
from fraudgen.patterns import REGISTRY, FraudPattern, PatternOutput


def fraud(ds, pattern):
    rows = ds.transactions[ds.transactions.fraud_pattern == pattern]
    assert len(rows), f"{pattern} injected nothing"
    return rows


def test_all_builtin_patterns_registered():
    assert {"card_testing", "account_takeover", "mule_ring", "app_scam"} <= set(REGISTRY)


def test_card_testing_many_cards_one_device_fast(tiny):
    for _, case in fraud(tiny, "card_testing").groupby("fraud_case_id"):
        assert case.device_id.nunique() == 1
        assert case.card_id.nunique() >= 4
        assert (case.event_time.max() - case.event_time.min()) < pd.Timedelta(hours=3)
        assert (case.auth_result == "declined").any()
        assert (case.amount < 2.01).sum() >= 3  # tiny probes


def test_account_takeover_new_device_and_big_amounts(tiny):
    tx = tiny.transactions
    for _, case in fraud(tiny, "account_takeover").groupby("fraud_case_id"):
        acc = case.account_id.iloc[0]
        history = tx[(tx.account_id == acc) & (~tx.is_fraud) & (tx.event_time < case.event_time.min())]
        assert case.device_id.iloc[0] not in set(history.device_id.dropna())
        if len(history) >= 5:
            assert case.amount.median() > 3 * history.amount.median()


def test_mule_ring_shares_device_and_payee(tiny):
    accounts = tiny.accounts.set_index("account_id")
    for _, case in fraud(tiny, "mule_ring").groupby("fraud_case_id"):
        assert case.account_id.nunique() >= 4
        assert case.device_id.nunique() == 1
        transfers = case[case.channel == "bank_transfer"]
        assert transfers.payee_id.nunique() == 1
        assert accounts.loc[case.account_id.unique(), "is_mule"].all()


def test_app_scam_is_sudden_fan_in_from_unrelated_accounts(tiny):
    tx = tiny.transactions
    for _, case in fraud(tiny, "app_scam").groupby("fraud_case_id"):
        payee = case.payee_id.iloc[0]
        assert case.payee_id.nunique() == 1
        assert case.account_id.nunique() >= 8                      # many senders
        assert case.device_id.nunique() == case.account_id.nunique()  # no shared device: not a ring
        assert (case.event_time.max() - case.event_time.min()) <= pd.Timedelta(hours=6)
        before = tx[(tx.payee_id == payee) & (tx.event_time < case.event_time.min())]
        assert before.empty                                         # brand-new beneficiary


def test_unknown_pattern_param_rejected():
    with pytest.raises(ValueError, match="unknown parameters"):
        REGISTRY["card_testing"](not_a_param=1)


def test_unknown_pattern_name_rejected(tiny_cfg):
    import copy
    cfg = copy.deepcopy(tiny_cfg)
    cfg.patterns = {"does_not_exist": {}}
    with pytest.raises(ValueError, match="unknown fraud patterns"):
        generate(cfg)


def test_custom_pattern_plugs_in(tiny_cfg):
    import copy

    from fraudgen.events import make_event
    from fraudgen.patterns import register

    class Nothing(FraudPattern):
        name = "test_one_event"
        description = "test"
        signals = "test"
        defaults = {}

        def inject(self, ctx):
            c = ctx.world.customers[0]
            return PatternOutput(events=[make_event(
                ts=ctx.cfg.start_ts + 10, account_id=c.account_id, account_created_at=c.created_at,
                channel="bank_transfer", amount=1.0, currency="USD", country="US", payee_id="payee_x",
                is_fraud=True, fraud_pattern=self.name, fraud_case_id="t:0")])

    if "test_one_event" not in REGISTRY:
        register(Nothing)
    cfg = copy.deepcopy(tiny_cfg)
    cfg.patterns = {"test_one_event": {}}
    ds = generate(cfg)
    assert ds.summary["by_pattern"] == {"test_one_event": {"events": 1, "cases": 1}}


def test_fraud_rate_is_realistic():
    ds = generate(GeneratorConfig(n_customers=500, days=30, seed=3))
    assert 0.0005 < ds.summary["fraud_rate"] < 0.02
