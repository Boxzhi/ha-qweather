"""Bounded authenticated websocket endpoints. No generic HTTP proxy or secrets."""
import time
import voluptuous as vol
from homeassistant.components import websocket_api
from .const import DOMAIN, VERSION, DEFAULT_PARTS, WEATHER_PARTS
from .client import APIError
from .budget import BudgetExceeded


def register_websocket(hass):
    for handler in (ws_weather, ws_search, ws_reverse, ws_status):
        websocket_api.async_register_command(hass, handler)


def runtime(hass):
    return hass.data[DOMAIN]["runtime"]


def limit(hass, connection):
    # Per-user rolling minute guard, with a shared hard monthly quota in the client.
    users = hass.data[DOMAIN].setdefault("ws_limits", {})
    now = time.monotonic()
    for key in list(users):
        if now - users[key][0] >= 60:
            del users[key]
    key = connection.user.id
    start, count = users.get(key, (now, 0))
    if count >= 12:
        return False
    users[key] = (start, count + 1)
    return True


async def respond(hass, connection, msg, operation):
    if not limit(hass, connection):
        connection.send_error(msg["id"], "rate_limit", "Too many requests")
        return
    try:
        result = await operation(runtime(hass)["client"])
    except (APIError, BudgetExceeded, ValueError, KeyError, OSError):
        connection.send_error(msg["id"], "unavailable", "QWeather request unavailable")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): DOMAIN + "/weather",
    vol.Required("latitude"): vol.Coerce(float),
    vol.Required("longitude"): vol.Coerce(float),
    vol.Optional("parts", default=list(DEFAULT_PARTS)): [vol.In(WEATHER_PARTS)],
    vol.Optional("location_id"): str,
    vol.Optional("date"): str,
})
@websocket_api.async_response
async def ws_weather(hass, connection, msg):
    await respond(hass, connection, msg, lambda client: client.weather(
        msg["latitude"], msg["longitude"], msg["parts"], msg.get("location_id"), msg.get("date")))


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/search", vol.Required("query"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_search(hass, connection, msg):
    await respond(hass, connection, msg, lambda client: client.search(msg["query"]))


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/reverse",
                                  vol.Required("latitude"): vol.Coerce(float),
                                  vol.Required("longitude"): vol.Coerce(float)})
@websocket_api.async_response
async def ws_reverse(hass, connection, msg):
    await respond(hass, connection, msg, lambda client: client.reverse(msg["latitude"], msg["longitude"]))


@websocket_api.websocket_command({vol.Required("type"): DOMAIN + "/status"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_status(hass, connection, msg):

    async def status(client):
        result = {}
        try:
            finance = await client.finance()
            result["finance"] = {"as_of": finance.get("asOf"), "currency": finance.get("currency"),
                                 "month_charges": (finance.get("accruedCharges") or {}).get("thisMonth")}
        except (APIError, BudgetExceeded):
            result["finance"] = None
        try:
            stats = await client.stats()
            result["stats"] = {"as_of": stats.get("asOf"), "success": stats.get("success", [])}
        except (APIError, BudgetExceeded):
            result["stats"] = None
        return {**client.budget.status(), **result, "version": VERSION}
    await respond(hass, connection, msg, status)
