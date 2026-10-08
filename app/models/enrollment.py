from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.enums.enum import (
    CompletionStatus,
    EnrollmentStatus,
    EnrollmentType,
    PaymentCurrency,
)
from app.models.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.course import Course
    from app.models.transaction import Transaction


class Enrollment(Base):
    __tablename__ = "enrollments"

    student_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    affiliate_code: Mapped[str | None] = mapped_column(String(50), nullable=True)

    amount: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )

    # Enum string representations with safe SQL defaults
    currency: Mapped[PaymentCurrency] = mapped_column(
        String(10),
        default=PaymentCurrency.NGN,
        server_default=text(f"'{PaymentCurrency.NGN.value}'"),
        nullable=False,
    )
    enrollment_status: Mapped[EnrollmentStatus] = mapped_column(
        String(20),
        default=EnrollmentStatus.PENDING,
        server_default=text(f"'{EnrollmentStatus.PENDING.value}'"),
        nullable=False,
    )
    completion_status: Mapped[CompletionStatus] = mapped_column(
        String(20),
        default=CompletionStatus.NOT_STARTED,
        server_default=text(f"'{CompletionStatus.NOT_STARTED.value}'"),
        nullable=False,
    )
    enrollment_type: Mapped[EnrollmentType] = mapped_column(
        String(20),
        default=EnrollmentType.PURCHASED,
        server_default=text(f"'{EnrollmentType.PURCHASED.value}'"),
        nullable=False,
    )
    
    progress: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    # JSON handling: lambda prevents shared state across instances
    completed_lectures: Mapped[list[int]] = mapped_column(
        JSON,
        default=list,
        server_default=text("'[]'"),
        nullable=False,
    )

    enrolled_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    last_accessed_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    student: Mapped["User"] = relationship(back_populates="enrollments")
    course: Mapped["Course"] = relationship(back_populates="enrollments")
    transaction: Mapped["Transaction | None"] = relationship(
        back_populates="enrollments"
    )

    __table_args__ = (
        UniqueConstraint(
            "student_id", "course_id", name="uq_student_course_enrollment"
        ),
        # Compound index for filtering dashboard queries fast
        Index("idx_enrollment_student_status", "student_id", "enrollment_status"),
    )


class Certificate(Base):
    __tablename__ = "certificates"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient_name: Mapped[str] = mapped_column(String(255), nullable=False)
    certificate_number: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
    )
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pdf_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    issued_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="certificates")
    course: Mapped["Course"] = relationship(foreign_keys=[course_id])

    __table_args__ = (
        UniqueConstraint("user_id", "course_id", name="uq_user_course_certificate"),
        Index("idx_certificates_user_issued", "user_id", "issued_at"),
    )
