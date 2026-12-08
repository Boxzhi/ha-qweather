"""Never export config-entry data, IDs, host or private key."""
async def async_get_config_entry_diagnostics(hass, entry):
    runtime = entry.runtime_data
    return {"budget": runtime["client"].budget.status(),
            "location_count": len(runtime["coordinators"]),
            "locations_available": [c.last_update_success for c in runtime["coordinators"]]}
