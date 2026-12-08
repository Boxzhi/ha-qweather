"""Essential diagnostic and weather sensors."""
from datetime import timedelta
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.const import UnitOfDensity
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import ATTRIBUTION, DOMAIN

SCAN_INTERVAL = timedelta(minutes=5)


async def async_setup_entry(hass, entry, async_add_entities):
    runtime = entry.runtime_data
    entities = [BudgetSensor(runtime["client"], entry)]
    for coordinator in runtime["coordinators"]:
        for key, name, unit, device_class in (
            ("aqi", "AQI", None, SensorDeviceClass.AQI),
            ("pm2_5", "PM2.5", UnitOfDensity.MICROGRAMS_PER_CUBIC_METER, SensorDeviceClass.PM25),
            ("alerts", "Weather alerts", None, None),
        ):
            entities.append(LocationSensor(coordinator, entry, key, name, unit, device_class))
    async_add_entities(entities)


class BudgetSensor(SensorEntity):
    _attr_name = "QWeather Monthly Requests"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = "requests"
    _attr_icon = "mdi:counter"

    def __init__(self, client, entry):
        self.client = client
        self._attr_unique_id = entry.entry_id + "_request_budget"

    @property
    def native_value(self): return self.client.budget.count()

    @property
    def extra_state_attributes(self): return self.client.budget.status()

    async def async_update(self):
        # Polling only reads the ledger, never sends an extra network request.
        return None


class LocationSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator, entry, key, name, unit, device_class):
        super().__init__(coordinator)
        from homeassistant.helpers.device_registry import DeviceInfo
        loc = coordinator.location
        self.key = key
        self._attr_name = name
        self._attr_unique_id = entry.entry_id + "_" + loc["id"] + "_" + key
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id + "_" + loc["id"])},
                                            name="QWeather " + loc["name"], manufacturer="QWeather",
                                            model="Weather location")

    @property
    def native_value(self):
        data = (self.coordinator.data or {}).get("data", {})
        if self.key == "alerts":
            return len(data["alerts"]) if "alerts" in data else None
        return data.get("air", {}).get(self.key)

    @property
    def available(self):
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self):
        data = (self.coordinator.data or {}).get("data", {})
        if self.key == "alerts":
            return {"headlines": [x.get("headline") for x in data.get("alerts", [])],
                    "data_attribution": (self.coordinator.data or {}).get("attribution", [ATTRIBUTION])}
        return {"category": data.get("air", {}).get("category")}
