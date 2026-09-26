# app/api/section.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.course import SectionCreate, SectionResponse, SectionUpdate
from app.services import section_service
from app.db.database import get_db

router = APIRouter(prefix="/sections", tags=["Sections"])


@router.get("/course/{course_id}", status_code=status.HTTP_200_OK)
async def get_all_sections_by_course_id(
    course_id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[SectionResponse]]:
    data = await section_service.get_all_sections_by_course_id(
        db=db, course_id=course_id
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Sections retrieved successfully",
        data=data,
    )


@router.post("", status_code=status.HTTP_200_OK)
async def create_section(
    dto: SectionCreate,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[SectionResponse]:
    data = await section_service.create_section(
        db=db, current_user=instructor, section_in=dto
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Section created successfully",
        data=data,
    )


@router.get("/{id}", status_code=status.HTTP_200_OK)
async def get_section_by_id(
    id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SectionResponse]:
    data = await section_service.get_section_by_id(db=db, section_id=id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Section retrieved successfully",
        data=data,
    )


@router.put("", status_code=status.HTTP_200_OK)
async def update_section(
    dto: SectionUpdate,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[SectionResponse]:
    data = await section_service.update_section(
        db=db, current_user=instructor, section_in=dto
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Section updated successfully",
        data=data,
    )


@router.delete("/{id}", status_code=status.HTTP_200_OK)
async def delete_section(
    id: int,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[None]:
    await section_service.delete_section(db=db, current_user=instructor, section_id=id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Section deleted successfully",
    )
