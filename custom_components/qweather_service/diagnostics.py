"""Never export config-entry data, IDs, host, coordinates or private key."""
from .const import VERSION


async def async_get_config_entry_diagnostics(hass, entry):
    runtime = entry.runtime_data
    return {"version": VERSION, "budget": runtime["client"].budget.status(),
            "location_count": len(runtime["coordinators"]),
            "locations": [{"available": c.last_update_success,
                           "mode": c.location["mode"],
                           "data_parts": sorted((c.data or {}).get("data", {})),
                           "errors": (c.data or {}).get("errors", {})}
                          for c in runtime["coordinators"]]}
