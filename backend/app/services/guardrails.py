import hashlib
import json

from app.constants import normalize_allergens
from app.models import Dish, Restaurant, User

HIGH_VALUE_THRESHOLD = 2000

ALLOWED_VEG_TYPES_BY_DIET: dict[str, set[str]] = {
    "veg": {"veg"},
    "jain": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}


def find_dish_violations(
    user: User,
    dish: Dish,
    restaurant: Restaurant,
) -> list[dict[str, str]]:
    """Return every safety rule violated by adding/ordering this dish for this user."""
    violations: list[dict[str, str]] = []

    if not restaurant.is_open:
        violations.append(
            {
                "code": "restaurant_closed",
                "message": f"{restaurant.name} is currently closed and cannot take orders.",
            }
        )

    allowed_veg = ALLOWED_VEG_TYPES_BY_DIET.get(user.diet, {"veg"})
    if dish.veg_type not in allowed_veg:
        violations.append(
            {
                "code": "diet_violation",
                "message": (
                    f"{dish.name} is {dish.veg_type}, which breaks your {user.diet} diet."
                ),
            }
        )
    elif user.diet == "jain" and not dish.jain_friendly:
        violations.append(
            {
                "code": "diet_violation",
                "message": f"{dish.name} is not Jain-friendly.",
            }
        )

    user_allergens = set(normalize_allergens(user.allergens or []))
    dish_allergens = set(normalize_allergens(dish.allergens or []))
    matched = sorted(user_allergens & dish_allergens)
    if matched:
        joined = ", ".join(matched)
        violations.append(
            {
                "code": "allergen_violation",
                "message": (
                    f"{dish.name} contains allergen(s) you avoid: {joined}."
                ),
            }
        )

    return violations


def compute_cart_hash(
    user_id: str,
    restaurant_id: str,
    items: list[dict],
    total_amount: int,
) -> str:
    """Create a deterministic SHA-256 hash tied to the user, restaurant, exact items, and total."""
    normalized_items = sorted(
        (
            {
                "dish_id": item["dish_id"],
                "quantity": item["quantity"],
                "unit_price": item["unit_price"],
            }
            for item in items
        ),
        key=lambda x: x["dish_id"],
    )
    payload = {
        "user_id": user_id,
        "restaurant_id": restaurant_id,
        "total_amount": total_amount,
        "items": normalized_items,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
