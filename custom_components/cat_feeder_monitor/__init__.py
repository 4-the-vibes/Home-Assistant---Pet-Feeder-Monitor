"""Cat Feeder Monitor integration for the Aqara C1 smart pet feeder.

Configured from the UI: Settings → Devices & Services → Add Integration →
Cat Feeder Monitor. The feeder is discovered from Zigbee2MQTT and the
feeding event log drives six sensors registered under a dedicated device.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor"]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up Cat Feeder Monitor (config-entry based)."""
    if DOMAIN in config:
        _LOGGER.error(
            "The cat_feeder_monitor YAML block is no longer supported. "
            "Remove it from configuration.yaml and add 'Cat Feeder Monitor' "
            "via Settings → Devices & Services → Add Integration."
        )
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Cat Feeder Monitor from a config entry."""
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload Cat Feeder Monitor from a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
