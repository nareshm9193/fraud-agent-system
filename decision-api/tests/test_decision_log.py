"""Client question: do we keep logs after decisions (status, success / fail, model feedback)?"""

import json

from conftest import event


def read_log(tmp_path):
    return [json.loads(line) for line in (tmp_path / "log" / "decisions.jsonl").read_text().splitlines()]


def test_decision_outcome_and_label_are_all_logged(make_client, tmp_path):
    c = make_client()
    d = c.post("/v1/decisions", json=event(event_id="evt_log", amount=12000)).json()
    assert c.post(f"/v1/decisions/{d['decision_id']}/outcome", json={"status": "charged_back"}).status_code == 202
    assert c.post("/v1/feedback", json={"decision_id": d["decision_id"], "label": "fraud", "source": "analyst"}).status_code == 202
    c.__exit__(None, None, None)  # shutdown drains the queue

    records = read_log(tmp_path)
    assert [r["type"] for r in records] == ["decision", "outcome", "label"]
    assert {r["decision_id"] for r in records} == {d["decision_id"]}
    dec = records[0]
    assert dec["decision"] == "review"
    assert dec["versions"]["ruleset"] == "v1"
    assert dec["request"]["event_id"] == "evt_log"
    assert dec["rule_hits"][0]["rule_id"] == "R003"
    assert records[1]["status"] == "charged_back"
    assert records[2]["label"] == "fraud" and records[2]["source"] == "analyst"


def test_full_queue_spills_instead_of_dropping(make_client, tmp_path):
    c = make_client(log_queue_size=1)
    log = c.app.state.decision_log
    for i in range(50):
        log.submit({"type": "decision", "decision_id": f"d_{i}"})
    c.__exit__(None, None, None)
    written = read_log(tmp_path)
    spilled = [json.loads(x) for x in (tmp_path / "log" / "decisions.spill.jsonl").read_text().splitlines()]
    assert len(written) + len(spilled) == 50
    assert log.spilled == len(spilled) > 0


def test_feedback_validation(client):
    assert client.post("/v1/feedback", json={"decision_id": "d_x", "label": "maybe", "source": "analyst"}).status_code == 422
