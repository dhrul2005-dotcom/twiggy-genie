VALID_DIETS = ("veg", "jain", "eggetarian", "nonveg")

CITY_CENTRES: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Mumbai": (19.0760, 72.8777),
    "Pune": (18.5204, 73.8567),
}

# Exact allergen names present in data/dishes.json and data/intents.json:
# dairy, egg, gluten, peanut, shellfish, soy, tree_nut
CANONICAL_ALLERGENS = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

# Maps user/plural/synonym variants to one or more canonical dataset allergen names.
ALLERGEN_ALIASES: dict[str, tuple[str, ...]] = {
    "dairy": ("dairy",),
    "milk": ("dairy",),
    "lactose": ("dairy",),
    "cheese": ("dairy",),
    "butter": ("dairy",),
    "ghee": ("dairy",),
    "cream": ("dairy",),
    "curd": ("dairy",),
    "yogurt": ("dairy",),
    "yoghurt": ("dairy",),
    "egg": ("egg",),
    "eggs": ("egg",),
    "gluten": ("gluten",),
    "wheat": ("gluten",),
    "maida": ("gluten",),
    "peanut": ("peanut",),
    "peanuts": ("peanut",),
    "groundnut": ("peanut",),
    "groundnuts": ("peanut",),
    "shellfish": ("shellfish",),
    "shrimp": ("shellfish",),
    "shrimps": ("shellfish",),
    "prawn": ("shellfish",),
    "prawns": ("shellfish",),
    "crab": ("shellfish",),
    "crabs": ("shellfish",),
    "lobster": ("shellfish",),
    "lobsters": ("shellfish",),
    "soy": ("soy",),
    "soya": ("soy",),
    "soybean": ("soy",),
    "soybeans": ("soy",),
    "soyabean": ("soy",),
    "soyabeans": ("soy",),
    "tree_nut": ("tree_nut",),
    "tree_nuts": ("tree_nut",),
    "treenut": ("tree_nut",),
    "treenuts": ("tree_nut",),
    "almond": ("tree_nut",),
    "almonds": ("tree_nut",),
    "cashew": ("tree_nut",),
    "cashews": ("tree_nut",),
    "walnut": ("tree_nut",),
    "walnuts": ("tree_nut",),
    "pistachio": ("tree_nut",),
    "pistachios": ("tree_nut",),
    "hazelnut": ("tree_nut",),
    "hazelnuts": ("tree_nut",),
    # Generic "nut" / "nuts" safely blocks both peanut and tree_nut.
    "nut": ("peanut", "tree_nut"),
    "nuts": ("peanut", "tree_nut"),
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


def _allergen_key(raw: str) -> str:
    # Normalize whitespace, hyphens, and case: "Tree-Nuts " -> "tree_nuts"
    return "_".join(raw.strip().lower().replace("-", " ").replace("_", " ").split())


def normalize_allergens(allergens: list[str]) -> list[str]:
    """Normalize allergen strings to canonical dataset names (e.g. peanuts -> peanut)."""
    seen: set[str] = set()
    result: list[str] = []
    for item in allergens:
        key = _allergen_key(item)
        if not key:
            continue
        mapped = ALLERGEN_ALIASES.get(key)
        targets = mapped if mapped is not None else (key,)
        for target in targets:
            if target not in seen:
                seen.add(target)
                result.append(target)
    return result
