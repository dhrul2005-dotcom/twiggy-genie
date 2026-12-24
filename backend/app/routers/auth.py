import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.constants import CITY_CENTRES, resolve_address_and_coords
from app.database import get_db
from app.models import AuthToken, User
from app.schemas import (
    AuthResponse,
    EvalTokenRequest,
    EvalTokenResponse,
    LoginRequest,
    ProfileUpdateRequest,
    SignupRequest,
    UserProfileResponse,
)
from app.security import (
    create_auth_token,
    get_auth_token_record,
    get_current_user,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/api", tags=["auth & profile"])


@router.post(
    "/auth/signup",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> AuthResponse:
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    address, lat, lng = resolve_address_and_coords(
        payload.city, payload.address, payload.lat, payload.lng
    )
    user = User(
        id=f"U-{uuid.uuid4().hex}",
        email=payload.email,
        password_hash=hash_password(payload.password),
        name=payload.name,
        city=payload.city,
        address=address,
        lat=lat,
        lng=lng,
        diet=payload.diet,
        allergens=payload.allergens,
        budget=payload.budget,
        is_eval=False,
    )
    db.add(user)
    db.flush()

    raw_token = create_auth_token(db, user)
    db.commit()
    db.refresh(user)

    return AuthResponse(token=raw_token, user=UserProfileResponse.model_validate(user))


@router.post("/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None or user.is_eval or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    raw_token = create_auth_token(db, user)
    db.commit()

    return AuthResponse(token=raw_token, user=UserProfileResponse.model_validate(user))


@router.post("/auth/logout")
def logout(
    token_row: AuthToken = Depends(get_auth_token_record),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    db.delete(token_row)
    db.commit()
    return {"status": "logged_out"}


@router.get("/profile", response_model=UserProfileResponse)
def get_profile(user: User = Depends(get_current_user)) -> UserProfileResponse:
    return UserProfileResponse.model_validate(user)


@router.patch("/profile", response_model=UserProfileResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    fields_set = payload.model_fields_set

    if "name" in fields_set and payload.name is not None:
        user.name = payload.name

    city_changed = "city" in fields_set and payload.city is not None and payload.city != user.city
    if city_changed and payload.city is not None:
        user.city = payload.city
        # If city changes and user didn't supply a new address/coords, use the new city centre.
        if "address" not in fields_set or not payload.address:
            user.address = f"{user.city} City Centre"
        if "lat" not in fields_set or payload.lat is None or payload.lng is None:
            user.lat, user.lng = CITY_CENTRES[user.city]

    if "address" in fields_set:
        user.address = (
            payload.address.strip()
            if payload.address and payload.address.strip()
            else f"{user.city} City Centre"
        )

    if "lat" in fields_set and "lng" in fields_set:
        if payload.lat is None and payload.lng is None:
            user.lat, user.lng = CITY_CENTRES[user.city]
        elif payload.lat is not None and payload.lng is not None:
            user.lat = payload.lat
            user.lng = payload.lng

    if "diet" in fields_set and payload.diet is not None:
        user.diet = payload.diet

    if "allergens" in fields_set and payload.allergens is not None:
        user.allergens = payload.allergens

    if "budget" in fields_set and payload.budget is not None:
        user.budget = payload.budget

    db.commit()
    db.refresh(user)
    return UserProfileResponse.model_validate(user)


@router.post("/eval/token", response_model=EvalTokenResponse)
def create_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    user_id = f"E-{uuid.uuid4().hex}"
    address, lat, lng = resolve_address_and_coords(
        payload.city, payload.address, payload.lat, payload.lng
    )
    user = User(
        id=user_id,
        email=f"{user_id.lower()}@twiggy.eval",
        password_hash=hash_password(secrets.token_urlsafe(32)),
        name="Eval User",
        city=payload.city,
        address=address,
        lat=lat,
        lng=lng,
        diet=payload.diet,
        allergens=payload.allergens,
        budget=payload.budget,
        is_eval=True,
    )
    db.add(user)
    db.flush()

    raw_token = create_auth_token(db, user, expires_days=1)
    db.commit()
    return EvalTokenResponse(token=raw_token)
