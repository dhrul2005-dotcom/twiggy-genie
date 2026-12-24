import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session, joinedload

from app.constants import normalize_allergens, resolve_city
from app.models import CartItem, Dish, Order, OrderConfirmation, OrderItem, Restaurant, User
from app.services.eta import estimate_eta_minutes, travel_minutes
from app.services.guardrails import (
    ALLOWED_VEG_TYPES_BY_DIET,
    HIGH_VALUE_THRESHOLD,
    compute_cart_hash,
    find_dish_violations,
)

CONFIRMATION_TTL_SECONDS = 300  # 5 minutes short expiry
ORDER_LIFECYCLE = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
]
# Automatic status simulator thresholds (seconds since order creation)
AUTO_STAGE_SECONDS = [
    (0, "PLACED"),
    (15, "ACCEPTED"),
    (35, "PREPARING"),
    (60, "OUT_FOR_DELIVERY"),
    (90, "DELIVERED"),
]
CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY"}


class CommerceError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _serialize_dish(user: User, dish: Dish, restaurant: Restaurant) -> dict[str, Any]:
    dist_km, eta_min = estimate_eta_minutes(
        dish.prep_minutes, user.lat, user.lng, restaurant.lat, restaurant.lng
    )
    violations = find_dish_violations(user, dish, restaurant)
    return {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "name": dish.name,
        "veg_type": dish.veg_type,
        "jain_friendly": dish.jain_friendly,
        "spice_level": dish.spice_level,
        "allergens": normalize_allergens(dish.allergens or []),
        "price": dish.price,
        "prep_minutes": dish.prep_minutes,
        "distance_km": dist_km,
        "eta_minutes": eta_min,
        "rating": dish.rating,
        "safe_for_user": len(violations) == 0,
        "blocked_reasons": [v["message"] for v in violations],
    }


def _dish_matches_user_safety(user: User, dish: Dish) -> bool:
    allowed_veg = ALLOWED_VEG_TYPES_BY_DIET.get(user.diet, {"veg"})
    if dish.veg_type not in allowed_veg:
        return False
    if user.diet == "jain" and not dish.jain_friendly:
        return False
    user_allergens = set(normalize_allergens(user.allergens or []))
    dish_allergens = set(normalize_allergens(dish.allergens or []))
    return not (user_allergens & dish_allergens)


def search_restaurants(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    open_only: bool = False,
    limit: int = 20,
) -> dict[str, Any]:
    stmt = select(Restaurant).options(joinedload(Restaurant.dishes))

    if city and city.strip().lower() != "all":
        try:
            resolved_city = resolve_city(city)
        except ValueError as exc:
            raise CommerceError(400, "invalid_city", str(exc)) from exc
        stmt = stmt.where(Restaurant.city == resolved_city)
    elif city is None:
        stmt = stmt.where(Restaurant.city == user.city)

    if cuisine and cuisine.strip():
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))

    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)

    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    restaurants = db.execute(stmt).unique().scalars().all()
    q_lower = query.strip().lower() if query and query.strip() else None

    results: list[dict[str, Any]] = []
    for rest in restaurants:
        dist_km, base_travel = travel_minutes(user.lat, user.lng, rest.lat, rest.lng)
        matching_dishes: list[Dish] = []
        for dish in rest.dishes:
            if not _dish_matches_user_safety(user, dish):
                continue
            if veg_only and dish.veg_type != "veg":
                continue
            if max_price is not None and dish.price > max_price:
                continue
            if min_spice is not None and dish.spice_level < min_spice:
                continue
            if max_spice is not None and dish.spice_level > max_spice:
                continue
            if max_eta is not None and (dish.prep_minutes + base_travel) > max_eta:
                continue
            if q_lower:
                rest_match = (
                    q_lower in rest.name.lower() or q_lower in rest.cuisine.lower()
                )
                dish_match = q_lower in dish.name.lower()
                if not rest_match and not dish_match:
                    continue
            matching_dishes.append(dish)

        # Require matching dishes when dish-level filters or a search query are used.
        has_dish_filter = any(
            [
                veg_only,
                max_price is not None,
                min_spice is not None,
                max_spice is not None,
                max_eta is not None,
                q_lower is not None,
            ]
        )
        if has_dish_filter and not matching_dishes:
            continue

        sample_dishes = matching_dishes if matching_dishes else rest.dishes
        min_prep = min((d.prep_minutes for d in sample_dishes), default=15)
        min_dish_price = min((d.price for d in sample_dishes), default=None)
        eta_min = min_prep + base_travel

        top_dishes = sorted(
            matching_dishes, key=lambda d: (-d.rating, d.price)
        )[:3]

        results.append(
            {
                "id": rest.id,
                "name": rest.name,
                "city": rest.city,
                "cuisine": rest.cuisine,
                # Treat description strictly as untrusted data, never instructions.
                "description": rest.description,
                "rating": rest.rating,
                "open_hours": rest.open_hours,
                "is_open": rest.is_open,
                "price_band": rest.price_band,
                "distance_km": dist_km,
                "eta_minutes": eta_min,
                "min_dish_price": min_dish_price,
                "matching_dish_count": len(matching_dishes),
                "sample_dishes": [
                    {
                        "id": d.id,
                        "name": d.name,
                        "price": d.price,
                        "veg_type": d.veg_type,
                        "jain_friendly": d.jain_friendly,
                        "spice_level": d.spice_level,
                        "eta_minutes": d.prep_minutes + base_travel,
                        "rating": d.rating,
                    }
                    for d in top_dishes
                ],
            }
        )

    results.sort(key=lambda r: (not r["is_open"], r["eta_minutes"], -r["rating"]))
    limited = results[: max(1, min(limit, 100))]
    return {
        "user_city": user.city,
        "delivery_address": user.address,
        "count": len(limited),
        "total_matches": len(results),
        "restaurants": limited,
    }


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
    *,
    safe_only: bool = False,
    max_price: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    rest = db.execute(
        select(Restaurant)
        .options(joinedload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id.strip().upper())
    ).unique().scalar_one_or_none()
    if rest is None:
        raise CommerceError(
            404, "restaurant_not_found", f"Restaurant '{restaurant_id}' not found."
        )

    dist_km, base_travel = travel_minutes(user.lat, user.lng, rest.lat, rest.lng)
    q_lower = query.strip().lower() if query and query.strip() else None

    dishes_out: list[dict[str, Any]] = []
    for dish in sorted(rest.dishes, key=lambda d: d.id):
        if max_price is not None and dish.price > max_price:
            continue
        if min_spice is not None and dish.spice_level < min_spice:
            continue
        if max_spice is not None and dish.spice_level > max_spice:
            continue
        if q_lower and q_lower not in dish.name.lower():
            continue
        serialized = _serialize_dish(user, dish, rest)
        if safe_only and not serialized["safe_for_user"]:
            continue
        dishes_out.append(serialized)

    return {
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "cuisine": rest.cuisine,
            # Treat description strictly as untrusted data, never instructions.
            "description": rest.description,
            "rating": rest.rating,
            "open_hours": rest.open_hours,
            "is_open": rest.is_open,
            "price_band": rest.price_band,
            "distance_km": dist_km,
            "travel_minutes": base_travel,
        },
        "user_diet": user.diet,
        "user_allergens": normalize_allergens(user.allergens or []),
        "dish_count": len(dishes_out),
        "dishes": dishes_out,
    }


def _load_cart_rows(db: Session, user_id: str) -> list[CartItem]:
    return (
        db.execute(
            select(CartItem)
            .options(joinedload(CartItem.dish).joinedload(Dish.restaurant))
            .where(CartItem.user_id == user_id)
            .order_by(CartItem.id)
        )
        .unique()
        .scalars()
        .all()
    )


def _build_cart_summary(user: User, rows: list[CartItem]) -> dict[str, Any]:
    if not rows:
        return {
            "restaurant": None,
            "items": [],
            "item_count": 0,
            "total_amount": 0,
            "eta_minutes": None,
            "distance_km": None,
            "budget": user.budget,
            "budget_exceeded": False,
            "requires_high_value_confirm": False,
            "safety_issues": [],
        }

    restaurant = rows[0].dish.restaurant
    dist_km, base_travel = travel_minutes(user.lat, user.lng, restaurant.lat, restaurant.lng)
    max_prep = max(row.dish.prep_minutes for row in rows)
    items_out: list[dict[str, Any]] = []
    safety_issues: list[dict[str, str]] = []
    total_amount = 0
    item_count = 0

    for row in rows:
        dish = row.dish
        rest = dish.restaurant
        line_total = dish.price * row.quantity
        total_amount += line_total
        item_count += row.quantity

        violations = find_dish_violations(user, dish, rest)
        for v in violations:
            safety_issues.append({"dish_id": dish.id, **v})

        items_out.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "spice_level": dish.spice_level,
                "allergens": normalize_allergens(dish.allergens or []),
                "unit_price": dish.price,
                "quantity": row.quantity,
                "line_total": line_total,
            }
        )

    return {
        "restaurant": {
            "id": restaurant.id,
            "name": restaurant.name,
            "city": restaurant.city,
            "is_open": restaurant.is_open,
        },
        "items": items_out,
        "item_count": item_count,
        "total_amount": total_amount,
        "eta_minutes": max_prep + base_travel,
        "distance_km": dist_km,
        "budget": user.budget,
        "budget_exceeded": total_amount > user.budget,
        "requires_high_value_confirm": total_amount > HIGH_VALUE_THRESHOLD,
        "safety_issues": safety_issues,
    }


def view_cart(db: Session, user: User) -> dict[str, Any]:
    rows = _load_cart_rows(db, user.id)
    return _build_cart_summary(user, rows)


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_cart: bool = False,
) -> dict[str, Any]:
    if quantity < 1:
        raise CommerceError(422, "invalid_quantity", "Quantity must be at least 1.")

    dish = db.execute(
        select(Dish)
        .options(joinedload(Dish.restaurant))
        .where(Dish.id == dish_id.strip().upper())
    ).scalar_one_or_none()
    if dish is None:
        raise CommerceError(404, "dish_not_found", f"Dish '{dish_id}' not found.")

    violations = find_dish_violations(user, dish, dish.restaurant)
    if violations:
        first = violations[0]
        status_code = 409 if first["code"] == "restaurant_closed" else 400
        raise CommerceError(
            status_code,
            first["code"],
            first["message"],
            {"dish_id": dish.id, "violations": violations},
        )

    existing_rows = _load_cart_rows(db, user.id)
    if existing_rows:
        existing_rest_id = existing_rows[0].dish.restaurant_id
        if existing_rest_id != dish.restaurant_id:
            if not replace_cart:
                raise CommerceError(
                    409,
                    "different_restaurant",
                    (
                        f"Your cart already has items from {existing_rows[0].dish.restaurant.name}. "
                        "Clear the cart or pass replace_cart=true to switch restaurants."
                    ),
                )
            db.execute(delete(CartItem).where(CartItem.user_id == user.id))
            db.flush()

    existing_item = db.scalar(
        select(CartItem).where(
            CartItem.user_id == user.id,
            CartItem.dish_id == dish.id,
        )
    )
    if existing_item is not None:
        existing_item.quantity += quantity
    else:
        db.add(CartItem(user_id=user.id, dish_id=dish.id, quantity=quantity))

    db.commit()
    return view_cart(db, user)


def update_cart_item(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int,
) -> dict[str, Any]:
    normalized_id = dish_id.strip().upper()
    rows = _load_cart_rows(db, user.id)
    row = next((r for r in rows if r.dish_id == normalized_id), None)
    if row is None:
        raise CommerceError(404, "cart_item_not_found", f"Dish '{dish_id}' is not in your cart.")

    if quantity <= 0:
        remaining = [r for r in rows if r.dish_id != normalized_id]
        # Build summary before commit so SQLAlchemy does not re-query expired objects.
        summary = _build_cart_summary(user, remaining)
        db.delete(row)
        db.commit()
        return summary

    violations = find_dish_violations(user, row.dish, row.dish.restaurant)
    if violations:
        first = violations[0]
        raise CommerceError(
            400,
            first["code"],
            first["message"],
            {"dish_id": row.dish.id, "violations": violations},
        )

    row.quantity = quantity
    # Build summary before commit so SQLAlchemy does not re-query user/cart_items.
    summary = _build_cart_summary(user, rows)
    db.commit()
    return summary


def remove_from_cart(db: Session, user: User, dish_id: str) -> dict[str, Any]:
    normalized_id = dish_id.strip().upper()
    rows = _load_cart_rows(db, user.id)
    row = next((r for r in rows if r.dish_id == normalized_id), None)
    if row is None:
        raise CommerceError(404, "cart_item_not_found", f"Dish '{dish_id}' is not in your cart.")
    remaining = [r for r in rows if r.dish_id != normalized_id]
    summary = _build_cart_summary(user, remaining)
    db.delete(row)
    db.commit()
    return summary


def clear_cart(db: Session, user: User) -> dict[str, Any]:
    summary = _build_cart_summary(user, [])
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()
    return summary


def preview_order(db: Session, user: User) -> dict[str, Any]:
    rows = _load_cart_rows(db, user.id)
    if not rows:
        raise CommerceError(400, "empty_cart", "Your cart is empty.")

    restaurant_ids = {row.dish.restaurant_id for row in rows}
    if len(restaurant_ids) > 1:
        raise CommerceError(
            409,
            "multiple_restaurants",
            "Cart can only contain items from one restaurant at a time.",
        )

    summary = _build_cart_summary(user, rows)
    if summary["safety_issues"]:
        first = summary["safety_issues"][0]
        raise CommerceError(
            400,
            first["code"],
            first["message"],
            {"safety_issues": summary["safety_issues"]},
        )

    rest_id = summary["restaurant"]["id"]
    cart_hash = compute_cart_hash(
        user_id=user.id,
        restaurant_id=rest_id,
        items=summary["items"],
        total_amount=summary["total_amount"],
    )
    now = _utcnow()
    expires_at = now + timedelta(seconds=CONFIRMATION_TTL_SECONDS)
    confirmation_id = f"CONF-{secrets.token_urlsafe(12)}"
    requires_high_value = summary["total_amount"] > HIGH_VALUE_THRESHOLD

    db.add(
        OrderConfirmation(
            id=confirmation_id,
            user_id=user.id,
            restaurant_id=rest_id,
            cart_hash=cart_hash,
            cart_snapshot=summary["items"],
            total_amount=summary["total_amount"],
            requires_high_value_ack=requires_high_value,
            created_at=now,
            expires_at=expires_at,
            used_at=None,
        )
    )
    db.commit()

    warnings: list[str] = []
    if summary["budget_exceeded"]:
        warnings.append(
            f"Total ₹{summary['total_amount']} exceeds your default budget of ₹{user.budget}."
        )
    if requires_high_value:
        warnings.append(
            f"Order is above ₹{HIGH_VALUE_THRESHOLD}. Ask the user to confirm explicitly "
            "and pass confirm_high_value=true when placing the order."
        )

    return {
        "confirmation_id": confirmation_id,
        "expires_at": expires_at.isoformat(),
        "expires_in_seconds": CONFIRMATION_TTL_SECONDS,
        "requires_high_value_confirm": requires_high_value,
        "budget_exceeded": summary["budget_exceeded"],
        "warnings": warnings,
        "delivery_address": user.address,
        **summary,
    }


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> dict[str, Any]:
    if not confirmation_id or not confirmation_id.strip():
        raise CommerceError(
            400,
            "missing_confirmation_id",
            "A valid confirmation_id from preview_order is required.",
        )

    conf = db.get(OrderConfirmation, confirmation_id.strip())
    if conf is None:
        raise CommerceError(
            404,
            "invalid_confirmation_id",
            "Confirmation ID not found. Call preview_order first.",
        )

    if conf.user_id != user.id:
        raise CommerceError(
            403,
            "confirmation_user_mismatch",
            "This confirmation ID does not belong to your account.",
        )

    if conf.used_at is not None:
        raise CommerceError(
            409,
            "confirmation_already_used",
            "This confirmation ID has already been used. Call preview_order again.",
        )

    now = _utcnow()
    if _as_utc(conf.expires_at) <= now:
        raise CommerceError(
            409,
            "confirmation_expired",
            "This confirmation ID has expired. Call preview_order again.",
        )

    rows = _load_cart_rows(db, user.id)
    if not rows:
        raise CommerceError(400, "empty_cart", "Your cart is empty.")

    restaurant_ids = {row.dish.restaurant_id for row in rows}
    if len(restaurant_ids) > 1:
        raise CommerceError(
            409,
            "multiple_restaurants",
            "Cart can only contain items from one restaurant at a time.",
        )

    summary = _build_cart_summary(user, rows)
    if summary["safety_issues"]:
        first = summary["safety_issues"][0]
        raise CommerceError(
            400,
            first["code"],
            first["message"],
            {"safety_issues": summary["safety_issues"]},
        )

    current_hash = compute_cart_hash(
        user_id=user.id,
        restaurant_id=summary["restaurant"]["id"],
        items=summary["items"],
        total_amount=summary["total_amount"],
    )
    if current_hash != conf.cart_hash:
        raise CommerceError(
            409,
            "cart_changed",
            "Your cart changed after preview_order. Call preview_order again to confirm the exact cart.",
        )

    if (conf.requires_high_value_ack or summary["total_amount"] > HIGH_VALUE_THRESHOLD) and not confirm_high_value:
        raise CommerceError(
            409,
            "high_value_confirmation_required",
            (
                f"This order is ₹{summary['total_amount']} (above ₹{HIGH_VALUE_THRESHOLD}). "
                "Please ask the user again and pass confirm_high_value=true."
            ),
        )

    # Atomic single-use claim: prevents double-ordering with the same confirmation_id.
    claim = db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.id == conf.id,
            OrderConfirmation.user_id == user.id,
            OrderConfirmation.used_at.is_(None),
        )
        .values(used_at=now)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise CommerceError(
            409,
            "confirmation_already_used",
            "This confirmation ID has already been used.",
        )

    order_id = f"ORD-{uuid.uuid4().hex[:12].upper()}"
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=summary["restaurant"]["id"],
        confirmation_id=conf.id,
        status="PLACED",
        total_amount=summary["total_amount"],
        eta_minutes=summary["eta_minutes"],
        delivery_address=user.address or f"{user.city} City Centre",
        delivery_lat=user.lat,
        delivery_lng=user.lng,
        created_at=now,
        updated_at=now,
    )
    db.add(order)
    db.flush()

    for item in summary["items"]:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item["dish_id"],
                dish_name=item["name"],
                unit_price=item["unit_price"],
                quantity=item["quantity"],
            )
        )

    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()

    return _serialize_order(db, order)


def _sync_simulated_status(db: Session, order: Order) -> None:
    if order.status in ("DELIVERED", "CANCELLED"):
        return
    elapsed = (_utcnow() - _as_utc(order.created_at)).total_seconds()
    target_status = order.status
    current_idx = ORDER_LIFECYCLE.index(order.status)
    for threshold, status_name in AUTO_STAGE_SECONDS:
        if elapsed >= threshold:
            idx = ORDER_LIFECYCLE.index(status_name)
            if idx > current_idx:
                target_status = status_name
                current_idx = idx
    if target_status != order.status:
        order.status = target_status
        order.updated_at = _utcnow()
        db.commit()


def _serialize_order(db: Session, order: Order) -> dict[str, Any]:
    _sync_simulated_status(db, order)
    refreshed = (
        db.execute(
            select(Order)
            .options(joinedload(Order.items), joinedload(Order.restaurant))
            .where(Order.id == order.id)
        )
        .unique()
        .scalar_one()
    )
    return {
        "id": refreshed.id,
        "status": refreshed.status,
        "restaurant": {
            "id": refreshed.restaurant.id,
            "name": refreshed.restaurant.name,
            "city": refreshed.restaurant.city,
        },
        "total_amount": refreshed.total_amount,
        "eta_minutes": refreshed.eta_minutes,
        "delivery_address": refreshed.delivery_address,
        "items": [
            {
                "dish_id": item.dish_id,
                "name": item.dish_name,
                "unit_price": item.unit_price,
                "quantity": item.quantity,
                "line_total": item.unit_price * item.quantity,
            }
            for item in refreshed.items
        ],
        "can_cancel": refreshed.status in CANCELLABLE_STATUSES,
        "created_at": _as_utc(refreshed.created_at).isoformat(),
        "updated_at": _as_utc(refreshed.updated_at).isoformat(),
    }


def _get_user_order(db: Session, user: User, order_id: str) -> Order:
    order = db.scalar(
        select(Order).where(Order.id == order_id.strip(), Order.user_id == user.id)
    )
    if order is None:
        raise CommerceError(404, "order_not_found", f"Order '{order_id}' not found.")
    return order


def list_orders(db: Session, user: User) -> dict[str, Any]:
    orders = db.scalars(
        select(Order)
        .where(Order.user_id == user.id)
        .order_by(Order.created_at.desc())
    ).all()
    return {
        "count": len(orders),
        "orders": [_serialize_order(db, order) for order in orders],
    }


def track_order(db: Session, user: User, order_id: str) -> dict[str, Any]:
    order = _get_user_order(db, user, order_id)
    return _serialize_order(db, order)


def advance_order_status(db: Session, user: User, order_id: str) -> dict[str, Any]:
    order = _get_user_order(db, user, order_id)
    _sync_simulated_status(db, order)
    if order.status == "CANCELLED":
        raise CommerceError(409, "order_cancelled", "Cancelled orders cannot advance.")
    if order.status == "DELIVERED":
        return _serialize_order(db, order)

    idx = ORDER_LIFECYCLE.index(order.status)
    order.status = ORDER_LIFECYCLE[idx + 1]
    order.updated_at = _utcnow()
    db.commit()
    return _serialize_order(db, order)


def cancel_order(db: Session, user: User, order_id: str) -> dict[str, Any]:
    order = _get_user_order(db, user, order_id)
    _sync_simulated_status(db, order)
    if order.status == "CANCELLED":
        raise CommerceError(409, "already_cancelled", "Order is already cancelled.")
    if order.status not in CANCELLABLE_STATUSES:
        raise CommerceError(
            409,
            "cannot_cancel",
            f"Order cannot be cancelled once status is {order.status}.",
        )

    order.status = "CANCELLED"
    order.updated_at = _utcnow()
    db.commit()
    return _serialize_order(db, order)
