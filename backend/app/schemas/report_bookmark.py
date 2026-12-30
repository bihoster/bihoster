from typing import Optional

from pydantic import BaseModel, ConfigDict

from app.schemas.types import UtcDatetime


class BookmarkCreate(BaseModel):
    name: str
    state: str
    is_default: bool = False


class BookmarkUpdate(BaseModel):
    """So muda o que vier no pedido."""

    name: Optional[str] = None
    state: Optional[str] = None
    is_default: Optional[bool] = None


class BookmarkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    state: str
    is_default: bool
    created_at: UtcDatetime
