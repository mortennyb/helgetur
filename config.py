"""Configuration constants for the Helgetur weekend trip planner."""

# Bergen (home base)
BERGEN_LAT = 60.39
BERGEN_LON = 5.32

# MET Norway API
LOCATION_FORECAST_URL = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
OCEAN_FORECAST_URL = "https://api.met.no/weatherapi/oceanforecast/2.0/complete"
USER_AGENT = "Helgetur/1.0 (weekend-trip-planner; contact@helgetur.local)"

# Cache
CACHE_TTL_SECONDS = 3600  # 1 hour

# Scoring weights (out of 100) — sun is king
WEIGHT_CLOUD = 35   # sunshine is the dominant factor
WEIGHT_PRECIP = 25
WEIGHT_TEMP = 18
WEIGHT_WIND = 12
WEIGHT_UV = 10

# Temperature preferences (Celsius)
IDEAL_TEMP_MIN = 18
IDEAL_TEMP_MAX = 24
MIN_SWIM_SEA_TEMP = 16.0
MIN_SWIM_AIR_TEMP = 20.0

# Weekend weighting
SATURDAY_WEIGHT = 0.55
SUNDAY_WEIGHT = 0.45

# Daytime hours (local time, UTC+1 winter / UTC+2 summer)
DAYTIME_START_HOUR = 8
DAYTIME_END_HOUR = 21

# Directions from Bergen (bearing ranges in degrees)
DIRECTIONS = {
    "North": (337.5, 22.5),
    "Northeast": (22.5, 67.5),
    "East": (67.5, 112.5),
    "Southeast": (112.5, 157.5),
    "South": (157.5, 202.5),
    "Southwest": (202.5, 247.5),
}
