import json

from fraudgen.cli import main
from conftest import ROOT


def test_generate_then_replay(tmp_path, capsys):
    out = tmp_path / "ds"
    assert main(["generate", "--config", str(ROOT / "configs/tiny.yaml"), "--out", str(out)]) == 0
    assert {p.name for p in out.iterdir()} == {"transactions.parquet", "accounts.parquet", "manifest.json"}
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["schema_version"] == "payment_event.v1"
    capsys.readouterr()

    assert main(["replay", str(out), "--limit", "5"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 5
    assert all("is_fraud" not in json.loads(line) for line in lines)


def test_csv_output_round_trips(tmp_path, capsys):
    out = tmp_path / "csv"
    assert main(["generate", "--config", str(ROOT / "configs/tiny.yaml"), "--format", "csv", "--out", str(out)]) == 0
    capsys.readouterr()
    assert main(["replay", str(out), "--limit", "3", "--only-fraud", "--with-labels"]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert all(r["_labels"]["is_fraud"] for r in rows)
    assert all(r["mcc"] is None or len(r["mcc"]) == 4 for r in rows)


def test_patterns_subset(tmp_path, capsys):
    out = tmp_path / "ct"
    assert main(["generate", "--config", str(ROOT / "configs/tiny.yaml"), "--patterns", "card_testing", "--out", str(out)]) == 0
    summary = json.loads((out / "manifest.json").read_text())["summary"]
    assert set(summary["by_pattern"]) == {"card_testing"}
