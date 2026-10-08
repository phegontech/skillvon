# app/api/enrollment.py

from typing import List
from fastapi import APIRouter, Depends, Query, status, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.database import get_db
from app.models.user import User
from app.schemas.base import ApiResponse
from app.schemas.enrollment import (
    EnrollmentProgressResponse,
    EnrollmentRequest,
    EnrollmentResponse,
    MarkLectureCompleteRequest,
    UpdateProgressRequest,
)
from app.services import enrollment_service

router = APIRouter(prefix="/enrollments", tags=["Enrollments"])


@router.get("/my-enrollments", status_code=status.HTTP_200_OK)
async def get_my_enrollments(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[List[EnrollmentResponse]]:

    enrollments, _ = await enrollment_service.get_my_enrollments(
        db, current_user, page, size
    )

    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Enrollments retrieved successfully",
        data=enrollments,
    )


@router.post("/checkout", status_code=status.HTTP_200_OK)
async def enroll_from_cart(
    background_tasks: BackgroundTasks,
    body: EnrollmentRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[str | None]:
    redirect_url = await enrollment_service.enroll_from_cart(
        db=db, user=current_user, body=body, background_tasks=background_tasks
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Enrollment initialized successfully",
        data=redirect_url,
    )


@router.post("/enroll", status_code=status.HTTP_200_OK)
async def enroll_in_course(
    background_tasks: BackgroundTasks,
    body: EnrollmentRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    if not body.course_id:
        return ApiResponse(status=400, message="course_id is required", data=None)
    redirect_url = await enrollment_service.enroll_in_course(
        db=db,
        user=current_user,
        course_id=body.course_id,
        background_tasks=background_tasks,
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Successfully enrolled in course",
        data=redirect_url,
    )


@router.get("/course/{course_id}", status_code=status.HTTP_200_OK)
async def get_my_enrollment_by_course_id(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[EnrollmentResponse]:
    enrollment = await enrollment_service.get_my_enrollment_by_course_api_method(
        db, current_user, course_id
    )

    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Enrollment retrieved successfully",
        data=enrollment,
    )


@router.get("/{enrollment_id}", status_code=status.HTTP_200_OK)
async def get_enrollment_by_id(
    enrollment_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
) -> ApiResponse[EnrollmentResponse]:
    enrollment = await enrollment_service.get_enrollment_by_id(db, enrollment_id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Enrollment retrieved successfully",
        data=enrollment,
    )


@router.post("/progress/mark-complete", status_code=status.HTTP_200_OK)
async def mark_lecture_complete_endpoint(
    body: MarkLectureCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    await enrollment_service.mark_lecture_complete(
        db, current_user, course_id=body.course_id, lecture_id=body.lecture_id
    )
    return ApiResponse[None](
        status=status.HTTP_200_OK,
        message="Lecture marked as complete.",
        data=None,
    )


@router.post("/progress/mark-complete", status_code=status.HTTP_200_OK)
async def mark_lecture_complete(
    body: MarkLectureCompleteRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    await enrollment_service.mark_lecture_complete(
        db, current_user, course_id=body.course_id, lecture_id=body.lecture_id
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lecture marked as complete",
        data=None,
    )


@router.put("/progress/{course_id}", status_code=status.HTTP_200_OK)
async def update_course_progress(
    course_id: int,
    body: UpdateProgressRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    await enrollment_service.update_course_progress(
        db, current_user, course_id, body.progress
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Progress updated successfully",
        data=None,
    )


# NOT NEEDED, GET ENOLEMENT FOR COURSE COVERS IT
@router.get("/progress/{course_id}", status_code=status.HTTP_200_OK)
async def get_enrollment_progress(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[EnrollmentProgressResponse]:
    enrollment = await enrollment_service.get_enrollment_progress(
        db, current_user, course_id
    )

    progress_data = EnrollmentProgressResponse(
        enrollment_id=enrollment.id,
        course_id=enrollment.course_id,
        progress=enrollment.progress,
        completed_lectures=enrollment.completed_lectures or [],
        last_accessed_at=enrollment.last_accessed_at,
    )

    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Progress retrieved successfully",
        data=progress_data,
    )


# ENROLL IN A COURSE FOR SUBSCRIBERS
@router.post("/subscription-enroll/{course_id}")
async def subscribe_enroll_course(
    enrollmentRequest: EnrollmentRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Called when an active subscriber clicks 'Enroll with Pro Subscription'."""
    enrollment = await enrollment_service.enroll_subscribed_user(
        db=db,
        user=current_user,
        course_id=enrollmentRequest.course_id,
        background_tasks=background_tasks,
    )
    return {
        "message": "Successfully enrolled via subscription",
        "enrollment_id": enrollment.id,
    }
