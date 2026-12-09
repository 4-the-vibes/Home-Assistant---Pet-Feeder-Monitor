"""Integration tests: config flow + entry setup against a real HA core.

Requires: pip install homeassistant pytest pytest-asyncio
Run from the repo root:  python -m pytest tests/test_ha_integration.py -v
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "custom_components"))

from cat_feeder_monitor.const import DOMAIN  # noqa: E402

TIME_ZONE = "America/Regina"  # UTC-6, no DST
DEVICE_HINT = "Aqara C1 Pet Feeder"

SRC = "sensor.aqara_c1_pet_feeder_feeding_source"
SIZE = "sensor.aqara_c1_pet_feeder_feeding_size"
PORTIONS = "sensor.aqara_c1_pet_feeder_portions_per_day"
WEIGHT_DAY = "sensor.aqara_c1_pet_feeder_weight_per_day"
PORTION_W = "number.aqara_c1_pet_feeder_portion_weight"
MODE = "select.aqara_c1_pet_feeder_mode"
SCHEDULE = "sensor.aqara_c1_pet_feeder_schedule"

MONITOR_ENTITIES = (
    "sensor.cat_feeder_last_feeds",
    "sensor.cat_feeder_feeds_today",
    "sensor.cat_feeder_feeds_24h",
    "sensor.cat_feeder_grams_today",
    "sensor.cat_feeder_grams_24h",
    "sensor.cat_feeder_total_feeds",
)

DEBOUNCE = 0.5


@pytest.fixture()
async def hass(tmp_path):
    """Boot a minimal real HA core."""
    from homeassistant.core import HomeAssistant

    # Make the component importable at the real custom-component path.
    custom = tmp_path / "custom_components"
    custom.mkdir()
    src_pkg = os.path.join(REPO_ROOT, "custom_components", "cat_feeder_monitor")
    dst_pkg = custom / "cat_feeder_monitor"
    if dst_pkg.exists():
        shutil.rmtree(dst_pkg)
    shutil.copytree(src_pkg, dst_pkg, ignore=shutil.ignore_patterns("__pycache__"))

    hass = HomeAssistant(str(tmp_path))
    hass.config.config_dir = str(tmp_path)
    hass.config.time_zone = TIME_ZONE
    hass.config.location_name = "Test"
    if hass.config_entries is None:
        from homeassistant.config_entries import ConfigEntries

        hass.config_entries = ConfigEntries(hass, {})
    await hass.async_start()

    # Initialize the integration loader cache and the registries the
    # entity platform touches during setup (always loaded in real HA).
    from homeassistant import loader as ha_loader
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    ha_loader.async_setup(hass)
    await dr.async_load(hass)
    await er.async_load(hass)
    await hass.async_block_till_done()

    yield hass
    await hass.async_stop()


async def _seed(hass):
    """Create the Z2M-style feeder entities."""
    hass.states.async_set(SRC, "schedule")
    hass.states.async_set(SIZE, "1")
    hass.states.async_set(PORTIONS, "0")
    hass.states.async_set(WEIGHT_DAY, "0")
    hass.states.async_set(PORTION_W, "8")
    hass.states.async_set(MODE, "schedule")
    hass.states.async_set(
        SCHEDULE, "[{'days': 'everyday', 'hour': 5, 'minute': 45, 'size': 1}]"
    )


async def _new_entry(hass, device_hint: str = ""):
    """Build a config entry the same shape the config flow creates."""
    from homeassistant.config_entries import ConfigEntry

    return ConfigEntry(
        data={"device": device_hint},
        version=1,
        domain=DOMAIN,
        title="Cat Feeder Monitor",
        source="user",
        options={"debounce_seconds": DEBOUNCE},
        unique_id=None,
        discovery_keys={},
        subentries_data={},
        minor_version=1,
    )


async def _setup_entry(hass, device_hint: str = ""):
    """Add + set up a config entry (what the UI flow results in)."""
    from homeassistant.config_entries import ConfigEntryState

    entry = await _new_entry(hass, device_hint)
    await hass.config_entries.async_add(entry)  # adds AND sets up
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED, f"entry state: {entry.state}"
    return entry


async def _monitor(hass, entry):
    return hass.data[DOMAIN][entry.entry_id]


async def _settle(hass, seconds=0.3):
    await asyncio.sleep(seconds)
    await hass.async_block_till_done()


def _midnight_epoch() -> float:
    from homeassistant.util import dt as dt_util

    tz = dt_util.get_time_zone(TIME_ZONE)
    now = dt_util.now(tz)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


# ----------------------------------------------------------------------
# tests
# ----------------------------------------------------------------------
async def test_config_flow_creates_entry_and_sets_up(hass):
    """The UI config flow creates an entry, which sets up the sensors."""
    from homeassistant.config_entries import ConfigEntryState
    from homeassistant.data_entry_flow import FlowResultType

    await _seed(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}, data={}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.source == "user"

    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    for eid in MONITOR_ENTITIES:
        assert hass.states.get(eid) is not None, f"missing {eid}"


async def test_device_and_entry_association(hass):
    """Sensors register under a device tied to the config entry."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    await _seed(hass)
    entry = await _setup_entry(hass)
    await _settle(hass)

    dev_reg = dr.async_get(hass)  # sync in this core
    device = dev_reg.async_get_device(identifiers={(DOMAIN, "cat_feeder_c1")})
    assert device is not None, "device not created"
    assert device.manufacturer == "Aqara"

    ent_reg = er.async_get(hass)  # sync in this core
    for eid in MONITOR_ENTITIES:
        reg = ent_reg.async_get(eid)
        assert reg is not None, f"{eid} not registered"
        assert reg.device_id == device.id, f"{eid} not on the device"
        assert reg.config_entry_id == entry.entry_id, f"{eid} not on the entry"


async def test_entity_ids_and_initial_state(hass):
    await _seed(hass)
    entry = await _setup_entry(hass)
    await _settle(hass)

    for eid in MONITOR_ENTITIES:
        assert hass.states.get(eid) is not None, f"missing {eid}"

    assert hass.states.get("sensor.cat_feeder_last_feeds").state == "none"
    assert hass.states.get("sensor.cat_feeder_feeds_today").state == "0"
    assert hass.states.get("sensor.cat_feeder_feeds_24h").state == "0"
    assert hass.states.get("sensor.cat_feeder_total_feeds").state == "0"


async def test_single_feeding(hass):
    await _seed(hass)
    entry = await _setup_entry(hass)
    await _settle(hass)

    # A manual feeding: source changes, then the counters follow.
    hass.states.async_set(SRC, "manual")
    await _settle(hass)
    hass.states.async_set(PORTIONS, "1")
    await _settle(hass)  # within debounce -> merged, not a new feeding

    total = hass.states.get("sensor.cat_feeder_total_feeds").state
    assert total == "1", f"expected 1 feeding, got {total}"
    assert hass.states.get("sensor.cat_feeder_feeds_today").state == "1"
    assert hass.states.get("sensor.cat_feeder_feeds_24h").state == "1"
    assert hass.states.get("sensor.cat_feeder_grams_today").state == "8"

    last = hass.states.get("sensor.cat_feeder_last_feeds")
    attrs = last.attributes
    assert len(attrs["last_feeds"]) == 1
    feed = attrs["last_feeds"][0]
    assert feed["source"] == "manual"
    assert feed["portions"] == 1
    assert feed["grams"] == 8
    # state is a local wall-clock string
    assert len(last.state) == 19 and last.state[10] == " "


async def test_consecutive_identical_feeding_counted(hass):
    """Same source+size as before, only counters increment: still a feeding."""
    await _seed(hass)
    entry = await _setup_entry(hass)
    await _settle(hass)

    hass.states.async_set(SRC, "manual")
    await _settle(hass)
    hass.states.async_set(PORTIONS, "1")
    await _settle(hass)

    # Wait past the debounce window, then the next identical feeding.
    await asyncio.sleep(DEBOUNCE + 0.2)
    hass.states.async_set(PORTIONS, "2")  # source/size unchanged
    await _settle(hass)

    assert hass.states.get("sensor.cat_feeder_total_feeds").state == "2"
    assert hass.states.get("sensor.cat_feeder_feeds_today").state == "2"
    assert hass.states.get("sensor.cat_feeder_grams_24h").state == "16"


async def test_counter_reset_not_counted(hass):
    """Midnight counter rollover (2 -> 0) must not be a feeding."""
    await _seed(hass)
    entry = await _setup_entry(hass)
    await _settle(hass)

    hass.states.async_set(SRC, "manual")
    await _settle(hass)
    hass.states.async_set(PORTIONS, "2")
    await _settle(hass)

    await asyncio.sleep(DEBOUNCE + 0.2)
    hass.states.async_set(PORTIONS, "0")  # daily rollover
    await _settle(hass)

    assert hass.states.get("sensor.cat_feeder_total_feeds").state == "1"


async def test_today_and_24h_windows(hass):
    await _seed(hass)
    entry = await _setup_entry(hass)
    await _settle(hass)

    from cat_feeder_monitor import feederlog

    monitor = await _monitor(hass, entry)
    assert monitor is not None

    mid = _midnight_epoch()
    monitor.log.add(
        feederlog.FeedingEvent(mid - 1, "pre-midnight", None, 1, 8)
    )  # before midnight: excluded from today
    monitor.log.add(feederlog.FeedingEvent(mid + 1, "post-midnight", None, 1, 8))
    monitor.log.add(
        feederlog.FeedingEvent(time.time() - 25 * 3600, "older-than-24h", None, 1, 8)
    )
    for s in monitor.sensors:
        s.schedule_update_ha_state()
    await hass.async_block_till_done()

    assert hass.states.get("sensor.cat_feeder_feeds_today").state == "1"
    assert hass.states.get("sensor.cat_feeder_feeds_24h").state == "2"
    assert hass.states.get("sensor.cat_feeder_grams_today").state == "8"


async def test_persistence_and_startup_recovery(hass, tmp_path):
    """Events survive restarts; a change during downtime is recovered."""
    await _seed(hass)
    entry = await _setup_entry(hass)
    await _settle(hass)

    hass.states.async_set(SRC, "manual")
    await _settle(hass)
    hass.states.async_set(PORTIONS, "3")
    await _settle(hass)

    store_file = tmp_path / ".storage" / "cat_feeder_monitor"
    assert store_file.exists(), "store file was not written"
    raw = json.loads(store_file.read_text())
    data = raw["data"]  # HA Store wraps payloads under "data"
    assert len(data["events"]) == 1
    assert data["snapshot"]["portions"] == "3"

    # Simulate HA going down: stop the live listener so the next
    # (downtime) changes are not seen by it.
    (await _monitor(hass, entry)).stop_listening()

    # Simulate a feeding happening while HA was down: counters went up.
    hass.states.async_set(PORTIONS, "4")
    hass.states.async_set(SRC, "schedule")
    await _settle(hass)

    # Re-run setup (as on restart) against the existing store.
    from homeassistant.helpers import storage

    from cat_feeder_monitor import sensor as cfm

    stored = await storage.Store(hass, 1, "cat_feeder_monitor").async_load()
    entities = cfm._discover_entities(hass, None)
    monitor = cfm.FeederMonitor(
        hass=hass,
        entities=entities,
        stored=stored,
        time_zone=TIME_ZONE,
        debounce_seconds=DEBOUNCE,
    )
    await monitor.startup_recovery()

    # One recovered feeding on top of the one from live operation.
    assert len(monitor.log.events) == 2
    assert monitor.log.events[-1].note is not None
    assert "approximate" in monitor.log.events[-1].note
