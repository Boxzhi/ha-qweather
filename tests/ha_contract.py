"""Import and validate actual HA 2026.12.0 interfaces, without network calls."""
from custom_components.qweather_service import SCHEMA, async_weather, async_search
from custom_components.qweather_service.config_flow import CREDENTIAL_SCHEMA, QWeatherOptionsFlow, location_schema
from custom_components.qweather_service.coordinator import configured_locations
from custom_components.qweather_service.weather import QWeatherEntity, forecast
from custom_components.qweather_service.sensor import BudgetSensor, LocationSensor
from custom_components.qweather_service.websocket import ws_weather, ws_search
from homeassistant.components.weather import WeatherEntity
from homeassistant.components.sensor import SensorEntity
import pytest


def test_contract():
    assert issubclass(QWeatherEntity, WeatherEntity)
    assert issubclass(LocationSensor, SensorEntity)
    assert issubclass(BudgetSensor, SensorEntity)
    assert SCHEMA({"latitude": 32, "longitude": 118})["parts"]
    assert CREDENTIAL_SCHEMA({"api_host": "example", "developer_id": "id", "project_id": "p",
                             "credential_id": "k", "private_key": "pem"})["private_key"] == "pem"
    assert callable(async_weather) and callable(async_search) and callable(ws_weather) and callable(ws_search)
    assert QWeatherOptionsFlow()
    assert location_schema({})({}) == {"locations": []}


def test_locations():
    rows = configured_locations({"locations": [{"id": "fixed", "name": "Example", "mode": "fixed", "latitude": 32, "longitude": 118},
                                                 {"id": "moving", "name": "Moving", "mode": "entity", "entity_id": "person.example"}]})
    assert [r["id"] for r in rows] == ["home", "fixed", "moving"]
    with pytest.raises(ValueError):
        configured_locations({"locations": [{"id": "home", "name": "duplicate", "mode": "fixed"}]})


def test_forecast():
    f = forecast({"time": "2026-12-08T16:00+08:00", "temperature": 7, "templow": 3, "feels_like": 4})
    assert f["datetime"] == "2026-12-08T08:00:00+00:00"
    assert f["native_temperature"] == 7 and f["native_templow"] == 3 and f["native_apparent_temperature"] == 4


def test_websocket_admin_handlers_execute():
    """Exercise HA's actual decorators, not merely importing handler names."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from homeassistant.exceptions import Unauthorized
    from custom_components.qweather_service.websocket import ws_status
    from custom_components.qweather_service.const import DOMAIN

    async def run():
        tasks = []
        results = []
        errors = []
        count = [7]

        async def stats():
            count[0] += 1
            return {"asOf": "2026-12-08T08:00Z", "success": []}

        client = SimpleNamespace(
            budget=SimpleNamespace(status=lambda: {"requests": count[0], "state": "ok"}),
            finance=AsyncMock(return_value={"asOf": "2026-12-08T08:00Z", "currency": "CNY",
                                           "accruedCharges": {"thisMonth": 0}}),
            stats=stats,
            search=AsyncMock(return_value=[{"name": "临川"}]),
        )
        def schedule(coro, name, **kwargs):
            tasks.append(asyncio.create_task(coro))
        hass = SimpleNamespace(data={DOMAIN: {"runtime": {"client": client}}},
                               async_create_background_task=schedule)
        def connection(admin):
            return SimpleNamespace(user=SimpleNamespace(id=str(admin), is_admin=admin),
                                   send_result=lambda i, result: results.append((i, result)),
                                   send_error=lambda *args: errors.append(args),
                                   async_handle_exception=lambda *args: errors.append(args))
        admin = connection(True)
        user = connection(False)
        # Actual decorator rejects non-admin synchronously and schedules no API call.
        for handler, msg in [(ws_status, {"id": 1, "type": DOMAIN + "/status"}),
                             (ws_search, {"id": 2, "type": DOMAIN + "/search", "query": "临川"})]:
            with pytest.raises(Unauthorized):
                handler(hass, user, msg)
            assert not tasks
            handler(hass, admin, msg)
            await tasks.pop()
        assert not errors
        assert results[0][1]["finance"]["month_charges"] == 0
        assert results[0][1]["requests"] == 8
        assert results[0][1]["version"] == "0.1.2"
        assert results[1][1] == [{"name": "临川"}]
        client.search.assert_awaited_once_with("临川")
        client.finance.assert_awaited_once()

    asyncio.run(run())
