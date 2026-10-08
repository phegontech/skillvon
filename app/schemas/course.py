#  app/schemas/course.py
from datetime import datetime
from decimal import Decimal
from typing import Any
from pydantic import Field, computed_field, model_validator
from app.schemas.base import CamelBaseModel
from app.enums.enum import CourseStatus, ContentType, ResourceType
from app.schemas.category import CategoryBase

from app.schemas.review import ReviewDTO


# --- LINK SCHEMAS ---
class LinkCreate(CamelBaseModel):
    lecture_id: int
    title: str
    url: str


class LinkSchema(CamelBaseModel):
    id: int
    title: str
    url: str


# --- RESOURCE SCHEMAS ---
class ResourceSchema(CamelBaseModel):
    id: int
    title: str
    resource_type: ResourceType
    file_url: str
    file_extension: str | None = None


# LECTURE SCHEMAS
class LectureCreate(CamelBaseModel):
    section_id: int
    title: str
    content_type: ContentType
    content_url: str | None = None
    video_id: str | None = None
    is_preview: bool = False
    duration_seconds: int = 0
    duration_string: str | None = None


class LectureUpdate(CamelBaseModel):
    id: int
    title: str | None = None
    content_type: ContentType | None = None
    content_url: str | None = None
    video_id: str | None = None
    is_preview: bool | None = None
    duration_seconds: int | None = None
    duration_string: str | None = None


class LectureResponse(CamelBaseModel):
    id: int
    title: str
    content_type: ContentType
    content_url: str | None = None
    video_id: str | None = None
    position: int
    is_preview: bool
    duration_seconds: int
    duration_string: str | None = None
    resources: list[ResourceSchema] = []
    links: list[LinkSchema] = []
    youtube_playlist_item_id: str | None = None


class ManualYouTubeLectureUpdate(CamelBaseModel):
    id: int
    content_type: ContentType = ContentType.VIDEO
    content_url: str | None = None
    video_id: str | None = None
    youtube_playlist_item_id: str | None = None
    duration_seconds: int = 0


# COURSES SCHEMAS
class CourseBase(CamelBaseModel):
    title: str
    subtitle: str | None = None
    description: str | None = None
    cover_image_url: str | None = None
    price: Decimal = Decimal("0.00")
    is_free: bool = False
    youtube_playlist_id: str | None = None


class CourseSummaryResponse(CourseBase):
    id: int
    instructor_id: int
    average_rating: float
    total_reviews: int
    total_enrollments: int
    slug: str
    promotional_video_url: str | None = None
    is_bestseller: bool
    status: CourseStatus
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="before")
    @classmethod
    def extract_instructor_name(cls, data: Any) -> Any:
        """Extracts instructor_name from ORM model or dict before validation."""
        if hasattr(data, "instructor") and data.instructor:
            first = getattr(data.instructor, "first_name", "") or ""
            last = getattr(data.instructor, "last_name", "") or ""
            full_name = f"{first} {last}".strip()

            if isinstance(data, dict):
                data["instructor_name"] = full_name
            else:
                setattr(data, "instructor_name", full_name)
        return data


class CourseDetailResponse(CourseSummaryResponse):
    sections: list[SectionLectureResponse] = []
    categories: list[CategoryBase] = []


class CourseCreate(CamelBaseModel):
    title: str = Field(..., max_length=90)
    subtitle: str | None = Field(None, max_length=160)
    description: str | None = None
    price: Decimal = Decimal("0.00")
    is_free: bool = False
    category_ids: list[int]


class CourseUpdate(CamelBaseModel):
    id: int
    title: str | None = Field(None, max_length=90)
    subtitle: str | None = Field(None, max_length=160)
    description: str | None = None
    price: Decimal | None = None
    is_free: bool | None = None
    status: CourseStatus | None = None
    category_ids: list[int] | None = None
    youtube_playlist_id: str | None = None
    promotional_video_url: str | None = None


# SECTION SCHEMA
class SectionCreate(CamelBaseModel):
    course_id: int
    title: str


class SectionUpdate(CamelBaseModel):
    id: int
    title: str | None = None


class SectionLectureResponse(CamelBaseModel):
    id: int
    course_id: int
    title: str
    position: int
    duration_seconds: int
    duration_string: str | None = None
    lectures: list[LectureResponse] = []


class SectionResponse(CamelBaseModel):
    id: int
    course_id: int
    title: str
    position: int
    duration_seconds: int
    duration_string: str | None = None


# COUPON SCHEMAS
class CouponResponse(CamelBaseModel):
    id: int
    code: str
    discount_percentage: Decimal
    is_active: bool
    expiration_date: datetime | None = None
    applicable_course_id: int
