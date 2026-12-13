"""Write datasets (Parquet / CSV + manifest) and turn rows into Decision API requests."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterator

import pandas as pd

from fraudgen import __version__
from fraudgen.events import REQUEST_FIELDS
from fraudgen.generator import Dataset

SCHEMA_VERSION = "payment_event.v1"


def write_dataset(ds: Dataset, out_dir: str | Path, fmt: str = "parquet") -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, df in (("transactions", ds.transactions), ("accounts", ds.accounts)):
        path = out / f"{name}.{fmt}"
        if fmt == "parquet":
            df.to_parquet(path, index=False)
        elif fmt == "csv":
            df.to_csv(path, index=False)
        else:
            raise ValueError(f"unsupported format {fmt!r}")
        files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "generator": "fraudgen",
        "generator_version": __version__,
        "schema_version": SCHEMA_VERSION,
        "config": ds.config.to_dict(),
        "summary": ds.summary,
        "files": files,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def read_transactions(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if path.is_dir():
        path = next(p for p in (path / "transactions.parquet", path / "transactions.csv") if p.exists())
    if path.suffix == ".csv":
        return pd.read_csv(path, parse_dates=["event_time", "account_created_at"], dtype={"mcc": "string"})
    return pd.read_parquet(path)


def _iso(ts: Any) -> str | None:
    if ts is None or (isinstance(ts, float) and math.isnan(ts)) or ts is pd.NaT:
        return None
    return pd.Timestamp(ts).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def to_request(row: dict[str, Any]) -> dict[str, Any]:
    """Strip labels: only what a real connector would send to the Decision API."""
    req: dict[str, Any] = {}
    for f in REQUEST_FIELDS:
        v = row.get(f)
        if f in ("event_time", "account_created_at"):
            v = _iso(v)
        elif v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NA:
            v = None
        elif f == "amount":
            v = float(v)
        else:
            v = str(v)
        req[f] = v
    return req


def iter_requests(df: pd.DataFrame) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    """Yields (request, labels) pairs in time order."""
    for row in df.sort_values("event_time", kind="mergesort").to_dict("records"):
        labels = {"is_fraud": bool(row["is_fraud"]), "fraud_pattern": row.get("fraud_pattern"), "auth_result": row.get("auth_result")}
        yield to_request(row), labels
