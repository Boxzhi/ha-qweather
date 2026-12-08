"""Fixed, home and dynamic HA coordinates share a single query client."""
from datetime import timedelta
import logging
import re
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .models import coords
from .const import DOMAIN, DEFAULT_PARTS

_LOGGER = logging.getLogger(__name__)


def configured_locations(options):
    result = [{"id": "home", "name": "Home", "mode": "home"}]
    extras = options.get("locations", [])
    if not isinstance(extras, list) or len(extras) > 10:
        raise ValueError("invalid_locations")
    seen = {"home"}
    for item in extras:
        if not isinstance(item, dict):
            raise ValueError("invalid_location")
        ident, name, mode = item.get("id"), item.get("name"), item.get("mode")
        if not isinstance(ident, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", ident) or ident in seen:
            raise ValueError("invalid_location_id")
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise ValueError("invalid_location_name")
        row = {"id": ident, "name": name.strip(), "mode": mode}
        if mode == "fixed":
            coords(item.get("latitude"), item.get("longitude"))
            row.update(latitude=float(item["latitude"]), longitude=float(item["longitude"]))
        elif mode == "entity":
            entity = item.get("entity_id", "")
            if not isinstance(entity, str) or not re.fullmatch(r"(person|device_tracker|zone)\.[a-z0-9_]+", entity):
                raise ValueError("invalid_location_entity")
            row["entity_id"] = entity
        else:
            raise ValueError("invalid_location_mode")
        seen.add(ident)
        result.append(row)
    return result


def resolve(hass, location):
    mode = location["mode"]
    if mode == "home":
        return coords(hass.config.latitude, hass.config.longitude)
    if mode == "fixed":
        return coords(location["latitude"], location["longitude"])
    state = hass.states.get(location["entity_id"])
    if state is None or state.state in ("unknown", "unavailable"):
        raise ValueError("location_unavailable")
    return coords(state.attributes.get("latitude"), state.attributes.get("longitude"))


class WeatherCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, client, entry, location):
        super().__init__(hass, _LOGGER, name=DOMAIN + "_" + location["id"],
                         config_entry=entry, update_interval=timedelta(minutes=10))
        self.client, self.location = client, location

    async def _async_update_data(self):
        try:
            lat, lon = resolve(self.hass, self.location)
            data = await self.client.weather(lat, lon, DEFAULT_PARTS)
        except (ValueError, OSError):
            raise UpdateFailed("Location or weather service unavailable") from None
        if "current" not in data["data"]:
            raise UpdateFailed("Current weather unavailable: " + data["errors"].get("current", "unknown"))
        return data
