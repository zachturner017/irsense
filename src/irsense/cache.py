"""Thread-safe LRU caches for the engine stages, and a stable hash for cache keys.

Every stage of :mod:`irsense.engine` is a pure function of the configuration values it reads, so
its result can be cached under a hash of exactly those values.  Cached values must never be
mutated by callers; :func:`freeze` marks their numpy arrays read-only to enforce that.
"""
from __future__ import annotations

import contextlib
import dataclasses as dc
import hashlib
import json
import threading
from collections import OrderedDict
from typing import Any, Callable

import numpy as np

_REGISTRY: dict[str, "StageCache"] = {}
_ENABLED = True


def _canonical(obj: Any):
    """Convert ``obj`` to JSON-able data with a single, order-independent spelling."""
    if dc.is_dataclass(obj) and not isinstance(obj, type):
        return {"__dc__": type(obj).__name__, **{f.name: _canonical(getattr(obj, f.name)) for f in dc.fields(obj)}}
    if isinstance(obj, dict):
        return {str(k): _canonical(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [_canonical(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return {"__nd__": str(obj.dtype), "shape": list(obj.shape), "v": [_canonical(v) for v in obj.ravel().tolist()]}
    if isinstance(obj, (np.floating, float)):
        return {"__f__": repr(float(obj))}           # repr round-trips exactly; nan/inf stay distinct
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (np.integer, int)):
        return int(obj)
    if obj is None or isinstance(obj, str):
        return obj
    raise TypeError(f"cannot hash value of type {type(obj).__name__}")


def stable_hash(obj: Any) -> str:
    """SHA-256 (hex, 32 chars) of the canonical JSON form of ``obj``: equal inputs, equal hashes."""
    data = json.dumps(_canonical(obj), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()[:32]


def freeze(obj: Any):
    """Mark every numpy array reachable through dataclass fields, dicts, lists and tuples read-only."""
    if isinstance(obj, np.ndarray):
        obj.setflags(write=False)
    elif dc.is_dataclass(obj) and not isinstance(obj, type):
        for f in dc.fields(obj):
            freeze(getattr(obj, f.name))
    elif isinstance(obj, dict):
        for v in obj.values():
            freeze(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            freeze(v)
    return obj


class StageCache:
    """Least-recently-used cache with hit/miss counters, safe to share between threads.

    Two threads asking for the same missing key may both compute it; the results are equal
    (stages are pure), so the second write is harmless.
    """

    def __init__(self, name: str, maxsize: int):
        self.name, self.maxsize = name, maxsize
        self._data: OrderedDict[str, Any] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0
        _REGISTRY[name] = self

    def peek(self, key: str):
        """Return the cached value or ``None`` without computing anything."""
        if not _ENABLED:
            return None
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                return self._data[key]
        return None

    def get(self, key: str, compute: Callable[[], Any]) -> tuple[Any, bool]:
        """Return ``(value, was_cached)``; compute, freeze and store the value on a miss."""
        if _ENABLED:
            with self._lock:
                if key in self._data:
                    self._data.move_to_end(key)
                    self.hits += 1
                    return self._data[key], True
        value = freeze(compute())
        if _ENABLED:
            with self._lock:
                self.misses += 1
                self._data[key] = value
                self._data.move_to_end(key)
                while len(self._data) > self.maxsize:
                    self._data.popitem(last=False)
        return value, False

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = self.misses = 0

    def __len__(self) -> int:
        return len(self._data)


def clear_all() -> None:
    for c in _REGISTRY.values():
        c.clear()


def stats() -> dict:
    return {n: dict(size=len(c), maxsize=c.maxsize, hits=c.hits, misses=c.misses) for n, c in _REGISTRY.items()}


@contextlib.contextmanager
def disabled():
    """Evaluate without reading or writing any stage cache (for equivalence tests and debugging)."""
    global _ENABLED
    prev, _ENABLED = _ENABLED, False
    try:
        yield
    finally:
        _ENABLED = prev
