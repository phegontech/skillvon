from decimal import Decimal
from typing import TYPE_CHECKING
from sqlalchemy import ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.enums.enum import PaymentCurrency
from app.models.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.course import Course
    from app.models.transaction import Transaction


class InstructorEarning(Base):
    __tablename__ = "instructor_earnings"

    instructor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    transaction_id: Mapped[int] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False, unique=True
    )

    gross_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    instructor_share: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False
    )  # 70%
    platform_share: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False
    )  # 30%

    currency: Mapped[PaymentCurrency] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="AVAILABLE", nullable=False)

    # Relationships
    instructor: Mapped["User"] = relationship(back_populates="earnings")
    course: Mapped["Course"] = relationship()
    transaction: Mapped["Transaction"] = relationship()

    __table_args__ = (
        Index("idx_instructor_earnings_lookup", "instructor_id", "status"),
    )
