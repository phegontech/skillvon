# app/schemas/payout.py
from decimal import Decimal
from pydantic import Field
from app.schemas.base import CamelBaseModel


class InstructorManualPayoutRequest(CamelBaseModel):
    instructor_id: int = Field(..., description="Instructor user ID")
    amount: Decimal = Field(..., gt=0, description="Amount to disburse")
    year: int = Field(..., ge=2026, le=2100, description="Target earnings year")
    month: int = Field(..., ge=1, le=12, description="Target earnings month (1-12)")