import math

EARTH_RADIUS_KM = 6371.0
MINUTES_PER_KM = 3.0  # ~20 km/h city delivery average
MIN_TRAVEL_MINUTES = 5


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(EARTH_RADIUS_KM * c, 2)


def travel_minutes(lat1: float, lng1: float, lat2: float, lng2: float) -> tuple[float, int]:
    dist_km = haversine_km(lat1, lng1, lat2, lng2)
    minutes = max(MIN_TRAVEL_MINUTES, math.ceil(dist_km * MINUTES_PER_KM))
    return dist_km, minutes


def estimate_eta_minutes(
    prep_minutes: int,
    user_lat: float,
    user_lng: float,
    rest_lat: float,
    rest_lng: float,
) -> tuple[float, int]:
    dist_km, travel = travel_minutes(user_lat, user_lng, rest_lat, rest_lng)
    return dist_km, prep_minutes + travel
