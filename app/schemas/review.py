# app/schemas/review.py
from datetime import datetime
from pydantic import Field
from app.schemas.base import CamelBaseModel


class ReviewCreateRequest(CamelBaseModel):
    course_id: int
    enrollment_id: int
    rating: float = Field(..., ge=1.0, le=5.0, description="Rating between 1.0 and 5.0")
    comment: str | None = None


class ReviewDTO(CamelBaseModel):
    id: int
    user_id: int
    course_id: int
    rating: float
    comment: str | None = None
    author: str
    created_at: datetime
    updated_at: datetime


class RatingSummaryResponse(CamelBaseModel):
    average_rating: float
    total_reviews: int
    course_id: int

