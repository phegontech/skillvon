# app/schemas/cart.py

from datetime import datetime
from decimal import Decimal
from typing import List
from pydantic import Field

from app.schemas.base import CamelBaseModel


class CartItemResponse(CamelBaseModel):
    id: int
    title: str
    slug: str
    price: Decimal = Field(default=Decimal("0.00"))
    promo_price: Decimal = Field(default=Decimal("0.00"))
    is_promo_active: bool = False
    cover_image_url: str | None = None
    is_free: bool = False


class CartResponse(CamelBaseModel):
    id: int
    user_id: int
    courses: List[CartItemResponse] = []
    total_amount: Decimal = Field(default=Decimal("0.00"))
    updated_at: datetime | None = None
