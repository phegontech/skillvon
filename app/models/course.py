from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.enums.enum import ContentType, CourseStatus, ResourceType
from app.models.base import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.category import Category
    from app.models.enrollment import Enrollment


# Many-to-Many Join Table: Cart <-> Course
cart_courses = Table(
    "cart_courses",
    Base.metadata,
    Column(
        "cart_id",
        Integer,
        ForeignKey("carts.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "course_id",
        Integer,
        ForeignKey("courses.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


# Many-to-Many Join Table: Course <-> Category
course_categories = Table(
    "course_categories",
    Base.metadata,
    Column(
        "course_id",
        Integer,
        ForeignKey("courses.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "category_id",
        Integer,
        ForeignKey("categories.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Course(Base):
    __tablename__ = "courses"

    title: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    subtitle: Mapped[str | None] = mapped_column(String(300), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    price: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        default=Decimal("0.00"),
        server_default=text("0.00"),
        nullable=False,
    )
    is_free: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    instructor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    # Track if the course was created via cloning
    is_cloned: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    # Pre-computed cached aggregates
    average_rating: Mapped[float] = mapped_column(
        Float, default=0.0, server_default=text("0.0"), nullable=False
    )
    total_reviews: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    is_bestseller: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    cover_image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    promotional_video_url: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    duration_seconds: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    duration_string: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[CourseStatus] = mapped_column(
        String(30),
        default=CourseStatus.DRAFT,
        server_default=text(f"'{CourseStatus.DRAFT.value}'"),
        nullable=False,
    )

    total_enrollments: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    total_lectures: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    total_sections: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )

    # Relationships
    instructor: Mapped["User"] = relationship(
        back_populates="courses_taught", lazy="selectin"
    )
    categories: Mapped[list["Category"]] = relationship(
        secondary=course_categories, back_populates="courses"
    )
    sections: Mapped[list["Section"]] = relationship(
        back_populates="course",
        order_by="Section.position",
        cascade="all, delete-orphan",
    )
    enrollments: Mapped[list["Enrollment"]] = relationship(back_populates="course")
    coupons: Mapped[list["Coupon"]] = relationship(
        back_populates="applicable_course", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("idx_courses_status_created", "status", "created_at"),
        Index("idx_courses_status_rating", "status", "average_rating"),
        Index("idx_courses_status_enrollments", "status", "total_enrollments"),
    )


class Section(Base):
    __tablename__ = "sections"

    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    duration_string: Mapped[str | None] = mapped_column(String(50), nullable=True)

    course: Mapped["Course"] = relationship(back_populates="sections")
    lectures: Mapped[list["Lecture"]] = relationship(
        back_populates="section",
        order_by="Lecture.position",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "course_id",
            "position",
            name="uq_section_course_position",
            deferrable=True,
            initially="deferred",  # <-- Defers uniqueness check until commit
        ),
    )


class Lecture(Base):
    __tablename__ = "lectures"

    section_id: Mapped[int] = mapped_column(
        ForeignKey("sections.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)

    content_type: Mapped[ContentType] = mapped_column(String(20), nullable=False)
    content_url: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )  # Points to master.m3u8 on R2
    # Store available resolutions processed for this lecture (e.g. ["2k", "1080p", "720p", "480p"])
    available_resolutions: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, server_default=text("'[]'")
    )
    # Add subtitles column to store language mappings like {"en": "...", "es": "...", "de": "..."}
    subtitles: Mapped[dict[str, str] | None] = mapped_column(
        JSON, nullable=True, server_default=text("'{}'")
    )

    position: Mapped[int] = mapped_column(Integer, nullable=False)
    is_preview: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )
    duration_seconds: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )
    duration_string: Mapped[str | None] = mapped_column(String(50), nullable=True)

    section: Mapped["Section"] = relationship(back_populates="lectures")
    resources: Mapped[list["Resource"]] = relationship(
        back_populates="lecture",
        cascade="all, delete-orphan",
    )
    links: Mapped[list["Link"]] = relationship(
        back_populates="lecture",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint(
            "section_id",
            "position",
            name="uq_lecture_section_position",
            deferrable=True,
            initially="deferred",  # <-- Defers uniqueness check until commit
        ),
    )


class Resource(Base):
    __tablename__ = "resources"

    lecture_id: Mapped[int] = mapped_column(
        ForeignKey("lectures.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    resource_type: Mapped[ResourceType] = mapped_column(String(30), nullable=False)
    file_url: Mapped[str] = mapped_column(String(500), nullable=False)
    file_extension: Mapped[str | None] = mapped_column(String(10), nullable=True)
    lecture: Mapped["Lecture"] = relationship(back_populates="resources")


class Link(Base):
    __tablename__ = "links"

    lecture_id: Mapped[int] = mapped_column(
        ForeignKey("lectures.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    url: Mapped[str] = mapped_column(String(500), nullable=False)

    lecture: Mapped["Lecture"] = relationship(back_populates="links")


class Coupon(Base):
    __tablename__ = "coupons"

    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    discount_percentage: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )
    expiration_date: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    applicable_course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    promotion_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    applicable_course: Mapped["Course"] = relationship(back_populates="coupons")

    __table_args__ = (Index("idx_coupons_code_active", "code", "is_active"),)
