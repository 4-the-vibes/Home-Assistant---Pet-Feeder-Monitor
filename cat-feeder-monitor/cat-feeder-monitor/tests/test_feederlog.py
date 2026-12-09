"""Standalone tests for feederlog.py (no Home Assistant required)."""

from __future__ import annotations

import os
import sys

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "custom_components",
    ),
)

import time

from cat_feeder_monitor import feederlog
from cat_feeder_monitor.feederlog import FeedingEvent, FeedingLog

# Anchor to real time so events stay inside the 90-day retention window.
BASE = time.time() - 86400 * 2


def make(ts_offset: float, source="schedule", portions=1, grams=8, note=None):
    return FeedingEvent(
        ts_utc=BASE + ts_offset,
        ts_local="2026-12-06 04:00:00",
        source=source,
        portions=portions,
        grams=grams,
        note=note,
    )


def test_empty_log():
    log = FeedingLog()
    assert log.total() == 0
    assert log.last_n(6) == []
    assert log.since_midnight(BASE - 100) == []
    assert log.since(BASE - 100) == []
    assert FeedingLog.grams_total([]) == 0


def test_add_and_ordering():
    log = FeedingLog()
    log.add(make(100))
    log.add(make(200))
    log.add(make(300))
    assert log.total() == 3
    assert [e.ts_utc for e in log.last_n(2)] == [BASE + 200, BASE + 300]
    assert log.last_n(6) == log.events


def test_since_midnight_boundary():
    log = FeedingLog()
    log.add(make(100))   # before midnight
    log.add(make(90_000))
    log.add(make(180_000))
    # midnight is BASE + 90_000 - 0: pick cutoff at BASE+90_000
    got = log.since_midnight(BASE + 90_000)
    assert [e.ts_utc for e in got] == [BASE + 90_000, BASE + 180_000]


def test_since_window():
    log = FeedingLog()
    log.add(make(0))
    log.add(make(1_000))
    log.add(make(2_000))
    got = log.since(BASE + 1_500)
    assert [e.ts_utc for e in got] == [BASE + 2_000]


def test_grams_total_ignores_missing():
    log = FeedingLog()
    log.add(make(0, grams=8))
    log.add(make(10, grams=None))
    log.add(make(20, portions=2, grams=16))
    assert log.grams_total(log.last_n(6)) == 24


def test_update_last_merges():
    log = FeedingLog()
    log.add(make(0, source=None, portions=None, grams=None))
    fresh = make(0, source="schedule", portions=1, grams=8)
    log.update_last(fresh)
    assert log.total() == 1
    e = log.events[-1]
    assert e.source == "schedule" and e.portions == 1 and e.grams == 8


def test_prune_by_age_and_size():
    now = time.time()
    log = FeedingLog()
    # old events beyond 90 days
    log.add(FeedingEvent(now - 100 * 86400, "old"))
    # recent events
    for i in range(10):
        log.add(FeedingEvent(now - i, "new"))
    log.prune(now)
    assert all(e.ts_utc >= now - 90 * 86400 for e in log.events)
    assert log.total() == 10

    # size cap
    log2 = FeedingLog([FeedingEvent(now, "x") for _ in range(6000)])
    log2.prune(now)
    assert log2.total() == 5000


def test_serialization_roundtrip():
    log = FeedingLog()
    log.add(make(5, source="manual", portions=2, grams=16, note="detected at startup; time approximate"))
    data = log.to_dict()
    log2 = FeedingLog.from_dict(data)
    assert log2.total() == 1
    e = log2.events[0]
    assert e.source == "manual" and e.portions == 2 and e.grams == 16
    assert e.note.startswith("detected at startup")
    assert FeedingLog.from_dict(None).total() == 0
    assert FeedingLog.from_dict({}).total() == 0
