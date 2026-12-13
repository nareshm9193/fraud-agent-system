"""Decision log (component 9, W2 version): append-only, asynchronous, never blocks the response.

Every record is one JSON line. Four record types share the log, all keyed by decision_id:
  decision  - what came in, features (+ which were missing), rule hits, score, decision, versions
  outcome   - what happened to the payment afterwards (succeeded / failed / refunded / charged back)
  label     - feedback for training (fraud / legit, and who said so, with an optional note)
  case      - analyst work on a case that isn't a label (escalate, note)
Records are never edited; later facts are new records. W3 moves the sink to PostgreSQL
(hot, 30 days) + Parquet (cold) behind the same interface.

Durability: the request path does a non-blocking put onto a bounded in-memory queue; a
background writer batches, appends and fsyncs. If the queue is full the record goes to a
synchronous spill file instead of being dropped, and the spill counter is exposed on /readyz.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

import orjson

log = logging.getLogger("decision_api.decision_log")


class DecisionLog:
    def __init__(self, path: Path, queue_size: int = 10000, batch_size: int = 500) -> None:
        self.path = Path(path)
        self.spill_path = self.path.with_suffix(".spill.jsonl")
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=queue_size)
        self.batch_size = batch_size
        self.written = 0
        self.spilled = 0
        self.write_errors = 0
        self.last_error: str | None = None
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._task = asyncio.create_task(self._run(), name="decision-log-writer")

    async def stop(self) -> None:
        """Drain everything queued, then stop. Called on shutdown."""
        await self.queue.join()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def submit(self, record: dict[str, Any]) -> None:
        record.setdefault("logged_at", time.time())
        try:
            self.queue.put_nowait(record)
        except asyncio.QueueFull:
            self._spill(record)

    async def flush(self) -> None:
        await self.queue.join()

    def _spill(self, record: dict[str, Any]) -> None:
        self.spilled += 1
        with open(self.spill_path, "ab") as f:
            f.write(_dumps(record) + b"\n")

    async def _run(self) -> None:
        while True:
            first = await self.queue.get()
            batch = [first]
            while len(batch) < self.batch_size and not self.queue.empty():
                batch.append(self.queue.get_nowait())
            try:
                await asyncio.to_thread(self._append, batch)
                self.written += len(batch)
            except Exception as exc:  # noqa: BLE001 - the writer must outlive any bad batch
                self.write_errors += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.exception("decision log write failed; spilling %d records", len(batch))
                for rec in batch:
                    try:
                        self._spill(rec)
                    except Exception:  # noqa: BLE001
                        log.exception("spill failed; record lost: %s", rec.get("decision_id"))
            finally:
                for _ in batch:
                    self.queue.task_done()

    def _append(self, batch: list[dict[str, Any]]) -> None:
        with open(self.path, "ab") as f:
            f.write(b"".join(_dumps(r) + b"\n" for r in batch))
            f.flush()
            os.fsync(f.fileno())

    def status(self) -> dict[str, Any]:
        return {"path": str(self.path), "queued": self.queue.qsize(), "written": self.written,
                "spilled": self.spilled, "write_errors": self.write_errors, "last_error": self.last_error}


def _dumps(record: dict[str, Any]) -> bytes:
    # numpy scalars (e.g. from a feature provider) and anything else unexpected still serialise.
    return orjson.dumps(record, default=str, option=orjson.OPT_NON_STR_KEYS | orjson.OPT_SERIALIZE_NUMPY)
