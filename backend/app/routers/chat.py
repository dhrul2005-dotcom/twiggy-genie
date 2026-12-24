from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.security import bearer_scheme, get_current_user
from app.services.genie_agent import run_genie_chat

router = APIRouter(prefix="/api", tags=["genie chat"])


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    pending_preview: dict[str, Any] | None = None


@router.post("/chat")
async def api_genie_chat(
    payload: ChatRequest,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw_token = credentials.credentials if credentials else ""
    try:
        return await run_genie_chat(
            db=db,
            user=user,
            raw_token=raw_token,
            messages=[m.model_dump() for m in payload.messages],
            pending_preview=payload.pending_preview,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
