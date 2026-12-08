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
