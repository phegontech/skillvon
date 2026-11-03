#  app/schemas/course.py
from datetime import datetime
from decimal import Decimal
from typing import Any
from pydantic import Field, model_validator
from app.schemas.base import CamelBaseModel
from app.enums.enum import CourseStatus, ContentType, ResourceType
from app.schemas.category import CategoryBase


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
    is_preview: bool = False
    duration_seconds: int | None = 0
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
    position: int | None = None
    section_id: int | None = None


class LectureResponse(CamelBaseModel):
    id: int
    title: str
    content_type: ContentType
    content_url: str | None = None
    available_resolutions: list[str] = []
    subtitles: dict[str, str] = {}
    video_id: str | None = None
    position: int
    is_preview: bool
    duration_seconds: int | None = 0
    duration_string: str | None = None
    resources: list[ResourceSchema] = []
    links: list[LinkSchema] = []




# COURSES SCHEMAS
class CourseBase(CamelBaseModel):
    title: str
    subtitle: str | None = None
    description: str | None = None
    cover_image_url: str | None = None
    price: Decimal = Decimal("0.00")          # Original / Current base price
    promo_price: Decimal = Decimal("0.00")    # Slashed promotional price
    is_promo_active: bool = False             # Flag indicating if promo is live
    is_free: bool = False


class CourseSummaryResponse(CourseBase):
    id: int
    instructor_id: int
    average_rating: float
    total_lectures: int
    total_sections:int
    total_enrollments: int
    total_reviews: int
    duration_seconds: int | None = 0
    duration_string: str | None = None
    slug: str
    promotional_video_url: str | None = None
    is_bestseller: bool
    is_cloned: bool
    instructor_name: str | None = None
    status: CourseStatus
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="before")
    @classmethod
    def extract_instructor_name(cls, data: Any) -> Any:
        """Extracts and injects instructor_name from the SQLAlchemy ORM model or dict."""
        
        # Case 1: Input is a SQLAlchemy ORM model instance
        if not isinstance(data, dict):
            instructor = getattr(data, "instructor", None)
            if instructor:
                first = getattr(instructor, "first_name", "") or ""
                last = getattr(instructor, "last_name", "") or ""
                full_name = f"{first} {last}".strip()
                # Dynamically attach it so from_attributes=True can read it
                setattr(data, "instructor_name", full_name)
            return data

        # Case 2: Input is already a dictionary
        if isinstance(data, dict):
            instructor = data.get("instructor")
            if instructor:
                if isinstance(instructor, dict):
                    first = instructor.get("first_name", "") or ""
                    last = instructor.get("last_name", "") or ""
                else:
                    first = getattr(instructor, "first_name", "") or ""
                    last = getattr(instructor, "last_name", "") or ""
                data["instructor_name"] = f"{first} {last}".strip()
                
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


class SectionSelectionDto(CamelBaseModel):
    section_id: int
    lecture_ids: list[int] | None = Field(
        default=None, 
        description="List of specific lecture IDs to clone. If null or empty, ALL lectures in this section are cloned."
    )

class CourseCloneDto(CamelBaseModel):
    new_title: str = Field(..., max_length=90)
    sections: list[SectionSelectionDto] | None = Field(
        default=None,
        description="Optional list of sections and lectures to clone. If omitted or null, the entire course is cloned."
    )

class CourseUpdate(CamelBaseModel):
    id: int
    title: str | None = Field(None, max_length=90)
    subtitle: str | None = Field(None, max_length=160)
    description: str | None = None
    price: Decimal | None = None
    is_free: bool | None = None
    status: CourseStatus | None = None
    category_ids: list[int] | None = None
    promotional_video_url: str | None = None


# SECTION SCHEMA
class SectionCreate(CamelBaseModel):
    course_id: int
    title: str


class SectionUpdate(CamelBaseModel):
    id: int
    title: str | None = None
    position: int | None = None


class SectionLectureResponse(CamelBaseModel):
    id: int
    course_id: int
    title: str
    position: int
    duration_seconds: int | None = 0
    duration_string: str | None = None
    lectures: list[LectureResponse] = []


class SectionResponse(CamelBaseModel):
    id: int
    course_id: int
    title: str
    position: int
    duration_seconds: int | None = 0
    duration_string: str | None = None


# COUPON SCHEMAS
class CouponResponse(CamelBaseModel):
    id: int
    code: str
    discount_percentage: Decimal
    is_active: bool
    expiration_date: datetime | None = None
    applicable_course_id: int


# PROMO
class PromoToggleSchema(CamelBaseModel):
    is_active: bool
