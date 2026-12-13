import json

import jsonschema

from fraudgen.output import iter_requests
from conftest import ROOT

SCHEMA = json.loads((ROOT / "schema" / "payment_event.v1.json").read_text())


def test_every_request_matches_canonical_schema(tiny):
    validator = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker())
    for req, _ in iter_requests(tiny.transactions):
        errors = list(validator.iter_errors(req))
        assert not errors, (req, [e.message for e in errors])


def test_requests_carry_no_labels(tiny):
    req, labels = next(iter_requests(tiny.transactions))
    assert "is_fraud" not in req and "fraud_pattern" not in req
    assert set(labels) == {"is_fraud", "fraud_pattern", "auth_result"}


def test_identifiers_are_hashed(tiny):
    df = tiny.transactions
    for col, prefix in (("card_id", "card_"), ("device_id", "device_"), ("ip_hash", "ip_")):
        values = df[col].dropna()
        assert values.str.match(rf"^{prefix}[0-9a-f]{{16}}$").all(), col


def test_event_ids_unique_and_time_ordered(tiny):
    df = tiny.transactions
    assert df.event_id.is_unique
    assert df.event_time.is_monotonic_increasing


def test_chronological_split(tiny):
    df = tiny.transactions
    assert df.loc[df.split == "train", "event_time"].max() < df.loc[df.split == "valid", "event_time"].min()
    assert df.loc[df.split == "valid", "event_time"].max() < df.loc[df.split == "test", "event_time"].min()
