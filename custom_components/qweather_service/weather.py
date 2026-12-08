"""Native HA weather entities with daily and hourly forecast support."""
from datetime import timezone
from homeassistant.components.weather import WeatherEntity, WeatherEntityFeature
from homeassistant.core import callback
from homeassistant.const import UnitOfTemperature, UnitOfPressure, UnitOfSpeed, UnitOfLength
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from .const import DOMAIN, ATTRIBUTION
from .models import timestamp


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([QWeatherEntity(c, entry) for c in entry.runtime_data["coordinators"]])


def forecast(row):
    result = {"datetime": timestamp(row["time"]).astimezone(timezone.utc).isoformat()}
    for key in ("condition", "humidity", "wind_bearing", "precipitation_probability", "cloud_coverage", "uv_index"):
        if row.get(key) is not None:
            result[key] = row[key]
    for key in ("temperature", "templow", "wind_speed", "wind_gust_speed", "precipitation",
                "pressure", "dew_point", "feels_like"):
        if row.get(key) is not None:
            result["native_" + key if key != "feels_like" else "native_apparent_temperature"] = row[key]
    return result


class QWeatherEntity(CoordinatorEntity, WeatherEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_attribution = ATTRIBUTION
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_wind_speed_unit = UnitOfSpeed.KILOMETERS_PER_HOUR
    _attr_native_visibility_unit = UnitOfLength.KILOMETERS
    _attr_native_precipitation_unit = UnitOfLength.MILLIMETERS
    _attr_supported_features = WeatherEntityFeature.FORECAST_DAILY | WeatherEntityFeature.FORECAST_HOURLY

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        loc = coordinator.location
        self._attr_unique_id = entry.entry_id + "_" + loc["id"] + "_weather"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id + "_" + loc["id"])},
                                            name="和风天气" if loc["id"] == "home" else "和风天气 " + loc["name"], manufacturer="QWeather",
                                            model="天气位置")

    def _current(self, key):
        return (self.coordinator.data or {}).get("data", {}).get("current", {}).get(key)

    @property
    def condition(self): return self._current("condition")
    @property
    def native_temperature(self): return self._current("temperature")
    @property
    def native_apparent_temperature(self): return self._current("feels_like")
    @property
    def humidity(self): return self._current("humidity")
    @property
    def native_pressure(self): return self._current("pressure")
    @property
    def native_wind_speed(self): return self._current("wind_speed")
    @property
    def native_wind_gust_speed(self): return self._current("wind_gust_speed")
    @property
    def wind_bearing(self): return self._current("wind_bearing")
    @property
    def native_visibility(self): return self._current("visibility")
    @property
    def cloud_coverage(self): return self._current("cloud_coverage")
    @property
    def native_dew_point(self): return self._current("dew_point")

    @property
    def extra_state_attributes(self):
        return {"valid_time": self._current("time"), "weather_text": self._current("text"),
                "source": "QWeather"}

    async def async_forecast_daily(self):
        if not self.available:
            return None
        return [forecast(x) for x in (self.coordinator.data or {}).get("data", {}).get("daily", [])
                if timestamp(x.get("time"))]

    async def async_forecast_hourly(self):
        if not self.available:
            return None
        return [forecast(x) for x in (self.coordinator.data or {}).get("data", {}).get("hourly", [])
                if timestamp(x.get("time"))]

    @callback
    def _handle_coordinator_update(self):
        super()._handle_coordinator_update()
        self.coordinator.config_entry.async_create_task(self.hass, self.async_update_listeners(None))
