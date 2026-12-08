"""Native config flow; private key is stored in the local config entry only."""
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (TextSelector, TextSelectorConfig,
                                             ObjectSelector, ObjectSelectorConfig, SelectSelector,
                                             SelectSelectorConfig, NumberSelector, NumberSelectorConfig, EntitySelector, EntitySelectorConfig)
from . import get_budget
from .auth import JWT
from .client import Client, APIError
from .budget import BudgetExceeded
from .const import DOMAIN
from .coordinator import configured_locations

CREDENTIAL_SCHEMA = vol.Schema({
    vol.Required("api_host"): str,
    vol.Required("developer_id"): str,
    vol.Required("project_id"): str,
    vol.Required("credential_id"): str,
    vol.Required("private_key"): TextSelector(TextSelectorConfig(multiline=True)),
})


class QWeatherConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            try:
                JWT(user_input)
                budget = await get_budget(self.hass)
                client = Client(async_get_clientsession(self.hass), user_input, budget)
                finance = await client.finance()
                if "accruedCharges" not in finance:
                    raise APIError("finance_invalid")
            except ValueError:
                errors["base"] = "invalid_credentials"
            except (APIError, BudgetExceeded, OSError):
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(title="QWeather", data=user_input)
        # Never echo submitted private key on validation failure.
        return self.async_show_form(step_id="user", data_schema=CREDENTIAL_SCHEMA, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return QWeatherOptionsFlow()


class QWeatherOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                configured_locations(user_input)
            except ValueError:
                errors["base"] = "invalid_locations"
            else:
                return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(step_id="init", data_schema=location_schema(self.config_entry.options), errors=errors)


def location_schema(options):
    return vol.Schema({vol.Optional("locations", default=options.get("locations", [])):
                             ObjectSelector(ObjectSelectorConfig(multiple=True, label_field="name", fields={
                                 "id": {"selector": TextSelector(), "required": True, "label": "ID"},
                                 "name": {"selector": TextSelector(), "required": True, "label": "Name"},
                                 "mode": {"selector": SelectSelector(SelectSelectorConfig(options=["fixed", "entity"])), "required": True, "default": "fixed", "label": "Mode"},
                                 "latitude": {"selector": NumberSelector(NumberSelectorConfig(min=-90, max=90, step="any", mode="box")), "label": "Latitude"},
                                 "longitude": {"selector": NumberSelector(NumberSelectorConfig(min=-180, max=180, step="any", mode="box")), "label": "Longitude"},
                                 "entity_id": {"selector": EntitySelector(EntitySelectorConfig(domain=["person", "device_tracker", "zone"])), "label": "Location entity"},
                             }))})
