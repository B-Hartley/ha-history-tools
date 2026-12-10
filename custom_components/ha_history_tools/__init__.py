"""Read-only history and opt-in MCP automation diagnostics."""

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .inspection import SETTINGS_KEY
from .diagnostics import ALLOWLIST_KEY, parse_allowlist

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Activate the integration with diagnostics disabled by default."""
    try:
        settings = config.get(DOMAIN) or {}
        hass.data[ALLOWLIST_KEY] = parse_allowlist(settings.get("diagnostic_entities"))
        inspection = settings.get("diagnostic_inspection", False)
        if not isinstance(inspection, bool):
            raise ValueError("diagnostic_inspection must be boolean")
        hass.data[SETTINGS_KEY] = inspection
    except (ValueError, AttributeError):
        _LOGGER.error("Invalid ha_history_tools diagnostic_entities configuration")
        return False
    return True
