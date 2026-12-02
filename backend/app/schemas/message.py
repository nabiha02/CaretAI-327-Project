"""Pydantic schemas for patient messages."""

from uuid import UUID
from pydantic import BaseModel, Field


class MessageBase(BaseModel):
    visit_id: UUID
    author: str = Field(..., pattern="^(CARETAI|Patient|Caregiver|Doctor)$")
    text: str = Field(..., min_length=1)


class MessageCreate(MessageBase):
    pass


class MessageResponse(MessageBase):
    id: UUID
    created_at: str

    model_config = {"from_attributes": True}


class MessageListItem(BaseModel):
    id: UUID
    visit_id: UUID
    author: str
    text: str
    created_at: str

    model_config = {"from_attributes": True}
