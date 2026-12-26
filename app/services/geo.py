"""Cities, distances and travel time."""

import math

# City centres. A user who gives only a city is treated as being at its centre.
CITY_CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
CITY_ALIASES = {"bangalore": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi", "madras": "Chennai"}

RIDER_SPEED_KMH = 25  # average speed of a delivery bike in city traffic
MIN_TRAVEL_MINUTES = 2


def normalise_city(name: str) -> str | None:
    key = name.strip().lower()
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    return next((city for city in CITY_CENTRES if city.lower() == key), None)


def distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line distance on the globe (haversine formula)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def travel_minutes(km: float) -> int:
    return max(MIN_TRAVEL_MINUTES, math.ceil(km / RIDER_SPEED_KMH * 60))
