from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String, inspect
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.enums.enum import CourseStatus
from app.models.base import Base

if TYPE_CHECKING:
    from app.models.course import Course


class Category(Base):
    __tablename__ = "categories"

    # unique=True creates unique B-Tree indexes automatically
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)

    # Primary lookup column for routes/SEO
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)

    description: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # Foreign key for self-referencing hierarchy
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Self-referencing structural relationships
    parent: Mapped["Category | None"] = relationship(
        "Category",
        remote_side="Category.id",
        back_populates="subcategories",
    )
    subcategories: Mapped[list["Category"]] = relationship(
        "Category",
        back_populates="parent",
        cascade="all, delete-orphan",
    )
    courses: Mapped[list["Course"]] = relationship(
        secondary="course_categories",
        back_populates="categories",
        passive_deletes=True,
    )

    @property
    def total_courses(self) -> int:
        """Returns length of loaded courses that are LIVE, safe against unloaded relationships."""
        if "courses" in inspect(self).unloaded:
            return 0
        return sum(1 for course in self.courses if course.status == CourseStatus.LIVE)
