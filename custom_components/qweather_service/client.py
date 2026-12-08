"""Strict endpoint allowlist, bounded cache, persistent quota and normalized output."""
import asyncio
from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import time
import math

import aiohttp

from .auth import JWT
from .budget import BudgetExceeded
from .const import TTL, DEFAULT_PARTS, WEATHER_PARTS, ATTRIBUTION
from .models import (coords, observation, daily, fresh, timestamp, active_alerts,
                     air_quality, locations, history, number)


class APIError(Exception):
    pass


class Client:
    def __init__(self, session, config, budget, clock=lambda: datetime.now(timezone.utc)):
        self.session, self.budget, self.clock = session, budget, clock
        self.jwt = JWT(config)
        self._lock = asyncio.Lock()
        self._cache = OrderedDict()
        self._failures = {}
        self._blocked_until = 0

    async def _network(self, path, params, optional=False):
        if time.monotonic() < self._blocked_until:
            raise APIError("upstream_backoff")
        await self.budget.reserve(optional)
        try:
            async with self.session.get("https://" + self.jwt.host + path,
                                        params=params, headers={"Authorization": "Bearer " + self.jwt.token()},
                                        timeout=aiohttp.ClientTimeout(total=15),
                                        allow_redirects=False) as resp:
                if resp.status in (401, 403, 429):
                    self._blocked_until = time.monotonic() + 300
                if resp.status != 200:
                    raise APIError(f"http_{resp.status}")
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            raise APIError("network_or_json") from None
        if not isinstance(body, dict):
            raise APIError("invalid_payload")
        if str(body.get("code", "200")) in ("401", "403", "429"):
            self._blocked_until = time.monotonic() + 300
        if str(body.get("code", "200")) != "200":
            raise APIError("api_" + str(body["code"]) if str(body["code"]).isdigit() else "api_error")
        return body

    async def _get(self, kind, path, params, optional=False):
        # Serialize check/fetch: simultaneous clients share a single request.
        key = (kind, path, tuple(sorted(params.items())))
        async with self._lock:
            now = time.monotonic()
            cached = self._cache.get(key)
            if cached and cached[0] > now:
                self._cache.move_to_end(key)
                return deepcopy(cached[1])
            if self._failures.get(key, 0) > now:
                raise APIError("endpoint_backoff")
            # Finance is account-level and cached; fail closed if it cannot be verified.
            if kind not in ("finance", "stats"):
                finance_key = ("finance", "/finance/v1/summary", ())
                fin = self._cache.get(finance_key)
                if not fin or fin[0] <= now:
                    try:
                        value = await self._network("/finance/v1/summary", {})
                    except (APIError, BudgetExceeded):
                        self._failures[key] = now + 60
                        raise
                    self._cache[finance_key] = (time.monotonic() + TTL["finance"], value)
                    fin = self._cache[finance_key]
                charges = number((fin[1].get("accruedCharges") or {}).get("thisMonth"))
                if charges is None or charges > 0 or not fresh(fin[1].get("asOf"), self.clock(), 10800):
                    raise APIError("finance_guard")
            try:
                body = await self._network(path, params, optional)
            except (APIError, BudgetExceeded):
                self._failures[key] = now + 60
                if len(self._failures) > 256:
                    self._failures = {key: value for key, value in self._failures.items() if value > now}
                    if len(self._failures) > 256:
                        self._failures.pop(next(iter(self._failures)))
                raise
            if kind in TTL:
                self._cache[key] = (time.monotonic() + TTL[kind], body)
                self._cache.move_to_end(key)
                while len(self._cache) > 256:
                    self._cache.popitem(last=False)
            return deepcopy(body)

    async def finance(self):
        return await self._get("finance", "/finance/v1/summary", {})

    async def stats(self):
        return await self._get("stats", "/metrics/v1/stats", {})

    async def search(self, query):
        query = str(query).strip()
        if not 1 <= len(query) <= 80:
            raise ValueError("invalid_query")
        return locations(await self._get("geo", "/geo/v2/city/lookup",
                                         {"location": query, "number": "20", "lang": "zh"}, True))

    async def reverse(self, lat, lon):
        lat, lon = coords(lat, lon)
        return locations(await self._get("geo", "/geo/v2/city/lookup",
                                         {"location": f"{lon:.2f},{lat:.2f}", "number": "1", "lang": "zh"}, True))

    async def weather(self, lat, lon, parts=DEFAULT_PARTS, location_id=None, date=None):
        lat, lon = coords(lat, lon)
        if not parts or any(kind not in WEATHER_PARTS for kind in parts):
            raise ValueError("invalid_parts")
        if location_id is not None and (not isinstance(location_id, str) or
                                        not location_id.isascii() or not location_id.isalnum() or len(location_id) > 32):
            raise ValueError("invalid_location_id")
        suffix = f"/{lat:.2f}/{lon:.2f}"
        pos = f"{lon:.2f},{lat:.2f}"
        lang = {"lang": "zh", "localTime": "true"}
        # Date is derived in the caller's selected timezone; explicit for date-bound endpoints.
        result = {"source": "qweather", "latitude": lat, "longitude": lon,
                  "attribution": [ATTRIBUTION], "data": {}, "errors": {},
                  "units": {"temperature": "°C", "humidity": "%", "wind_speed": "km/h",
                            "visibility": "km", "pressure": "hPa", "precipitation": "mm"}}
        now = self.clock()
        for kind in dict.fromkeys(parts):
            try:
                if kind in ("current", "daily", "hourly"):
                    params = dict(lang)
                    if kind == "daily": params["days"] = "7"
                    if kind == "hourly": params["hours"] = "24"
                    raw = await self._get(kind, "/weather/v1/" + kind + suffix, params)
                    if kind == "current":
                        if not fresh(raw.get("validTime"), self.clock(), 2700):
                            raise APIError("stale_current")
                        value = observation(raw)
                        if value["temperature"] is None:
                            raise APIError("invalid_current")
                    elif kind == "daily":
                        value = [daily(x) for x in raw.get("days", [])
                                 if timestamp(x.get("forecastEndTime")) and timestamp(x["forecastEndTime"]) > now]
                    else:
                        value = [observation(x) for x in raw.get("hours", [])
                                 if timestamp(x.get("forecastTime")) and timestamp(x["forecastTime"]) >= now]
                    if kind != "current" and not value:
                        raise APIError("empty_forecast")
                elif kind == "alerts":
                    raw = await self._get(kind, "/weatheralert/v1/current" + suffix, lang)
                    if not isinstance(raw.get("alerts"), list) and not (raw.get("metadata") or {}).get("zeroResult"):
                        raise APIError("invalid_alerts")
                    value = active_alerts(raw, self.clock())
                elif kind == "air":
                    raw = await self._get(kind, "/airquality/v1/current" + suffix, {"lang": "zh"})
                    value = air_quality(raw)
                elif kind == "minutely":
                    raw = await self._get(kind, "/v7/minutely/5m", {"location": pos, "lang": "zh"}, True)
                    if not fresh(raw.get("updateTime"), self.clock(), 900):
                        raise APIError("stale_minutely")
                    value = {"time": raw.get("updateTime"), "summary": raw.get("summary"),
                             "points": [x for x in raw.get("minutely", []) if timestamp(x.get("fxTime"))
                                        and timestamp(x["fxTime"]) >= self.clock()]}
                    if not value["points"]:
                        raise APIError("empty_minutely")
                    # A relative summary is anchored at updateTime, not at the display time.
                    if not fresh(raw.get("updateTime"), self.clock(), 300):
                        value["summary"] = None
                elif kind == "history":
                    if not location_id or not date:
                        raise APIError("history_requires_verified_location_id_and_date")
                    dt = datetime.strptime(date, "%Y-%m-%d")
                    # Resolve an explicit LocationID; do not silently substitute a nearby district.
                    matches = await self._get("geo", "/geo/v2/city/lookup",
                                              {"location": location_id, "number": "1", "lang": "zh"}, True)
                    match = next((r for r in locations(matches) if r["id"] == location_id), None)
                    if not match:
                        raise APIError("history_location_unverified")
                    distance = 111.2 * math.hypot(lat - match["latitude"],
                        (lon - match["longitude"]) * math.cos(math.radians(lat)))
                    if distance > 3:
                        raise APIError("history_location_mismatch")
                    raw = await self._get(kind, "/v7/historical/weather",
                                          {"location": location_id, "date": dt.strftime("%Y%m%d"), "lang": "zh"}, True)
                    value = history(raw, date)
                    value["location_id"] = location_id
                    value["location_distance_km"] = round(distance, 2)
                    value["location_name"] = match["label"]
                    if not value["consistent"]:
                        raise APIError("history_inconsistent")
                elif kind == "indices":
                    raw = await self._get(kind, "/v7/indices/1d",
                                          {"location": pos, "type": "3,5", "lang": "zh"}, True)
                    value = raw.get("daily", [])
                else:
                    if not date:
                        raise APIError("sun_requires_local_date")
                    dt = datetime.strptime(date, "%Y-%m-%d")
                    raw = await self._get(kind, "/v7/astronomy/sun",
                                          {"location": pos, "date": dt.strftime("%Y%m%d")}, True)
                    value = {"sunrise": raw.get("sunrise"), "sunset": raw.get("sunset")}
                result["data"][kind] = value
                for attr in ((raw.get("metadata") or {}).get("attributions") or []) + ((raw.get("refer") or {}).get("sources") or []):
                    if isinstance(attr, str) and attr not in result["attribution"]:
                        result["attribution"].append(attr)
            except (APIError, BudgetExceeded, ValueError, TypeError, AttributeError, KeyError) as exc:
                result["errors"][kind] = str(exc) if isinstance(exc, (APIError, BudgetExceeded)) else "invalid_payload"
        return result
