"""Read-only history and opt-in MCP configuration inspection."""

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .editing import FILES, HALL_ENABLED, editable_files
from .inspection import SETTINGS_KEY

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Activate the integration with diagnostics disabled by default."""
    try:
        settings = config.get(DOMAIN) or {}
        if "diagnostic_entities" in settings:
            _LOGGER.warning(
                "ha_history_tools diagnostic_entities is obsolete and ignored; "
                "remove it from configuration.yaml. Use native automation/script "
                "configuration and trace tools instead."
            )
        inspection = settings.get("diagnostic_inspection", False)
        if not isinstance(inspection, bool):
            raise ValueError("diagnostic_inspection must be boolean")
        files = editable_files(settings.get("editable_yaml", []))
        hall = settings.get("edit_hall_lite", False)
        if not isinstance(hall, bool):
            raise ValueError("edit_hall_lite must be boolean")
        if (files or hall) and not inspection:
            raise ValueError("Inspection required")
        hass.data[HALL_ENABLED] = hall
        hass.data[FILES] = files
        hass.data[SETTINGS_KEY] = inspection
    except (ValueError, AttributeError):
        _LOGGER.error("Invalid ha_history_tools configuration; check diagnostic_inspection, edit_hall_lite and editable_yaml")
        return False
    return True
