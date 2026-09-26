# app/api/resources.py
from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import ResourceType, UserRole
from app.schemas.base import ApiResponse
from app.schemas.course import ResourceSchema
from app.services import resource_service
from app.db.database import get_db


router = APIRouter(prefix="/resources", tags=["Resources"])

@router.post("/upload", status_code=status.HTTP_200_OK)
async def upload_resource(
    lectureId: int = Form(...),
    file: UploadFile = File(...),
    title: str | None = Form(None),
    resourceType: ResourceType |  None = Form(None),
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[ResourceSchema]:
    data = await resource_service.upload_lecture_resource(
        db=db,
        current_user=instructor,
        lecture_id=lectureId,
        file=file,
        title=title,
        resource_type=resourceType,
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Resource uploaded successfully",
        data=data,
    )


@router.get("/lecture/{lecture_id}", status_code=status.HTTP_200_OK)
async def get_resources_for_lecture(
    lecture_id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ResourceSchema]]:
    data = await resource_service.get_resources_by_lecture_id(
        db=db, lecture_id=lecture_id
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Resources retrieved successfully",
        data=data,
    )


@router.delete("/{resource_id}", status_code=status.HTTP_200_OK)
async def delete_resource(
    resource_id: int,
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[None]:
    await resource_service.delete_resource(
        db=db, current_user=instructor, resource_id=resource_id
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Resource deleted successfully",
    )
