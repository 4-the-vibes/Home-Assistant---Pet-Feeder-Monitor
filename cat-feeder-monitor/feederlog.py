"""Pure event-log logic for the cat feeder monitor.

This module has no Home Assistant imports so it can be unit tested
standalone with the plain Python standard library.

An event is one feeding (one dispense). The feeder may dispense several
portions in a single feeding; that is still one event. The portions and
grams fields are informational.

Times are stored canonically as UTC epoch seconds (``ts_utc``) plus a
pre-formatted local wall-clock string (``ts_local``) for display. All
window queries compare on ``ts_utc`` so they are immune to timezone
changes after the fact.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, asdict
from typing import Optional

from .const import MAX_AGE_DAYS, MAX_EVENTS


@dataclass
class FeedingEvent:
    """A single feeding event."""

    ts_utc: float
    ts_local: str
    source: Optional[str] = None
    portions: Optional[int] = None
    grams: Optional[int] = None
    note: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "FeedingEvent":
        return FeedingEvent(
            ts_utc=float(data.get("ts_utc", 0.0)),
            ts_local=str(data.get("ts_local", "")),
            source=data.get("source"),
            portions=data.get("portions"),
            grams=data.get("grams"),
            note=data.get("note"),
        )


class FeedingLog:
    """An append-only, pruned log of feeding events."""

    def __init__(self, events: Optional[list[FeedingEvent]] = None) -> None:
        self.events: list[FeedingEvent] = list(events or [])

    # ------------------------------------------------------------------
    # mutations
    # ------------------------------------------------------------------
    def add(self, event: FeedingEvent, now_utc: Optional[float] = None) -> None:
        """Append an event and prune the log."""
        self.events.append(event)
        self.prune(now_utc)

    def prune(self, now_utc: Optional[float] = None) -> None:
        now_utc = now_utc if now_utc is not None else time.time()
        cutoff = now_utc - MAX_AGE_DAYS * 86400
        self.events = [e for e in self.events if e.ts_utc >= cutoff]
        if len(self.events) > MAX_EVENTS:
            self.events = self.events[-MAX_EVENTS:]

    def update_last(self, event: FeedingEvent) -> None:
        """Replace the last event in place (used to merge a debounce burst)."""
        if self.events:
            self.events[-1] = event

    # ------------------------------------------------------------------
    # queries
    # ------------------------------------------------------------------
    def last_n(self, n: int) -> list[FeedingEvent]:
        if not self.events:
            return []
        return self.events[-n:] if n >= 0 else []

    def total(self) -> int:
        return len(self.events)

    def since_midnight(self, midnight_utc: float) -> list[FeedingEvent]:
        """Events at or after the given midnight (epoch seconds, UTC)."""
        return [e for e in self.events if e.ts_utc >= midnight_utc]

    def since(self, cutoff_utc: float) -> list[FeedingEvent]:
        """Events at or after the given cutoff (epoch seconds, UTC)."""
        return [e for e in self.events if e.ts_utc >= cutoff_utc]

    @staticmethod
    def grams_total(events: list[FeedingEvent]) -> int:
        return sum(e.grams or 0 for e in events)

    # ------------------------------------------------------------------
    # serialization
    # ------------------------------------------------------------------
    def to_dict(self) -> dict:
        return {"events": [e.to_dict() for e in self.events]}

    @staticmethod
    def from_dict(data: Optional[dict]) -> "FeedingLog":
        raw = (data or {}).get("events", [])
        return FeedingLog([FeedingEvent.from_dict(d) for d in raw])
