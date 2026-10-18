# app/models/instructor_onboarding.py
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from sqlalchemy import ForeignKey, String, Text, DateTime, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base

if TYPE_CHECKING:
    from app.models.user import User

class InstructorOnboardingApplication(Base):
    __tablename__ = "instructor_onboarding_applications"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    
    # Onboarding questionnaire answers
    expertise_domain: Mapped[str] = mapped_column(String(255), nullable=False)
    experience_summary: Mapped[str] = mapped_column(Text, nullable=False)
    sample_content_link: Mapped[str | None] = mapped_column(String(500), nullable=True)
    teaching_motivation: Mapped[str] = mapped_column(Text, nullable=False)
    
    # Review workflow status: PENDING, APPROVED, REJECTED
    status: Mapped[str] = mapped_column(String(50), default="PENDING", nullable=False)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Relationship
    user: Mapped["User"] = relationship()

    __table_args__ = (Index("idx_onboarding_status", "status"),)