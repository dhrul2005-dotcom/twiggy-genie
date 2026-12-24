from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.security import get_current_user
from app.services.commerce import (
    CommerceError,
    add_to_cart,
    advance_order_status,
    cancel_order,
    clear_cart,
    get_menu,
    list_orders,
    place_order,
    preview_order,
    remove_from_cart,
    search_restaurants,
    track_order,
    update_cart_item,
    view_cart,
)

router = APIRouter(prefix="/api", tags=["commerce"])


class AddToCartRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart: bool = False


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=64)
    confirm_high_value: bool = False


def _raise_http(exc: CommerceError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, **exc.details},
    ) from exc


@router.get("/restaurants")
def api_search_restaurants(
    q: str | None = Query(default=None, description="Search restaurant, cuisine, or dish name"),
    city: str | None = Query(default=None, description="City name or 'all' (defaults to your city)"),
    cuisine: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    max_price: int | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, ge=1),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    open_only: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return search_restaurants(
            db,
            user,
            query=q,
            city=city,
            cuisine=cuisine,
            veg_only=veg_only,
            max_price=max_price,
            min_rating=min_rating,
            max_eta=max_eta,
            min_spice=min_spice,
            max_spice=max_spice,
            open_only=open_only,
            limit=limit,
        )
    except CommerceError as exc:
        _raise_http(exc)


@router.get("/restaurants/{restaurant_id}/menu")
def api_get_menu(
    restaurant_id: str,
    safe_only: bool = Query(default=False),
    max_price: int | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    q: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return get_menu(
            db,
            user,
            restaurant_id,
            safe_only=safe_only,
            max_price=max_price,
            min_spice=min_spice,
            max_spice=max_spice,
            query=q,
        )
    except CommerceError as exc:
        _raise_http(exc)


@router.get("/cart")
def api_view_cart(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return view_cart(db, user)


@router.post("/cart/items")
def api_add_to_cart(
    payload: AddToCartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return add_to_cart(
            db,
            user,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
            replace_cart=payload.replace_cart,
        )
    except CommerceError as exc:
        _raise_http(exc)


@router.patch("/cart/items/{dish_id}")
def api_update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return update_cart_item(db, user, dish_id=dish_id, quantity=payload.quantity)
    except CommerceError as exc:
        _raise_http(exc)


@router.delete("/cart/items/{dish_id}")
def api_remove_from_cart(
    dish_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return remove_from_cart(db, user, dish_id=dish_id)
    except CommerceError as exc:
        _raise_http(exc)


@router.delete("/cart")
def api_clear_cart(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return clear_cart(db, user)


@router.post("/orders/preview")
def api_preview_order(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return preview_order(db, user)
    except CommerceError as exc:
        _raise_http(exc)


@router.post("/orders")
def api_place_order(
    payload: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return place_order(
            db,
            user,
            confirmation_id=payload.confirmation_id,
            confirm_high_value=payload.confirm_high_value,
        )
    except CommerceError as exc:
        _raise_http(exc)


@router.get("/orders")
def api_list_orders(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return list_orders(db, user)


@router.get("/orders/{order_id}")
def api_track_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return track_order(db, user, order_id)
    except CommerceError as exc:
        _raise_http(exc)


@router.post("/orders/{order_id}/advance")
def api_advance_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return advance_order_status(db, user, order_id)
    except CommerceError as exc:
        _raise_http(exc)


@router.post("/orders/{order_id}/cancel")
def api_cancel_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    try:
        return cancel_order(db, user, order_id)
    except CommerceError as exc:
        _raise_http(exc)
