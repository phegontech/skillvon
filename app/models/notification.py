from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.enums.enum import NotificationType
from app.models.base import Base


class NewsletterSubscriber(Base):
    __tablename__ = "newsletter_subscribers"

    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )
    subscribed_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    unsubscribed_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        # Speeds up batch email dispatches filtering active subscribers
        Index("idx_newsletter_active_email", "is_active", "email"),
    )


class Notification(Base):
    __tablename__ = "notifications"

    # Direct User Ownership (Optional for guest notifications)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    # Destination identifier (email address, phone number, or FCM/APNS device token)
    recipient: Mapped[str] = mapped_column(String(255), nullable=False)

    # Push/Email Headers & Content
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_html: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    # Stores string representation of Enum
    type: Mapped[NotificationType] = mapped_column(String(30), nullable=False)

    # Read state and arbitrary metadata payload
    is_read: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )
    data: Mapped[dict[str, Any] | None] = mapped_column(
        JSON,
        default=dict,
        server_default=text("'{}'"),
        nullable=True,
    )

    __table_args__ = (
        # 1. Primary In-App Feed Query: SELECT * WHERE user_id = :id AND is_read = false ORDER BY created_at DESC
        Index("idx_notifications_user_unread", "user_id", "is_read", "created_at"),
        # 2. Lookup notifications sent to non-user recipients (e.g., guest emails/phones)
        Index("idx_notifications_recipient_type", "recipient", "type"),
    )
