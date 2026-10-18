# app/models/payout.py
from decimal import Decimal
from datetime import datetime
from typing import TYPE_CHECKING
from sqlalchemy import ForeignKey, Numeric, String, Integer, DateTime, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class InstructorPayout(Base):
    __tablename__ = "instructor_payouts"

    instructor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(
        Integer, nullable=False
    )  # The earnings month being paid out

    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="PAID", nullable=False
    )  # PAID, PENDING, BELOW_MINIMUM
    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # Relationship
    instructor: Mapped["User"] = relationship()

    __table_args__ = (
        UniqueConstraint(
            "instructor_id", "year", "month", name="uq_instructor_monthly_payout"
        ),
    )
