VALID_DIETS = ("veg", "jain", "eggetarian", "nonveg")

CITY_CENTRES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Mumbai": (19.0760, 72.8777),
    "Pune": (18.5204, 73.8567),
}

_CITY_LOOKUP = {city.lower(): city for city in CITY_CENTRES}


def resolve_city(city: str) -> str:
    cleaned = city.strip().lower()
    canonical = _CITY_LOOKUP.get(cleaned)
    if not canonical:
        supported = ", ".join(sorted(CITY_CENTRES))
        raise ValueError(f"Unsupported city '{city}'. Choose one of: {supported}.")
    return canonical


def resolve_address_and_coords(
    city: str,
    address: str | None,
    lat: float | None,
    lng: float | None,
) -> tuple[str, float, float]:
    """Default missing address or coordinates to the city centre (RULES.md)."""
    if (lat is None) != (lng is None):
        raise ValueError("Provide both lat and lng, or leave both empty.")

    centre_lat, centre_lng = CITY_CENTRES[city]
    final_address = address.strip() if address and address.strip() else f"{city} City Centre"
    final_lat = centre_lat if lat is None else lat
    final_lng = centre_lng if lng is None else lng
    return final_address, final_lat, final_lng


def normalize_allergens(allergens: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in allergens:
        cleaned = item.strip().lower()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result
