# app/services/instructor_onboarding_service.py
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.enums.enum import UserRole
from app.models.user import User
from app.models.instructor_onboarding import InstructorOnboardingApplication
from app.schemas.instructor_onboarding import InstructorOnboardingSubmitRequest
from app.exceptions.base import BadRequestException, NotFoundException

async def submit_onboarding_application(
    db: AsyncSession, user: User, payload: InstructorOnboardingSubmitRequest
) -> InstructorOnboardingApplication:
    """Submits or updates the user's instructor onboarding application."""
    existing = await db.scalar(
        select(InstructorOnboardingApplication).where(InstructorOnboardingApplication.user_id == user.id)
    )

    if existing and existing.status == "APPROVED":
        raise BadRequestException("You are already an approved instructor.")

    if existing:
        existing.expertise_domain = payload.expertise_domain
        existing.experience_summary = payload.experience_summary
        existing.sample_content_link = payload.sample_content_link
        existing.teaching_motivation = payload.teaching_motivation
        existing.status = "PENDING"
        application = existing
    else:
        application = InstructorOnboardingApplication(
            user_id=user.id,
            expertise_domain=payload.expertise_domain,
            experience_summary=payload.experience_summary,
            sample_content_link=payload.sample_content_link,
            teaching_motivation=payload.teaching_motivation,
            status="PENDING"
        )
        db.add(application)

    await db.commit()
    await db.refresh(application)
    return application


async def admin_assign_instructor_role(
    db: AsyncSession, user_id: int, application_id: int | None = None
) -> User:
    """Admin utility: Assigns the INSTRUCTOR role to a user and approves their application."""
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundException(f"User with ID {user_id} not found.")

    # Add role using User model helper
    if not user.has_role(UserRole.INSTRUCTOR):
        user.add_role(UserRole.INSTRUCTOR)
        db.add(user)

    # Update application status if provided
    if application_id:
        app_record = await db.get(InstructorOnboardingApplication, application_id)
        if app_record:
            app_record.status = "APPROVED"
            app_record.reviewed_at = datetime.now(timezone.utc)
            db.add(app_record)

    await db.commit()
    await db.refresh(user)
    return user



async def get_pending_applications(db: AsyncSession) -> list[dict]:
    """Fetches all pending instructor onboarding applications."""
    stmt = select(InstructorOnboardingApplication).order_by(InstructorOnboardingApplication.id.desc())
    res = await db.execute(stmt)
    apps = res.scalars().all()
    
    return [
        {
            "id": a.id,
            "userId": a.user_id,
            "expertiseDomain": a.expertise_domain,
            "experienceSummary": a.experience_summary,
            "sampleContentLink": a.sample_content_link,
            "teachingMotivation": a.teaching_motivation,
            "status": a.status,
        }
        for a in apps
    ]