"""QWeather service constants."""
DOMAIN = "qweather_service"
VERSION = "0.1.3"
MONTH_LIMIT = 45_000
WARN_LIMIT = 40_000
# All durations are seconds. GeoAPI results are never persistently cached.
TTL = {"current": 900, "daily": 7200, "hourly": 3600, "alerts": 600,
       "air": 3600, "minutely": 300, "history": 21600, "indices": 21600,
       "sun": 21600, "finance": 3600, "stats": 3600}
DEFAULT_PARTS = ("current", "daily", "hourly", "air", "alerts")
WEATHER_PARTS = DEFAULT_PARTS + ("minutely", "history", "indices", "sun")
ATTRIBUTION = "QWeather · https://developer.qweather.com/attribution.html"
