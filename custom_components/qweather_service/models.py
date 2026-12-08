"""Normalize units and validate timestamps without inventing unavailable data."""
from datetime import datetime, timezone
import math


def number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def quantity(value):
    return number(value.get("value")) if isinstance(value, dict) else None


def percentage(value):
    n = number(value)
    return round(n * 100, 2) if n is not None and 0 <= n <= 1 else None


def timestamp(value):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt if dt.tzinfo else None
    except (AttributeError, TypeError, ValueError):
        return None


def fresh(value, now, seconds):
    dt = timestamp(value)
    return dt is not None and -300 <= (now - dt).total_seconds() <= seconds


def coords(lat, lon):
    lat, lon = number(lat), number(lon)
    if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("invalid_coordinates")
    return round(lat, 2), round(lon, 2)


def condition(code):
    code = str(code)
    if code == "100": return "sunny"
    if code == "150": return "clear-night"
    if code in ("101", "102", "103", "151", "152", "153"): return "partlycloudy"
    if code == "104": return "cloudy"
    if code in ("302", "303", "304"): return "lightning-rainy"
    if code in ("307", "308", "310", "311", "312", "316", "317", "318"): return "pouring"
    if code == "313" or code in ("404", "405", "406", "456"): return "snowy-rainy"
    if code.startswith("3"): return "rainy"
    if code.startswith("4"): return "snowy"
    if code in ("500", "501", "502", "509", "510", "511", "512", "513", "514", "515"): return "fog"
    if code in ("503", "504", "507", "508"): return "exceptional"
    return None


def observation(row):
    wind = row.get("wind") or {}
    speed = quantity(wind.get("speed"))
    gust = quantity(row.get("windGust"))
    visibility = quantity(row.get("visibility"))
    cond = row.get("condition") or {}
    precip = row.get("precipitation") or {}
    return {"time": row.get("validTime") or row.get("forecastTime"),
            "condition": condition(cond.get("code")), "text": cond.get("text"),
            "code": cond.get("code"), "temperature": quantity(row.get("temperature")),
            "feels_like": quantity(row.get("feelsLike")), "humidity": percentage(row.get("humidity")),
            "wind_speed": speed * 3.6 if speed is not None else None,
            "wind_gust_speed": gust * 3.6 if gust is not None else None,
            "wind_bearing": number((wind.get("direction") or {}).get("degree")),
            "wind_compass": (wind.get("direction") or {}).get("compass"),
            "wind_scale": number(wind.get("scale")), "pressure": quantity(row.get("pressure")),
            "visibility": visibility / 1000 if visibility is not None else None,
            "dew_point": quantity(row.get("dewPoint")), "cloud_coverage": percentage(row.get("cloudCover")),
            "uv_index": number(row.get("uvIndex")),
            "precipitation": quantity(precip.get("amount")),
            "precipitation_probability": percentage(precip.get("probability"))}


def daily(row):
    day = row.get("daytime") or {}
    night = row.get("nighttime") or {}
    astro = row.get("astro") or {}
    result = observation(day)
    result.update(time=row.get("forecastStartTime"), end_time=row.get("forecastEndTime"),
                  temperature=quantity(row.get("temperatureMax")),
                  templow=quantity(row.get("temperatureMin")), uv_index=number(row.get("uvIndexMax")),
                  sunrise=astro.get("sunrise"), sunset=astro.get("sunset"),
                  night_text=(night.get("condition") or {}).get("text"),
                  daytime_probability=percentage((day.get("precipitation") or {}).get("probability")),
                  nighttime_probability=percentage((night.get("precipitation") or {}).get("probability")))
    # The night interval crosses midnight. Do not represent daytime amount/probability as calendar-day totals.
    result["daytime_precipitation"] = result.pop("precipitation")
    result["nighttime_precipitation"] = quantity((night.get("precipitation") or {}).get("amount"))
    result.pop("precipitation_probability", None)
    return result


def active_alerts(data, now):
    rows = data.get("alerts", [])
    superseded = {str(i) for row in rows for i in
                  (row.get("messageType") or {}).get("supersedes", [])}
    seen = set()
    result = []
    for row in rows:
        ident = str(row.get("id", ""))
        expires = timestamp(row.get("expireTime"))
        effective = timestamp(row.get("effectiveTime"))
        typ = (row.get("messageType") or {}).get("code")
        if not ident or ident in seen or ident in superseded or typ == "cancel" or row.get("urgency") == "past":
            continue
        if (expires and expires <= now) or (effective and effective > now):
            continue
        seen.add(ident)
        result.append(row)
    return result


def alert_details(row):
    """A compact projection; keep the original API alert list unchanged."""
    return {"id": row.get("id"), "headline": row.get("headline"),
            "sender": row.get("senderName"), "event": (row.get("eventType") or {}).get("name"),
            "severity": row.get("severity"), "color": (row.get("color") or {}).get("code"),
            "icon": row.get("icon"), "issued": row.get("issuedTime"),
            "effective": row.get("effectiveTime"), "expires": row.get("expireTime"),
            "description": row.get("description"), "instruction": row.get("instruction")}


def minutely_data(raw, now):
    """Explain why relative summaries are hidden; do not return stale text."""
    dt = timestamp(raw.get("updateTime"))
    age = round((now - dt).total_seconds()) if dt else None
    rows = raw.get("minutely") or []
    points = [x for x in rows if timestamp(x.get("fxTime")) and timestamp(x["fxTime"]) >= now]
    reason = ("stale_minutely" if not fresh(raw.get("updateTime"), now, 900) else
              "empty_minutely" if not points else
              "summary_outdated" if not fresh(raw.get("updateTime"), now, 300) else
              "summary_missing" if not raw.get("summary") else "ok")
    info = {"update_time": raw.get("updateTime"), "age_seconds": age,
            "point_count": len(rows), "future_point_count": len(points), "summary_status": reason}
    if reason in ("stale_minutely", "empty_minutely"):
        return None, info
    return {"time": raw.get("updateTime"), "summary": raw.get("summary") if reason == "ok" else None,
            "points": points}, info


def air_quality(data):
    index = next((x for x in data.get("indexes", []) if x.get("code") == "cn-mee"), None)
    pm = next((x for x in data.get("pollutants", []) if x.get("code") == "pm2p5"), None)
    return {"aqi": number(index.get("aqi")) if index else None,
            "category": index.get("category") if index else None,
            "pm2_5": quantity(pm.get("concentration")) if pm else None,
            "time": data.get("validTime")}


def locations(data):
    result, seen = [], set()
    for row in data.get("location", []):
        ident = row.get("id")
        if not ident or ident in seen:
            continue
        try:
            coords(row.get("lat"), row.get("lon"))
        except ValueError:
            continue
        seen.add(ident)
        labels = list(dict.fromkeys(x for x in (row.get("country"), row.get("adm1"),
                                               row.get("adm2"), row.get("name")) if x))
        display = labels[1:] if row.get("country") == "中国" and len(labels) > 1 else labels
        result.append({"id": ident, "name": row.get("name"), "label": " · ".join(labels),
                       "display_label": " · ".join(display), "administration": " · ".join(x for x in display if x != row.get("name")),
                       "country": row.get("country"), "province": row.get("adm1"),
                       "city": row.get("adm2"), "latitude": number(row.get("lat")),
                       "longitude": number(row.get("lon")), "timezone": row.get("tz")})
    return result


def history(data, date):
    row = data.get("weatherDaily") or {}
    hours = data.get("weatherHourly") or []
    high, low = number(row.get("tempMax")), number(row.get("tempMin"))
    temperatures = [number(h.get("temp")) for h in hours]
    temperatures = [x for x in temperatures if x is not None]
    consistent = bool(row.get("date") == date and high is not None and low is not None
                      and low <= high and len(temperatures) >= 24
                      and abs(max(temperatures) - high) <= 2
                      and abs(min(temperatures) - low) <= 2)
    return {"date": row.get("date"), "temperature_max": high, "temperature_min": low,
            "consistent": consistent, "hour_count": len(temperatures)}
