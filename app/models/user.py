from datetime import datetime
from typing import TYPE_CHECKING
from sqlalchemy.ext.mutable import MutableList
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import text, JSON
from sqlalchemy.dialects.postgresql import JSONB
from app.enums.enum import AuthProvider, SocialLinkType, UserRole
from app.models.base import Base

# Handle TYPE_CHECKING imports
if TYPE_CHECKING:
    from app.models.cart import Cart
    from app.models.course import Course
    from app.models.enrollment import (
        Certificate,
        Enrollment,
        Transaction,
    )
    from app.models.review import Review
    from app.models.earning import InstructorEarning


JSONType = JSONB().with_variant(JSON(), "mysql", "sqlite")


class User(Base):
    __tablename__ = "users"

    first_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    currency_prefix: Mapped[str] = mapped_column(
        String(10), default="NGN", server_default=text("'NGN'"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    profile_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    about: Mapped[str | None] = mapped_column(Text, nullable=True)

    auth_provider: Mapped[AuthProvider] = mapped_column(
        String(20),
        default=AuthProvider.EMAIL,
        server_default=text(f"'{AuthProvider.EMAIL}'"),
        nullable=False,
    )
    roles: Mapped[list[UserRole]] = mapped_column(
        MutableList.as_mutable(JSONType),
        default=lambda: [UserRole.STUDENT],
        server_default=text(f"'[\"{UserRole.STUDENT}\"]'"),
        nullable=False,
    )
    is_lifetime_member: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    # Instructor Payout
    bank_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    account_number: Mapped[str | None] = mapped_column(String(20), nullable=True)
    account_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    payout_currency: Mapped[str] = mapped_column(
        String(10), default="NGN", server_default=text("'NGN'"), nullable=False
    )

    # Relationships
    user_links: Mapped[list["UserSocialLink"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", lazy="selectin"
    )
    cart: Mapped["Cart | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    password_reset_code: Mapped["PasswordResetCode | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    courses_taught: Mapped[list["Course"]] = relationship(back_populates="instructor")
    enrollments: Mapped[list["Enrollment"]] = relationship(back_populates="student")
    certificates: Mapped[list["Certificate"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    transactions: Mapped[list["Transaction"]] = relationship(back_populates="user")
    earnings: Mapped[list["InstructorEarning"]] = relationship(
        back_populates="instructor"
    )

    # Cascade delete their reviews if the user account is deleted entirely
    reviews: Mapped[list["Review"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("idx_users_is_active", "is_active"),)

    @property
    def full_name(self) -> str:
        names = [
            name for name in (self.first_name, self.last_name) if name and name.strip()
        ]
        return " ".join(names) if names else "Valued Member"

    def has_role(self, role: UserRole | str) -> bool:
        return str(role) in [str(r) for r in self.roles]

    def add_role(self, role: UserRole | str) -> None:
        role_enum = UserRole(role) if isinstance(role, str) else role
        if role_enum not in self.roles:
            self.roles.append(role_enum)

    def remove_role(self, role: UserRole | str) -> None:
        role_enum = UserRole(role) if isinstance(role, str) else role
        if role_enum in self.roles:
            self.roles.remove(role_enum)


class UserSocialLink(Base):
    __tablename__ = "user_social_links"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    social_link_type: Mapped[SocialLinkType] = mapped_column(
        String(50),
        nullable=False,
    )
    url: Mapped[str] = mapped_column(String(500), nullable=False)

    user: Mapped["User"] = relationship(back_populates="user_links")

    __table_args__ = (
        UniqueConstraint("user_id", "social_link_type", name="uq_user_social_link"),
    )


class PasswordResetCode(Base):
    __tablename__ = "password_reset_codes"

    code: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    expiry_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    used: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    user: Mapped["User"] = relationship(back_populates="password_reset_code")

    __table_args__ = (Index("idx_reset_code_lookup", "code", "used", "expiry_date"),)
