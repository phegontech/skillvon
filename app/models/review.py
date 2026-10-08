from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.user import User




class Review(Base):
    __tablename__ = "reviews"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    rating: Mapped[float] = mapped_column(Float, default=5.0, server_default=text("5.0"), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Relationship to user maps smoothly back to User model via a string reference
    user: Mapped["User"] = relationship(back_populates="reviews", lazy="selectin") 

    __table_args__ = (
        CheckConstraint("rating >= 1.0 AND rating <= 5.0", name="check_review_rating_range"),
        UniqueConstraint("user_id", "course_id", name="uq_user_course_review"),
        Index("idx_reviews_course_created", "course_id", "created_at"),
        Index("idx_reviews_course_rating", "course_id", "rating"),
    )

    @property
    def author_name(self) -> str:
        """Returns the first name or full name of the reviewer."""
        if self.user:
            return self.user.first_name or self.user.full_name
        return "Anonymous"


