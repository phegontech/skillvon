from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Numeric,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.enums.enum import (
    PaymentCurrency,
    PaymentGateway,
    PaymentStatus,
)
from app.models.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.enrollment import Enrollment


class Transaction(Base):
    __tablename__ = "transactions"

    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Optional Foreign Key: Set if purchasing a specific individual course
    course_id: Mapped[int | None] = mapped_column(
        ForeignKey("courses.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Provider-assigned ID (e.g., Paystack transaction ID)
    transaction_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )

    # Unique merchant reference generated prior to checkout
    tx_ref: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    payment_method: Mapped[str | None] = mapped_column(String(50), nullable=True)
    coupon_code: Mapped[str | None] = mapped_column(String(50), nullable=True)

    status: Mapped[PaymentStatus] = mapped_column(
        String(20),
        default=PaymentStatus.PENDING,
        server_default=text(f"'{PaymentStatus.PENDING.value}'"),
        nullable=False,
    )

    currency: Mapped[PaymentCurrency] = mapped_column(
        String(10),
        default=PaymentCurrency.NGN,
        server_default=text(f"'{PaymentCurrency.NGN.value}'"),
        nullable=False,
    )

    payment_gateway: Mapped[PaymentGateway | None] = mapped_column(
        String(30),
        nullable=True,
    )

    # Identifies if this transaction was for the Lifetime Access Pass
    is_lifetime_purchase: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    # Relationships
    user: Mapped["User | None"] = relationship(back_populates="transactions")
    enrollments: Mapped[list["Enrollment"]] = relationship(back_populates="transaction")

    __table_args__ = (
        # 1. Order history lookups sorted by creation date
        Index("idx_transactions_user_created", "user_id", "created_at"),
        # 2. Status/Gateway filtering for reporting
        Index("idx_transactions_gateway_status", "payment_gateway", "status"),
        # 3. Fast lookup for applied coupon codes
        Index("idx_transactions_coupon_code", "coupon_code"),
    )
