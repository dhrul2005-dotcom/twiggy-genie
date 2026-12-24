from fastapi import Depends, FastAPI
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Dish, Restaurant
from app.routers.auth import router as auth_router
from app.routers.commerce import router as commerce_router

app = FastAPI(title="Twiggy Genie API", version="0.3.0")
app.include_router(auth_router)
app.include_router(commerce_router)


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "twiggy-genie", "status": "ok"}


@app.get("/health")
def health(db: Session = Depends(get_db)) -> dict[str, object]:
    db.execute(text("SELECT 1"))
    restaurant_count = db.scalar(select(func.count()).select_from(Restaurant)) or 0
    dish_count = db.scalar(select(func.count()).select_from(Dish)) or 0
    return {
        "status": "ok",
        "database": "connected",
        "restaurants": restaurant_count,
        "dishes": dish_count,
    }
