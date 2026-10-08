# app/schemas/payment.py
from datetime import datetime
from decimal import Decimal
from typing import List
from pydantic import EmailStr, Field

from app.schemas.base import CamelBaseModel
from app.enums.enum import (
    PaystackCurrency,
    PaymentGateway,
    PaymentStatus,
    PaymentCurrency,
)


class InitiatePaymentRequest(CamelBaseModel):
    """Payload to initialize a payment gateway transaction (e.g., Paystack)."""

    course_ids: List[int] = Field(
        ..., min_items=1, description="List of course IDs to purchase"
    )
    total_amount: Decimal | None = Field(
        default=None, description="override total amount"
    )
    currency: PaymentCurrency = PaymentCurrency.NGN
    coupon_code: str | None = None


class CreateSubscriptionRequest(CamelBaseModel):
    currency: PaystackCurrency = (PaystackCurrency.NGN,)


class CancelByEmailRequest(CamelBaseModel):
    email: EmailStr


class TransactionResponse(CamelBaseModel):
    id: int
    transaction_id: str | None = None
    tx_ref: str
    amount: Decimal
    payment_method: str | None = None
    coupon_code: str | None = None
    status: PaymentStatus
    currency: PaymentCurrency
    payment_gateway: PaymentGateway
    created_at: datetime
