# app/schemas/enrollment.py
from datetime import datetime
from decimal import Decimal
from typing import List
from pydantic import Field, computed_field

from app.schemas.base import CamelBaseModel
from app.enums.enum import (
    EnrollmentStatus,
    CompletionStatus,
    EnrollmentType,
    PaymentCurrency,
)


class EnrollmentRequest(CamelBaseModel):
    """Payload for enrolling in a single course or checking out from cart."""

    course_id: int | None = None
    coupon_code: str | None = None
    total_amount: Decimal | None = None
    currency: PaymentCurrency = PaymentCurrency.NGN


class EnrollmentProgressResponse(CamelBaseModel):
    enrollment_id: int
    course_id: int
    progress: int
    completed_lectures: List[int] = Field(default_factory=list)
    last_accessed_at: datetime | None = None


class MarkLectureCompleteRequest(CamelBaseModel):
    course_id: int
    lecture_id: int


class UpdateProgressRequest(CamelBaseModel):
    """Payload to update percentage progress (0 - 100)."""

    progress: int = Field(ge=0, le=100)


class EnrollmentResponse(CamelBaseModel):
    id: int
    student_id: int
    course_id: int
    transaction_id: int | None = None
    affiliate_code: str | None = None
    amount: Decimal
    currency: PaymentCurrency
    enrollment_status: EnrollmentStatus
    completion_status: CompletionStatus
    progress: int
    completed_lectures: list[int] = []
    enrollment_type: EnrollmentType
    enrolled_at: datetime | None = None
    last_accessed_at: datetime | None = None

    # Tracks whether the student's have lifetime access
    is_lifetime_member: bool = False

    @computed_field
    @property
    def is_accessible(self) -> bool:
        """
        Determines active access to the course content:
        - True if directly PURCHASED (Lifetime Access)
        - True if enrolled via SUBSCRIPTION AND the subscription is active
        - False if enrolled via SUBSCRIPTION but the subscription has expired
        """
        if self.enrollment_type == EnrollmentType.PURCHASED:
            return True
        return self.has_active_subscription
