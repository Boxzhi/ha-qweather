"""Home Assistant QWeather hub; one shared client per installation."""
import logging
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers import config_validation as cv
from homeassistant.const import Platform
from homeassistant.exceptions import HomeAssistantError
import voluptuous as vol

from .budget import Budget
from .client import Client, APIError
from .const import DOMAIN, DEFAULT_PARTS, WEATHER_PARTS
from .coordinator import WeatherCoordinator, configured_locations
from .websocket import register_websocket

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.WEATHER, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
SCHEMA = vol.Schema({vol.Required("latitude"): vol.Coerce(float),
                     vol.Required("longitude"): vol.Coerce(float),
                     vol.Optional("parts", default=list(DEFAULT_PARTS)): [vol.In(WEATHER_PARTS)],
                     vol.Optional("location_id"): str, vol.Optional("date"): str})


async def get_budget(hass):
    # Retain a single ledger through reload, credential changes, and setup validation.
    import asyncio
    lock = hass.data.setdefault(DOMAIN + "_budget_lock", asyncio.Lock())
    async with lock:
        if DOMAIN + "_budget" not in hass.data:
            store = Store(hass, 1, DOMAIN + ".budget")
            data = await store.async_load()
            hass.data[DOMAIN + "_budget"] = Budget(store, data)
        return hass.data[DOMAIN + "_budget"]


def get_client(hass):
    runtime = hass.data.get(DOMAIN, {}).get("runtime")
    if runtime is None:
        raise HomeAssistantError("QWeather integration is not loaded")
    return runtime["client"]


async def async_weather(hass, latitude, longitude, parts=DEFAULT_PARTS, location_id=None, date=None):
    """Public Python interface, no credentials returned."""
    return await get_client(hass).weather(latitude, longitude, parts, location_id, date)


async def async_search(hass, query):
    """Public Python interface."""
    return await get_client(hass).search(query)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("registered"):
        return True
    register_websocket(hass)

    async def get_weather(call):
        try:
            return await async_weather(hass, **call.data)
        except (ValueError, APIError) as exc:
            raise HomeAssistantError("Invalid or unavailable weather query") from None

    async def search(call):
        try:
            return {"locations": await async_search(hass, call.data["query"])}
        except Exception:
            raise HomeAssistantError("Location search unavailable") from None

    hass.services.async_register(DOMAIN, "get_weather", get_weather,
                                 schema=SCHEMA, supports_response=SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, "search", search,
                                 schema=vol.Schema({vol.Required("query"): str}),
                                 supports_response=SupportsResponse.ONLY)
    domain_data["registered"] = True
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("runtime") is not None:
        return False
    budget = await get_budget(hass)
    client = Client(async_get_clientsession(hass), entry.data, budget)
    locations = configured_locations(entry.options)
    coordinators = [WeatherCoordinator(hass, client, entry, loc) for loc in locations]
    runtime = {"client": client, "coordinators": coordinators, "entry_id": entry.entry_id}
    domain_data["runtime"] = runtime
    entry.runtime_data = runtime
    try:
        # Do not block startup on quota or network; entities can recover on the next poll.
        for coordinator in coordinators:
            await coordinator.async_refresh()
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        domain_data.pop("runtime", None)
        raise
    if entry.title == "QWeather":
        hass.config_entries.async_update_entry(entry, title="和风天气")
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    hass.data[DOMAIN].pop("runtime", None)
    return True
