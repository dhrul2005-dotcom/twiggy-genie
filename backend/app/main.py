from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from starlette.routing import Route

from app.config import get_allowed_origins
from app.database import get_db
from app.mcp_server import authed_mcp_app, mcp
from app.models import Dish, Restaurant
from app.routers.auth import router as auth_router
from app.routers.chat import router as chat_router
from app.routers.commerce import router as commerce_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie API", version="0.5.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(commerce_router)
app.include_router(chat_router)

# Serve MCP Streamable HTTP directly on both /mcp and /mcp/ (avoids 307 redirect on POST /mcp).
app.router.routes.append(Route("/mcp", endpoint=authed_mcp_app, include_in_schema=False))
app.router.routes.append(Route("/mcp/", endpoint=authed_mcp_app, include_in_schema=False))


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
