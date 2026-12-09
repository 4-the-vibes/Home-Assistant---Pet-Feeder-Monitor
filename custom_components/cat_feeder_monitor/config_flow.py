"""Config flow for Cat Feeder Monitor.

The Aqara C1 is discovered automatically from Zigbee2MQTT; the only
optional input is a name hint that pins discovery to the right device.
"""

from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import config_validation as cv

from .const import CONF_DEVICE, DOMAIN

STEP_USER = "user"

DATA_SCHEMA = vol.Schema(
    {vol.Optional(CONF_DEVICE, default=""): vol.All(cv.string, vol.Length(max=100))}
)


class CatFeederMonitorConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a Cat Feeder Monitor config flow."""

    VERSION = 1

    async def async_step_user(self, user_input: dict | None = None):
        """Handle the initial step and create the entry.

        No feeder credentials or addresses are needed: the device talks to
        Zigbee2MQTT, which already publishes its states to Home Assistant.
        """
        if user_input is None:
            return self.async_show_form(
                step_id=STEP_USER,
                data_schema=DATA_SCHEMA,
            )
        return self.async_create_entry(title="Cat Feeder Monitor", data=dict(user_input))
