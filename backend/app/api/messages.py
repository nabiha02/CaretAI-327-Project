"""API routes for saved patient, caregiver, and assistant messages."""

from typing import Annotated, List
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException

from app.core.auth import current_user
from app.database.client import database_connection
from app.schemas.auth import AuthUser
from app.schemas.message import MessageCreate, MessageResponse, MessageListItem
from app.services.storage import get_visit, insert_message, list_messages

router = APIRouter(prefix="/messages", tags=["messages"])
CurrentUser = Annotated[AuthUser, Depends(current_user)]


@router.post("/", response_model=MessageResponse, status_code=201)
def create_message(message: MessageCreate, user: CurrentUser):
    """Create a message associated with an existing visit."""
    try:
        with database_connection() as connection:
            if get_visit(connection, message.visit_id, owner_id=user.id) is None:
                raise HTTPException(status_code=404, detail="Visit not found")
            return insert_message(connection, message.visit_id, message.author, message.text)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not save the message") from exc


@router.get("/", response_model=List[MessageListItem])
def list_saved_messages(user: CurrentUser, visit_id: UUID | None = None):
    """List messages, optionally filtered by visit ID."""
    try:
        with database_connection() as connection:
            if visit_id is not None and get_visit(connection, visit_id, owner_id=user.id) is None:
                raise HTTPException(status_code=404, detail="Visit not found")
            return list_messages(connection, visit_id, owner_id=user.id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not load messages") from exc
