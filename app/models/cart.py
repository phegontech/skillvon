from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.course import Course


class Cart(Base):
    __tablename__ = "carts"

    # unique=True automatically creates the unique B-Tree index in PostgreSQL/MySQL/SQLite
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    # Relationships
    user: Mapped["User"] = relationship(back_populates="cart")

    # Fast eager loading for cart checkout & summary queries
    courses: Mapped[list["Course"]] = relationship(
        secondary="cart_courses",
        lazy="selectin",
        cascade="all, delete",
    )