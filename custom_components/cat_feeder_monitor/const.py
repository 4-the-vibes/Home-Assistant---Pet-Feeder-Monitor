"""Constants for Cat Feeder Monitor."""

DOMAIN = "cat_feeder_monitor"

# Newer Home Assistant releases removed STATE_NONE from homeassistant.const;
# the plain string is still what entities report.
STATE_NONE = "none"

STORE_KEY = "cat_feeder_monitor"
STORE_VERSION = 1

CONF_DEVICE = "device"
CONF_TIME_ZONE = "time_zone"
CONF_DEBOUNCE = "debounce_seconds"

# Values that the Z2M feeding_source entity can take.
SOURCE_VALUES = ("schedule", "manual", "remote")

# Substrings used to identify the Z2M-derived entities.
MARK_SOURCE = "feeding_source"
MARK_SIZE = "feeding_size"
MARK_PORTIONS = "portions"
MARK_WEIGHT_DAY = "weight_per_day"
MARK_PORTION_WEIGHT = "portion_weight"

# A real feeding cannot physically happen twice this close; events within
# this window are merged into a single feeding.
DEFAULT_DEBOUNCE = 120.0

# Retention for the event log.
MAX_EVENTS = 5000
MAX_AGE_DAYS = 90

# Device under which the sensors are registered.
DEVICE_ID = "cat_feeder_c1"
DEVICE_NAME = "Cat Feeder"
MANUFACTURER = "Aqara"
MODEL = "C1 Pet Feeder"
