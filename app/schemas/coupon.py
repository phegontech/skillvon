# app/schemas/coupon.py
from datetime import datetime
from decimal import Decimal

from app.enums.enum import PaymentCurrency
from app.schemas.base import CamelBaseModel


class CouponDTO(CamelBaseModel):
    id: int | None = None
    code: str | None = None
    discount_percentage: Decimal
    discount_percentage_string: str | None = None
    is_active: bool = True
    expiration_date: datetime | None = None
    applicable_course_id: int
    promotion_url: str | None = None

class ToggleCouponStatusDTO(CamelBaseModel):
    id: int
    is_active: bool

class CouponValidationRequest(CamelBaseModel):
    coupon_code: str
    course_ids: list[int]
    currency: PaymentCurrency


class CouponValidationResponse(CamelBaseModel):
    discounted_amount: Decimal
    message: str


class CouponSalesSummary(CamelBaseModel):
    code: str
    course_title: str
    discount_percentage: Decimal
    is_active: bool
    expiration_date: datetime | None = None
    total_transactions: int
    total_revenue: Decimal
    platform_revenue: Decimal


class CouponSalesReport(CamelBaseModel):
    coupon: CouponDTO
    total_transactions: int
    total_enrollments: int
    total_revenue: Decimal
    transactions: list[dict] = []
    enrollments: list[dict] = []
