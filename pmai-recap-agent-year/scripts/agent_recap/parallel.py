"""Run adapters in a process pool and merge exactly as one sequential pass.

An adapter with `parallel = True` splits its work into units (all copies of
one session, in canonical read order) with `plan()`, and parses one unit with
the pure `parse_unit()`. Workers parse units; the parent merges results in
plan order and drops every item whose key an earlier unit already claimed.
That is the same rule a single sequential pass applies, so the result does
not depend on the number of workers: `workers=1` runs the same merge path
in-process.

An optional cache directory keeps each unit's result, keyed by a hash of
this package's source code, the adapter and its parse settings, and every
file's path, size and modification time. A re-run parses only changed files,
and any change to the code starts a fresh cache, so a stale parse is never
reused. The cache holds numbers, opaque keys, provider message ids and folder
paths (never prompt text); delete it with the run's other temporary files.
"""

from __future__ import annotations

import hashlib
import multiprocessing as mp
import os
import pickle
from collections import Counter
from typing import Dict, Iterable, List, Optional

CACHE_VERSION = "2"
_CODE_HASH: Optional[str] = None

_ADAPTER = None   # set in the parent before forking; workers inherit it
_UNITS: List = []


def _parse(index: int):
    return _ADAPTER.parse_unit(_UNITS[index])


def code_version() -> str:
    """Hash of every Python source file of this package (adapters, core,
    text signals, this file): the cache key changes with the code."""
    global _CODE_HASH
    if _CODE_HASH is None:
        root = os.path.dirname(os.path.abspath(__file__))
        h = hashlib.blake2b(digest_size=16)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
            for name in sorted(filenames):
                if name.endswith(".py"):
                    path = os.path.join(dirpath, name)
                    h.update(os.path.relpath(path, root).encode("utf-8") + b"\0")
                    with open(path, "rb") as fh:
                        h.update(fh.read())
                    h.update(b"\0")
        _CODE_HASH = h.hexdigest()
    return _CODE_HASH


def _fingerprint(adapter) -> str:
    ctx = adapter.ctx
    parts = [
        adapter.name, CACHE_VERSION, code_version(),
        ctx.origin.header.pattern, "|".join(sorted(getattr(ctx, "spawn_patterns", []) or [])),
        "|".join(sorted(ctx.known_skills)), ctx.labeler.home,
    ]
    return hashlib.blake2b("\x1f".join(parts).encode("utf-8", "replace"), digest_size=16).hexdigest()


def _unit_cache_key(fingerprint: str, unit) -> Optional[str]:
    h = hashlib.blake2b(fingerprint.encode(), digest_size=20)
    for path, label in unit.items:
        try:
            st = os.stat(path)
        except OSError:
            return None
        h.update(f"{path}\x1f{label}\x1f{st.st_size}\x1f{st.st_mtime_ns}\x1e".encode("utf-8", "replace"))
    return h.hexdigest()


def _results(adapter, units, workers: int, cache_dir: Optional[str]) -> Iterable:
    """Yield unit results in plan order, from the cache or a worker."""
    global _ADAPTER, _UNITS
    fingerprint = _fingerprint(adapter) if cache_dir else None
    keys: List[Optional[str]] = []
    todo: List[int] = []
    cached: Dict[int, object] = {}
    for i, unit in enumerate(units):
        key = _unit_cache_key(fingerprint, unit) if cache_dir else None
        keys.append(key)
        path = os.path.join(cache_dir, key[:2], key + ".pkl") if key else None
        if path and os.path.exists(path):
            try:
                with open(path, "rb") as fh:
                    cached[i] = pickle.load(fh)
                continue
            except (OSError, pickle.PickleError, EOFError):
                pass
        todo.append(i)

    def store(i, result):
        if not keys[i]:
            return
        d = os.path.join(cache_dir, keys[i][:2])
        os.makedirs(d, mode=0o700, exist_ok=True)
        tmp = os.path.join(d, keys[i] + ".tmp")
        with open(tmp, "wb") as fh:
            pickle.dump(result, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, os.path.join(d, keys[i] + ".pkl"))

    if workers <= 1 or len(todo) < 2:
        fresh = ((i, adapter.parse_unit(units[i])) for i in todo)
    else:
        _ADAPTER, _UNITS = adapter, units
        ctx = mp.get_context("fork")
        pool = ctx.Pool(workers)
        fresh = zip(todo, pool.imap(_parse, todo, chunksize=4))
    try:
        pending = iter(fresh)
        next_fresh = None
        for i in range(len(units)):
            if i in cached:
                yield cached.pop(i)
                continue
            if next_fresh is None:
                next_fresh = next(pending)
            j, result = next_fresh
            next_fresh = None
            if cache_dir:
                store(j, result)
            yield result
    finally:
        if workers > 1 and len(todo) >= 2:
            pool.close()
            pool.join()
            _ADAPTER, _UNITS = None, []


def _keep(items, claimed: set, new_keys: list):
    out = []
    for it in items:
        k = getattr(it, "key", None)
        if k is not None:
            if k in claimed:
                continue
            new_keys.append(k)
        out.append(it)
    return out


def merge_result(acc, report, claimed: set, counters: Counter, result) -> None:
    """Merge one unit result: drop items an earlier unit claimed, then add."""
    report.files += result.files
    report.unreadable += result.unreadable
    counters.update(result.counters)
    for batch in result.batches:
        new_keys: list = []
        # skills and spawns ride on a message or tool call: they go when an
        # earlier unit already claimed that carrier, before this batch's own
        # keys are added
        batch.skills = [s for s in batch.skills if s.key is None or s.key not in claimed]
        batch.spawns = [s for s in batch.spawns if s.key is None or s.key not in claimed]
        batch.texts = [x for x in batch.texts if x[2] is None or x[2] not in claimed]
        batch.turns = _keep(batch.turns, claimed, new_keys)
        batch.prompts = _keep(batch.prompts, claimed, new_keys)
        new_keys += [s.key for s in batch.skills if s.key] + [s.key for s in batch.spawns if s.key]
        claimed.update(new_keys)
        before = len(acc.sessions)
        acc.add(batch)
        if len(acc.sessions) > before:
            report.sessions += 1
            s = acc.sessions[-1]
            report.saw(s.start)
            report.saw(s.end)


def run_adapter(adapter, acc, workers: int = 1, cache_dir: Optional[str] = None):
    """Plan, parse (in a pool when workers > 1) and merge in plan order."""
    report = adapter.new_report()
    units = adapter.plan()
    if not units:
        adapter.finish(report, Counter())
        return report
    claimed: set = set()
    counters: Counter = Counter()
    for result in _results(adapter, units, workers, cache_dir):
        merge_result(acc, report, claimed, counters, result)
    adapter.finish(report, counters)
    if report.status == "not_found" and report.sessions:
        report.status = "ok"
    return report
