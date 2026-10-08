# app/api/links.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.course import LinkCreate, LinkSchema
from app.services import link_service
from app.db.database import get_db

router = APIRouter(prefix="/links", tags=["Links"])


@router.post("", status_code=status.HTTP_200_OK)
async def add_link_to_lecture(
    dto: LinkCreate,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[LinkSchema]:
    data = await link_service.add_link_to_lecture(
        db=db, current_user=instructor, dto=dto
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Link added successfully",
        data=data,
    )


@router.get("/lecture/{lecture_id}", status_code=status.HTTP_200_OK)
async def get_links_for_lecture(
    lecture_id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[LinkSchema]]:
    data = await link_service.get_links_by_lecture_id(db=db, lecture_id=lecture_id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Links retrieved successfully",
        data=data,
    )


@router.delete("/{link_id}", status_code=status.HTTP_200_OK)
async def delete_link(
    link_id: int,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[None]:
    await link_service.delete_link(db=db, current_user=instructor, link_id=link_id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Link deleted successfully",
    )
