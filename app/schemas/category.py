# app/schemas/category.py
from typing import Any

from pydantic import model_validator

from app.schemas.base import CamelBaseModel


class CategoryBase(CamelBaseModel):
    id: int | None = None
    name: str
    description: str | None = None
    slug: str | None = None


class CategoryCreate(CategoryBase):
    parent_id: int | None = None


class CategoryUpdate(CamelBaseModel):
    id: int
    name: str | None = None
    description: str | None = None
    parent_id: int | None = None


class CategoryResponse(CategoryBase):
    id: int
    parent_id: int | None = None
    total_courses: int = 0
    subcategories: list["CategoryResponse"] = []
