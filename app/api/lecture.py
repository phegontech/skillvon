# app/api/lecture.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.course import (
    LectureCreate,
    LectureResponse,
    LectureUpdate,
    ManualYouTubeLectureUpdate,
)
from app.services import lecture_service
from app.db.database import get_db

router = APIRouter(prefix="/lectures", tags=["Lectures"])


@router.get("/section/{section_id}", status_code=status.HTTP_200_OK)
async def get_all_lectures_by_section_id(
    section_id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[LectureResponse]]:
    data = await lecture_service.get_all_lectures_by_section_id(
        db=db, section_id=section_id
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lectures retrieved successfully",
        data=data,
    )


@router.post("", status_code=status.HTTP_200_OK)
async def create_lecture(
    dto: LectureCreate,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[LectureResponse]:
    data = await lecture_service.create_lecture(
        db=db, current_user=instructor, lecture_in=dto
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lecture created successfully",
        data=data,
    )


@router.get("/{id}", status_code=status.HTTP_200_OK)
async def get_lecture_by_id(
    id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LectureResponse]:
    data = await lecture_service.get_lecture_by_id(db=db, lecture_id=id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lecture retrieved successfully",
        data=data,
    )


@router.put("", status_code=status.HTTP_200_OK)
async def update_lecture(
    dto: LectureUpdate,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[LectureResponse]:
    data = await lecture_service.update_lecture(
        db=db, current_user=instructor, lecture_in=dto
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lecture updated successfully",
        data=data,
    )


@router.delete("/{id}", status_code=status.HTTP_200_OK)
async def delete_lecture(
    id: int,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[None]:
    await lecture_service.delete_lecture(db=db, current_user=instructor, lecture_id=id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lecture deleted successfully",
    )


# TO MANUALLY UPDATE THE LECTURE URL AND VIDEO ID
@router.put("/manual-youtube", status_code=status.HTTP_200_OK)
async def update_lecture_youtube_manual(
    dto: ManualYouTubeLectureUpdate,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[LectureResponse]:
    data = await lecture_service.update_lecture_youtube_manual(
        db=db, current_user=instructor, lecture_in=dto
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lecture YouTube metadata updated successfully",
        data=data,
    )
