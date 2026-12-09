"""Cat Feeder Monitor sensor platform.

Tracks feeding events for the Aqara C1 smart pet feeder as reported by
Zigbee2MQTT and exposes:

* sensor.cat_feeder_last_feeds   - the last 6 feedings (state = most recent)
* sensor.cat_feeder_feeds_today  - feedings since local midnight
* sensor.cat_feeder_feeds_24h    - feedings in the rolling 24 h window
* sensor.cat_feeder_grams_today  - grams dispensed since local midnight
* sensor.cat_feeder_grams_24h    - grams dispensed in the rolling 24 h window
* sensor.cat_feeder_total_feeds  - lifetime total (since the log was created)

How feedings are detected
-------------------------
Each feeding makes the device publish a state update on Zigbee2MQTT, which
shows up in Home Assistant as a state change on one or more of these
entities (names may differ; discovery matches by fragment):

* ``..._feeding_source``   - schedule / manual / remote
* ``..._feeding_size``     - number of portions in the feeding
* ``..._portions_per_day`` - per-day portion counter
* ``..._weight_per_day``   - per-day gram counter

A state change is counted as a feeding when the source or size changed, or
when a counter went UP. A counter reset (back to 0, at midnight) is not a
feeding. Consecutive feedings with identical source and size are still
counted because the per-day counters increment for every feeding. Events
within ``debounce_seconds`` of each other are merged into one feeding.

The event log is persisted to ``.storage/cat_feeder_monitor`` and survives
reboots. A feeding that happens while Home Assistant is down is recorded as
a single best-effort event at the next startup (with an approximate time).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, Optional

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EVENT_STATE_CHANGED,
    STATE_UNKNOWN,
    STATE_UNAVAILABLE,
    UnitOfMass,
)
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import storage as store_helper
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers import event as event_helper
from homeassistant.util import dt as dt_util

from . import feederlog
from .const import (
    CONF_DEBOUNCE,
    CONF_DEVICE,
    CONF_TIME_ZONE,
    DEFAULT_DEBOUNCE,
    DEVICE_ID,
    DEVICE_NAME,
    DOMAIN,
    MANUFACTURER,
    MARK_PORTIONS,
    MARK_PORTION_WEIGHT,
    MARK_SIZE,
    MARK_SOURCE,
    MARK_WEIGHT_DAY,
    MODEL,
    SOURCE_VALUES,
    STATE_NONE,
    STORE_KEY,
    STORE_VERSION,
)

_LOGGER = logging.getLogger(__name__)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _to_int(value: Any) -> Optional[int]:
    try:
        if value is None or value in (STATE_UNKNOWN, STATE_UNAVAILABLE, STATE_NONE):
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


class FeederMonitor:
    """Owns the event log, detection state and persistence."""

    def __init__(
        self,
        hass: HomeAssistant,
        entities: dict[str, str],
        stored: Optional[dict],
        time_zone: str,
        debounce_seconds: float,
    ) -> None:
        self.hass = hass
        self.entities = entities  # source/size/portions/weight/portion_weight
        self.tz = dt_util.get_time_zone(time_zone)
        self.debounce = debounce_seconds
        self._remove_listener: Optional[object] = None
        self.store = store_helper.Store(hass, STORE_VERSION, STORE_KEY)
        stored = stored or {}
        self.log = feederlog.FeedingLog.from_dict(stored)
        self.snapshot: dict[str, str] = dict(stored.get("snapshot", {}))
        self.last_event_ts: Optional[float] = (
            self.log.events[-1].ts_utc if self.log.events else None
        )
        self.sensors: list[BaseFeederSensor] = []
        self._lock = asyncio.Lock()
        self._dirty = False

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def current(self, key: str) -> Optional[str]:
        entity_id = self.entities.get(key)
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        return state.state if state else None

    def _now_local(self) -> datetime:
        return dt_util.now(self.tz)

    def _portion_weight_g(self) -> Optional[int]:
        return _to_int(self.current("portion_weight"))

    def _event_from_current(self, now: float, note: Optional[str] = None) -> feederlog.FeedingEvent:
        local = self._now_local()
        source = self.current("source")
        source = None if source in (STATE_UNKNOWN, STATE_UNAVAILABLE, STATE_NONE) else source
        portions = _to_int(self.current("size"))
        weight = self._portion_weight_g()
        grams = portions * weight if portions is not None and weight is not None else None
        return feederlog.FeedingEvent(
            ts_utc=now,
            ts_local=local.strftime("%Y-%m-%d %H:%M:%S"),
            source=source,
            portions=portions,
            grams=grams,
            note=note,
        )

    def _take_snapshot(self) -> None:
        for key in ("source", "size", "portions", "weight"):
            value = self.current(key)
            if value is not None:
                self.snapshot[key] = value

    def _snapshot_diff(self, key: str) -> tuple[Optional[int], Optional[int]]:
        """Return (old, new) parsed values for a counter key vs the snapshot."""
        old = _to_int(self.snapshot.get(key))
        new = _to_int(self.current(key))
        return old, new

    async def record_feeding(self, event: feederlog.FeedingEvent) -> None:
        async with self._lock:
            self.log.add(event, now_utc=event.ts_utc)
            self._take_snapshot()
            self._dirty = True
            await self._save()

    async def _save(self) -> None:
        if not self._dirty:
            return
        payload = self.log.to_dict()
        payload["snapshot"] = self.snapshot
        await self.store.async_save(payload)
        self._dirty = False

    # ------------------------------------------------------------------
    # detection
    # ------------------------------------------------------------------
    def _classify_change(
        self, entity_id: str, old_state: Optional[str], new_state: Optional[str]
    ) -> str:
        """Classify a state change: 'feeding', 'reset' or 'ignore'."""
        which = self._entity_role(entity_id)
        if which is None:
            return "ignore"
        if old_state is None:
            return "ignore"  # first sight of an entity, not a change

        if which in ("source", "size"):
            return "feeding" if new_state != old_state else "ignore"

        old = _to_int(old_state)
        new = _to_int(new_state)
        if old is None or new is None:
            return "ignore"
        if new > old:
            return "feeding"
        if new < old:
            return "reset"  # per-day counter rolled over (midnight), not a feeding
        return "ignore"

    def _entity_role(self, entity_id: str) -> Optional[str]:
        for role, eid in self.entities.items():
            if eid and eid == entity_id:
                return role
        return None

    def _merge_window_open(self, now: float) -> bool:
        return (
            self.last_event_ts is not None
            and (now - self.last_event_ts) <= self.debounce
        )

    async def on_state_change(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        if entity_id is None or self._entity_role(entity_id) is None:
            return
        old_state_obj = event.data.get("old_state")
        new_state_obj = event.data.get("new_state")
        old_state = old_state_obj.state if old_state_obj else None
        new_state = new_state_obj.state if new_state_obj else None

        verdict = self._classify_change(entity_id, old_state, new_state)
        if verdict != "feeding":
            # Keep the snapshot in sync for whatever changed.
            self._take_snapshot()
            if verdict == "reset":
                _LOGGER.debug("Feeder counter reset (day rollover)")
            return

        now = time.time()
        if self._merge_window_open(now):
            # Same physical feeding, additional report (e.g. counter frame
            # after the feeding-report frame). Merge into the last event.
            async with self._lock:
                fresh = self._event_from_current(now)
                if self.log.events:
                    prev = self.log.events[-1]
                    merged = feederlog.FeedingEvent(
                        ts_utc=prev.ts_utc,
                        ts_local=prev.ts_local,
                        source=fresh.source or prev.source,
                        portions=fresh.portions or prev.portions,
                        grams=fresh.grams or prev.grams,
                        note=prev.note,
                    )
                    self.log.update_last(merged)
                    self._take_snapshot()
                    self._dirty = True
                    await self._save()
            _LOGGER.debug("Merged feeding report (debounce window)")
        else:
            await self.record_feeding(self._event_from_current(now))
            self.last_event_ts = now
            _LOGGER.info("Feeding recorded at %s", self.log.events[-1].ts_local)

        self.hass.add_job(self.notify_sensors)

    def notify_sensors(self) -> None:
        for sensor in self.sensors:
            sensor.schedule_update_ha_state()

    # ------------------------------------------------------------------
    # listener lifecycle
    # ------------------------------------------------------------------
    def start_listening(self) -> None:
        """Subscribe to state changes (idempotent)."""
        if self._remove_listener is None:
            self._remove_listener = self.hass.bus.async_listen(
                EVENT_STATE_CHANGED, self.on_state_change
            )

    @callback
    def stop_listening(self) -> None:
        """Unsubscribe from state changes (idempotent)."""
        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None

    # ------------------------------------------------------------------
    # derived values for the sensors
    # ------------------------------------------------------------------
    def midnight_epoch(self) -> float:
        local = self._now_local()
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        return midnight.timestamp()

    def feeds_today(self) -> list[feederlog.FeedingEvent]:
        return self.log.since_midnight(self.midnight_epoch())

    def feeds_24h(self) -> list[feederlog.FeedingEvent]:
        return self.log.since(time.time() - 86400)

    async def startup_recovery(self) -> None:
        """Detect feedings that happened while Home Assistant was down."""
        if not self.snapshot:
            # First run: nothing to compare against.
            self._take_snapshot()
            self._dirty = True
            await self._save()
            return

        src_old, src_new = self.snapshot.get("source"), self.current("source")
        size_old, size_new = self.snapshot.get("size"), self.current("size")
        p_old, p_new = self._snapshot_diff("portions")
        w_old, w_new = self._snapshot_diff("weight")

        source_changed = src_old is not None and src_new not in (
            None,
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
            STATE_NONE,
        ) and src_old != src_new
        size_changed = size_old is not None and size_new not in (
            None,
            STATE_UNKNOWN,
            STATE_UNAVAILABLE,
            STATE_NONE,
        ) and _to_int(size_old) != _to_int(size_new)
        counter_up = (
            (p_old is not None and p_new is not None and p_new > p_old)
            or (w_old is not None and w_new is not None and w_new > w_old)
        )

        if source_changed or size_changed or counter_up:
            now = time.time()
            if not self._merge_window_open(now):
                event = self._event_from_current(
                    now, note="detected at startup; time approximate"
                )
                await self.record_feeding(event)
                self.last_event_ts = now
                _LOGGER.warning(
                    "Feeder state changed while Home Assistant was down; "
                    "recorded one feeding with an approximate time."
                )
        self._take_snapshot()
        self._dirty = True
        await self._save()


# ----------------------------------------------------------------------
# sensors
# ----------------------------------------------------------------------
class BaseFeederSensor(Entity):
    """Base class shared by all Cat Feeder Monitor sensors."""

    _attr_should_poll = False
    _attr_has_entity_name = False

    def __init__(self, monitor: FeederMonitor, device_info: DeviceInfo) -> None:
        self._monitor = monitor
        self._attr_device_info = device_info
        monitor.sensors.append(self)

    @property
    def state(self) -> str:  # pragma: no cover - overridden
        raise NotImplementedError


class LastFeedsSensor(BaseFeederSensor):
    """The six most recent feedings; state is the most recent local time."""

    _attr_name = "Cat Feeder Last Feeds"
    _attr_unique_id = "cat_feeder_last_feeds"

    @property
    def state(self) -> str:
        events = self._monitor.log.last_n(6)
        if not events:
            return STATE_NONE
        return events[-1].ts_local

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        events = self._monitor.log.last_n(6)
        return {
            "last_feeds": [
                {
                    "time": e.ts_local,
                    "source": e.source,
                    "portions": e.portions,
                    "grams": e.grams,
                    "note": e.note,
                }
                for e in events
            ],
            "count": len(events),
            "total": self._monitor.log.total(),
        }


class FeedsTodaySensor(BaseFeederSensor):
    """Number of feedings since local midnight."""

    _attr_name = "Cat Feeder Feeds Today"
    _attr_unique_id = "cat_feeder_feeds_today"

    @property
    def state(self) -> str:
        return str(len(self._monitor.feeds_today()))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        local = self._monitor._now_local()
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
        return {"since": midnight.strftime("%Y-%m-%d %H:%M:%S"), "timezone": str(self._monitor.tz)}


class Feeds24hSensor(BaseFeederSensor):
    """Number of feedings in the last 24 hours."""

    _attr_name = "Cat Feeder Feeds 24h"
    _attr_unique_id = "cat_feeder_feeds_24h"

    @property
    def state(self) -> str:
        return str(len(self._monitor.feeds_24h()))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        start = dt_util.utcnow() - timedelta(hours=24)
        return {"window_start": start.strftime("%Y-%m-%dT%H:%M:%SZ")}


class GramsTodaySensor(BaseFeederSensor):
    """Grams dispensed since local midnight."""

    _attr_name = "Cat Feeder Grams Today"
    _attr_unique_id = "cat_feeder_grams_today"
    _attr_native_unit_of_measurement = UnitOfMass.GRAMS

    @property
    def state(self) -> str:
        return str(feederlog.FeedingLog.grams_total(self._monitor.feeds_today()))


class Grams24hSensor(BaseFeederSensor):
    """Grams dispensed in the last 24 hours."""

    _attr_name = "Cat Feeder Grams 24h"
    _attr_unique_id = "cat_feeder_grams_24h"
    _attr_native_unit_of_measurement = UnitOfMass.GRAMS

    @property
    def state(self) -> str:
        return str(feederlog.FeedingLog.grams_total(self._monitor.feeds_24h()))


class TotalFeedsSensor(BaseFeederSensor):
    """Lifetime total of feedings in the stored log."""

    _attr_name = "Cat Feeder Total Feeds"
    _attr_unique_id = "cat_feeder_total_feeds"
    _attr_state_class = "total"

    @property
    def state(self) -> str:
        return str(self._monitor.log.total())


# ----------------------------------------------------------------------
# discovery + setup
# ----------------------------------------------------------------------
def _discover_entities(hass: HomeAssistant, hint: Optional[str]) -> Optional[dict[str, str]]:
    """Find the Z2M feeder entities.

    Returns a dict with keys source/size/portions/weight/portion_weight
    (values are entity ids; absent keys mean "not found").
    """
    states = hass.states.async_all()

    candidates: dict[str, Any] = {}
    if hint:
        hint_slug = _slug(hint)
        hint_lower = hint.lower()
        for st in states:
            name = st.attributes.get("friendly_name", "")
            if st.entity_id.split(".")[1].startswith(hint_slug) or (
                name and hint_lower in name.lower()
            ):
                candidates[st.entity_id] = st

    if not candidates:
        # Auto-detect: locate a feeding_source sensor first.
        for st in states:
            if (
                st.domain == "sensor"
                and st.state in SOURCE_VALUES
                and MARK_SOURCE in st.entity_id
            ):
                prefix = st.entity_id.split(".")[1]
                prefix = prefix[: -len(MARK_SOURCE)].rstrip("_")
                for s in states:
                    if s.entity_id.split(".")[1].startswith(prefix):
                        candidates[s.entity_id] = s
                break

    if not candidates:
        return None

    result: dict[str, str] = {}
    for st in candidates.values():
        local = st.entity_id.split(".")[1]
        if st.domain == "sensor":
            if st.state in SOURCE_VALUES and "source" not in result:
                result["source"] = st.entity_id
            if local.endswith(MARK_SIZE) and "size" not in result:
                result["size"] = st.entity_id
            if MARK_PORTIONS in local and "portions" not in result:
                result["portions"] = st.entity_id
            if MARK_WEIGHT_DAY in local and "weight" not in result:
                result["weight"] = st.entity_id
        elif st.domain == "number" and local.endswith(MARK_PORTION_WEIGHT):
            result["portion_weight"] = st.entity_id

    if "source" not in result:
        _LOGGER.error(
            "Could not find a feeding_source entity for the cat feeder. "
            "Set 'device' in the cat_feeder_monitor platform config to the "
            "Z2M friendly name (e.g. 'Aqara C1 Pet Feeder')."
        )
        return None
    _LOGGER.info("Discovered cat feeder entities: %s", result)
    return result


async def async_setup_platform(
    hass: HomeAssistant,
    config: dict,
    async_add_entities: AddEntitiesCallback,
    discovery_info: Any = None,
) -> None:
    """Deprecated: the YAML platform setup is no longer supported.

    The integration is configured from the UI (Settings → Devices &
    Services → Add Integration → Cat Feeder Monitor).
    """
    _LOGGER.error(
        "YAML setup of cat_feeder_monitor (a 'sensor: - platform: "
        "cat_feeder_monitor' block) is no longer supported. Remove it from "
        "configuration.yaml and add 'Cat Feeder Monitor' via Settings → "
        "Devices & Services → Add Integration."
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Cat Feeder Monitor sensors from a config entry."""
    device_hint = (entry.data.get(CONF_DEVICE) or "").strip() or None
    time_zone = entry.options.get(CONF_TIME_ZONE) or hass.config.time_zone or "UTC"
    debounce = float(entry.options.get(CONF_DEBOUNCE, DEFAULT_DEBOUNCE))

    stored = await store_helper.Store(hass, STORE_VERSION, STORE_KEY).async_load()

    entities = _discover_entities(hass, device_hint)
    if entities is None:
        _LOGGER.error(
            "Could not find the Aqara C1 feeder entities from Zigbee2MQTT. "
            "Make sure the feeder is paired to Zigbee2MQTT and add the "
            "integration again once it is."
        )
        return

    monitor = FeederMonitor(
        hass=hass,
        entities=entities,
        stored=stored,
        time_zone=time_zone,
        debounce_seconds=debounce,
    )
    hass.data[DOMAIN][entry.entry_id] = monitor

    await monitor.startup_recovery()

    device_info = DeviceInfo(
        identifiers={(DOMAIN, DEVICE_ID)},
        name=DEVICE_NAME,
        manufacturer=MANUFACTURER,
        model=MODEL,
    )
    sensors = [
        LastFeedsSensor(monitor, device_info),
        FeedsTodaySensor(monitor, device_info),
        Feeds24hSensor(monitor, device_info),
        GramsTodaySensor(monitor, device_info),
        Grams24hSensor(monitor, device_info),
        TotalFeedsSensor(monitor, device_info),
    ]
    monitor.sensors = sensors

    monitor.start_listening()
    entry.async_on_unload(monitor.stop_listening)

    def _periodic_refresh(_now: datetime) -> None:
        # Keeps the "today"/"24h" windows correct across midnight and
        # across quiet periods without feedings.
        for sensor in monitor.sensors:
            sensor.schedule_update_ha_state()

    entry.async_on_unload(
        event_helper.async_track_time_interval(hass, _periodic_refresh, timedelta(minutes=5))
    )

    async_add_entities(sensors)
    _LOGGER.info("Cat Feeder Monitor sensors added for entry %s", entry.entry_id)
