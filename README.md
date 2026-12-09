# Cat Feeder Monitor

A small Home Assistant custom integration that turns the Aqara C1 smart
pet feeder (Zigbee, model `ZNCWWSQ01LM`) into a proper feeding log.

It works with a Zigbee2MQTT-installed feeder (no Z2M configuration changes
needed) and exposes six sensors:

| Entity | Meaning |
| --- | --- |
| `sensor.cat_feeder_last_feeds` | Most recent feeding time (state); the last 6 feedings in `last_feeds` |
| `sensor.cat_feeder_feeds_today` | Feedings since local midnight |
| `sensor.cat_feeder_feeds_24h` | Feedings in the rolling 24 h window |
| `sensor.cat_feeder_grams_today` | Grams dispensed since local midnight |
| `sensor.cat_feeder_grams_24h` | Grams dispensed in the rolling 24 h window |
| `sensor.cat_feeder_total_feeds` | Lifetime total in the stored log |

Each entry in `last_feeds` is `{time, source, portions, grams}` where
`source` is `schedule`, `manual` or `remote` (as reported by the feeder).

## How a feeding is detected

Every feeding makes the device report a state update that Zigbee2MQTT turns
into Home Assistant state changes on:

- `..._feeding_source` — schedule / manual / remote
- `..._feeding_size` — portions in that feeding
- `..._portions_per_day` / `..._weight_per_day` — per-day counters that
  increment on **every** feeding

A state change is counted as a feeding when the source or size changed, or
when a per-day counter went up. A counter reset to 0 (midnight rollover) is
not counted. Because the per-day counters move on every feeding, consecutive
feedings with identical source/size (the normal case for scheduled feeds)
are each counted. Reports that arrive within the debounce window
(default 120 s) are merged into a single feeding.

## Install

Add this repository to HACS (Custom component → add by URL
`http://172.16.35.100:3001/gitea-admin-630906a0/cat-feeder-monitor.git`),
then install **Cat Feeder Monitor** from the HACS interface. Or install
manually: clone the repository and copy the
`custom_components/cat_feeder_monitor` folder into your HA `custom_components`
directory.

Restart Home Assistant, then add the integration from the UI:
**Settings → Devices & Services → Add Integration → Cat Feeder Monitor**.
There is nothing to configure — the feeder is discovered automatically from
Zigbee2MQTT — but if you have more than one feeder you can enter the feeder's
Z2M friendly name (e.g. `Aqara C1 Pet Feeder`) to pin discovery to it.
Leave the field blank for auto-detection.

> The integration is configured through the UI config flow. The old YAML
> `sensor: - platform: cat_feeder_monitor` block is no longer used; remove it
> if it is still present.

Once added, the entry appears under **Settings → Devices & Services →
Integrations** (grouped under a **Cat Feeder** device, manufacturer Aqara,
model C1 Pet Feeder) and the six sensors are created on that device.

## Notes and limitations

- The log is persisted to `.storage/cat_feeder_monitor` and survives
  restarts. On first install the counters start from zero.
- Feedings are only observed while Home Assistant is running. If HA is down
  when the feeder dispenses, the feeding is recovered at the next startup as
  one best-effort event with an approximate time (marked in the log).
- "Today" follows the configured timezone's local midnight. This install
  uses `America/Regina` (CST, UTC-6, no DST) to match the household.
- Grams per feeding = portions × portion weight (from the
  `portion_weight` entity); if that entity is missing, grams are `null`.

## Development

Pure logic lives in `feederlog.py` (no HA imports) and is covered by
`tests/test_feederlog.py`. Run it with any recent Python:

```bash
python3 -m pytest tests/test_feederlog.py -v
```

The full platform is exercised in `tests/test_ha_integration.py` against a
real Home Assistant core state machine:

```bash
python3 -m venv venv && venv/bin/pip install homeassistant pytest
venv/bin/python -m pytest tests/test_ha_integration.py -v
```
