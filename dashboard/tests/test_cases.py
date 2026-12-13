"""Case review and rule editor, through the dashboard API with the real Decision API, rules
engine, decision log and generator."""

import json

import numpy as np
import pytest
import zen
from fastapi.testclient import TestClient

from conftest import point_paths_at
from decision_api.features import REALTIME_FEATURES, derived_features
from decision_api.schemas import PaymentEvent
from fraudgen.output import to_request


@pytest.fixture
def var(tmp_path):
    mp = pytest.MonkeyPatch()
    point_paths_at(mp, tmp_path)
    yield tmp_path
    mp.undo()


def make_client(var):
    from dashboard.app import build
    return TestClient(build())


@pytest.fixture
def client(var):
    with make_client(var) as c:
        c.post("/api/generator/run", json={"shoppers": 400, "days": 20, "lucky_number": 3})
        yield c


def seed(c, legit=800):
    r = c.post("/api/cases/seed", json={"legit": legit}).json()
    assert r["sent"] > legit
    return r


def test_queue_holds_every_review_and_decline(client):
    r = seed(client)
    q = client.get("/api/cases?status=all").json()
    assert q["counts"]["all"] == r["answers"]["review"] + r["answers"]["block"] == r["new_cases"] > 0
    assert q["counts"]["open"] == q["counts"]["all"]
    # payments run by hand on the Decision API page become cases too, approvals don't
    client.post("/api/decision/check", json={"example": "car"})
    client.post("/api/decision/check", json={"example": "coffee"})
    q2 = client.get("/api/cases?status=all").json()
    assert q2["counts"]["all"] == q["counts"]["all"] + 1
    assert {x["decision"] for x in q2["cases"]} <= {"review", "block"}


def test_priority_and_filters(client):
    seed(client)
    client.post("/api/decision/check", json={"example": "far-away"})  # a decline
    cases = client.get("/api/cases?status=all&sort=priority").json()["cases"]
    assert cases[0]["decision"] == "block"
    amounts = [c["amount"] for c in cases if c["decision"] == "review"]
    assert amounts == sorted(amounts, reverse=True)
    only = client.get("/api/cases?status=all&rule=R001").json()
    assert only["matching"] == 1 and only["cases"][0]["rules"] == ["R001"]


def test_case_detail_explains_with_the_version_it_was_decided_with(client):
    seed(client)
    case = client.get("/api/cases?status=all").json()["cases"][0]
    d = client.get(f"/api/cases/{case['id']}").json()
    fired = [t for t in d["trace"] if t["fired"]]
    assert fired and all(all(c["pass"] for c in t["conditions"]) for t in fired)
    assert d["ruleset"] == "v1" and d["status"] == "open" and d["history"]
    assert any(h["this"] for h in d["history"])
    assert d["timeline"][0]["kind"] == "decision"
    truth = client.get(f"/api/cases/{case['id']}/truth").json()
    assert truth["known"] and truth["is_fraud"] in (True, False)


def test_analyst_actions_are_appended_and_set_the_status(client, var):
    seed(client)
    ids = [c["id"] for c in client.get("/api/cases").json()["cases"][:3]]
    assert client.post(f"/api/cases/{ids[0]}/action", json={"action": "escalate"}).status_code == 422  # needs a reason
    assert client.post(f"/api/cases/{ids[0]}/action", json={"action": "note"}).status_code == 422
    client.post(f"/api/cases/{ids[0]}/action", json={"action": "note", "note": "called the customer"})
    d = client.post(f"/api/cases/{ids[0]}/action", json={"action": "escalate", "note": "shares a device"}).json()
    assert d["status"] == "escalated" and d["timeline"][-1]["note"] == "shares a device"
    d = client.post(f"/api/cases/{ids[0]}/action", json={"action": "fraud", "analyst": "ana"}).json()
    assert d["status"] == "fraud" and d["closed"] and d["timeline"][-1]["detail"] == "ana"
    client.post(f"/api/cases/{ids[1]}/action", json={"action": "legit", "note": "regular rent payment"})
    q = client.get("/api/cases").json()
    assert q["counts"]["fraud"] == 1 and q["counts"]["legit"] == 1 and q["counts"]["escalated"] == 0
    assert q["precision"] == 0.5 and ids[0] not in [c["id"] for c in q["cases"]]
    closed = client.get("/api/cases?status=closed").json()["cases"]
    assert {c["id"] for c in closed} == set(ids[:2])
    # every action is a new line in the decision log; nothing was edited
    lines = [json.loads(x) for x in (var / "decisions.jsonl").read_text().splitlines()]
    mine = [x for x in lines if x.get("decision_id") == ids[0] and x["type"] != "decision"]
    assert [x["type"] for x in mine] == ["case", "case", "label"]
    assert mine[-1]["label"] == "fraud" and mine[-1]["source"] == "analyst"
    quality = {r["id"]: r for r in client.get("/api/cases/quality").json()["rules"]}
    assert sum(r["fraud"] for r in quality.values()) >= 1


def test_index_reads_only_new_lines_and_survives_a_replaced_log(client, var):
    from dashboard.cases import index_for
    seed(client, legit=200)
    client.get("/api/cases")
    idx = index_for(var / "decisions.jsonl")
    before, offset = len(idx.cases), idx.offset
    assert offset == (var / "decisions.jsonl").stat().st_size
    client.post("/api/decision/check", json={"example": "car"})
    client.get("/api/cases")
    assert len(idx.cases) == before + 1 and idx.offset > offset
    (var / "decisions.jsonl").write_text("")
    assert client.get("/api/cases?status=all").json()["counts"]["all"] == 0


def test_unknown_case_is_404(client):
    assert client.get("/api/cases/d_nope").status_code == 404
    assert client.post("/api/cases/d_nope/action", json={"action": "fraud"}).status_code == 404


# ------------------------------------------------------------------ rule editor

def test_editor_refuses_conditions_it_cannot_check(client):
    bad = [{"id": "R003", "cells": {"amount": "drop table"}}, {"id": "R999", "cells": {}},
           {"id": "R003", "cells": {"country": "'US'"}}, {"id": "R003", "action": "explode"}]
    for edit in bad:
        assert client.post("/api/rules/backtest", json={"rules": [edit]}).status_code == 422, edit
    assert client.post("/api/rules/publish", json={"rules": [{"id": "R003", "cells": {"amount": ">= 10000"}}]}).status_code == 422


def test_backtest_matches_the_rules_engine(client):
    from dashboard.generator_tab import STATE
    from dashboard.rule_editor import RuleEdit, apply_edits, evaluate, frame_for, live_doc
    _, doc = live_doc()
    draft, _ = apply_edits(doc, [RuleEdit(id="R003", cells={"amount": ">= 800"}),
                                 RuleEdit(id="R004", cells={"acct_age": "< 365", "amount": ">= 300"}),
                                 RuleEdit(id="R001", cells={"country": "'GB', 'FR'"}, action="review")])
    tx = STATE.tx.sample(n=2500, random_state=np.random.RandomState(1))
    frame = frame_for(tx)
    for d in (doc, draft):
        fast = evaluate(d, frame)["fired"]
        engine = zen.ZenEngine().create_decision(json.dumps(d))
        for i, row in enumerate(tx.to_dict("records")):
            ev = PaymentEvent.model_validate(to_request(row))
            ctx = {"transaction": ev.model_dump(mode="json"), "derived": derived_features(ev),
                   "features": {k: 0 for k in REALTIME_FEATURES}}
            res = engine.evaluate(ctx)["result"]
            res = [res] if isinstance(res, dict) else (res or [])
            assert {h["rule_id"] for h in res} == {rid for rid, m in fast.items() if m[i]}, row["event_id"]


def test_backtest_reports_the_trade_off(client):
    r = client.post("/api/rules/backtest", json={"rules": [{"id": "R003", "cells": {"amount": ">= 1000"}}]}).json()
    cur, new, ch = r["current"], r["draft"], r["changed"]
    assert r["edits"] == [{"rule": "R003", "what": "Amount", "from": ">= 10000", "to": ">= 1000"}]
    assert new["flagged"] - cur["flagged"] == ch["newly_flagged"] - ch["no_longer_flagged"] > 0
    assert new["fraud_caught"] - cur["fraud_caught"] == ch["newly_flagged_fraud"] - ch["no_longer_flagged_fraud"]
    assert new["false_alarms"] + new["fraud_caught"] == new["flagged"]


def test_publish_goes_live_and_old_cases_keep_their_version(client):
    seed(client, legit=200)
    old_case = client.get("/api/cases?status=all").json()["cases"][0]["id"]
    custom = {"amount": 1500, "country": "US", "how": "online", "account_age_days": 900}
    assert client.post("/api/decision/check", json=custom).json()["decision"] == "allow"

    p = client.post("/api/rules/publish", json={"rules": [{"id": "R003", "cells": {"amount": ">=1000"}}],
                                                "note": "lower the limit"}).json()
    assert p["published"] and p["version"] == "v2"
    assert p["editor"]["history"][0]["changes"] == [{"rule": "R003", "what": "Amount", "from": ">= 10000", "to": ">= 1000"}]
    d = client.post("/api/decision/check", json=custom).json()
    assert d["decision"] == "review" and d["versions"]["ruleset"] == "v2"

    old = client.get(f"/api/cases/{old_case}").json()
    r003 = next(t for t in old["trace"] if t["id"] == "R003")
    assert old["ruleset"] == "v1" and r003["conditions"][0]["test"] == ">= 10000"

    # the typo demo must put back the running version (v2), not the repo's v1
    assert client.post("/api/decision/rules/try-broken", json={}).json()["still_running"] == "v2"
    assert client.post("/api/decision/check", json=custom).json()["decision"] == "review"

    r = client.post("/api/rules/restore", json={}).json()
    assert r["published"] and r["version"] == "v3"
    assert client.post("/api/decision/check", json=custom).json()["decision"] == "allow"
    assert client.post("/api/rules/restore", json={}).status_code == 422  # already the original


def test_a_rule_set_the_engine_refuses_is_rolled_back(client, var):
    from dashboard.rule_editor import live_doc, publish_doc
    engine = client.app.state.decision_app.state.rules
    manifest, doc = live_doc()
    broken = json.loads(json.dumps(doc))
    rows = next(n for n in broken["nodes"] if n["type"] == "decisionTableNode")["content"]["rules"]
    rows[0]["reason"] = '"NOT_A_REASON"'
    r = publish_doc(engine, broken, "bad", [])
    assert r["published"] is False and "NOT_A_REASON" in r["problem"] and r["still_running"] == "v1"
    assert live_doc() == (manifest, doc)
    assert not (var / "rule-history.jsonl").exists()


def test_published_version_survives_a_restart(var):
    with make_client(var) as c:
        c.post("/api/generator/run", json={"shoppers": 200, "days": 10, "lucky_number": 1})
        assert c.post("/api/rules/publish", json={"rules": [{"id": "R007", "mode": "active"}]}).json()["version"] == "v2"
    with make_client(var) as c:
        assert c.get("/api/rules/editor").json()["version"] == "v2"
        assert c.get("/decision-api/v1/rules").json()["version"] == "v2"
