# app/api/instructor_onboarding.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_role
from app.db.database import get_db
from app.enums.enum import UserRole
from app.models.user import User
from app.schemas.base import ApiResponse
from app.schemas.instructor_onboarding import (
    InstructorOnboardingSubmitRequest,
    AdminAssignInstructorRoleRequest,
)
from app.services import instructor_onboarding_service

router = APIRouter(prefix="/instructor-onboarding", tags=["Instructor Onboarding"])


@router.post("/submit", status_code=status.HTTP_201_CREATED)
async def submit_application(
    payload: InstructorOnboardingSubmitRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Allows any logged-in user to submit instructor onboarding questionnaire answers."""
    app_record = await instructor_onboarding_service.submit_onboarding_application(
        db, current_user, payload
    )
    return ApiResponse(
        status=status.HTTP_201_CREATED,
        message="Onboarding application submitted successfully. We will review it shortly.",
        data={"applicationId": app_record.id, "status": app_record.status},
    )


@router.post("/admin/assign-role", status_code=status.HTTP_200_OK)
async def admin_assign_role(
    payload: AdminAssignInstructorRoleRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
):
    """Admin-only endpoint to approve and assign the INSTRUCTOR role to a user."""
    updated_user = await instructor_onboarding_service.admin_assign_instructor_role(
        db, payload.user_id, payload.application_id
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Instructor role successfully assigned to user.",
        data={"userId": updated_user.id, "roles": updated_user.roles},
    )


@router.get("/admin/applications", status_code=status.HTTP_200_OK)
async def get_pending_applications_api(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[list[dict]]:
    """Admin endpoint to fetch pending instructor onboarding questionnaire submissions."""
    applications = await instructor_onboarding_service.get_pending_applications(db)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Applications fetched successfully",
        data=applications,
    )