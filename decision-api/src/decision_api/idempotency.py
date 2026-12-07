"""Idempotency by event_id: a retried event gets the original decision, never a second score.

W2: in-process LRU (one replica). W3: Valkey SET NX with TTL so it holds across replicas.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from typing import Any


class IdempotencyConflict(Exception):
    pass


class IdempotencyCache:
    def __init__(self, max_size: int) -> None:
        self.max_size = max_size
        self._data: OrderedDict[str, tuple[str, Any]] = OrderedDict()

    @staticmethod
    def fingerprint(body: bytes) -> str:
        return hashlib.sha256(body).hexdigest()

    def get(self, event_id: str, fingerprint: str) -> Any | None:
        item = self._data.get(event_id)
        if item is None:
            return None
        if item[0] != fingerprint:
            raise IdempotencyConflict(event_id)
        self._data.move_to_end(event_id)
        return item[1]

    def put(self, event_id: str, fingerprint: str, response: Any) -> None:
        self._data[event_id] = (fingerprint, response)
        self._data.move_to_end(event_id)
        while len(self._data) > self.max_size:
            self._data.popitem(last=False)
