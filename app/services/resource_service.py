# app/services/resource_service.py
import re
import uuid
from typing import List

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.logging import my_logger
from app.exceptions.base import (
    BadRequestException,
    NotFoundException,
    UnauthorizedException,
)
from app.models.user import User
from app.enums.enum import ResourceType
from app.models.course import Lecture, Resource, Section
from app.schemas.course import ResourceSchema
from app.services.storage_service import (
    delete_file_from_r2_by_url,
    upload_file_to_r2,
)

# Get a logger for this file
logger = my_logger(__name__)


async def upload_lecture_resource(
    db: AsyncSession,
    current_user: User,
    lecture_id: int,
    file: UploadFile,
    title: str | None = None,
    resource_type: ResourceType | None = None,
) -> ResourceSchema:
    if not file or not file.filename:
        raise BadRequestException("Resource file is missing or empty.")

    # 1. Fetch lecture & check course ownership authorization
    result = await db.execute(
        select(Lecture)
        .options(selectinload(Lecture.section).selectinload(Section.course))
        .where(Lecture.id == lecture_id)
    )
    lecture = result.scalar_one_or_none()

    if not lecture or not lecture.section or not lecture.section.course:
        raise NotFoundException(f"Lecture not found with ID: {lecture_id}")

    if lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException(
            "You are not authorized to add resources to this lecture."
        )

    # Extract course ID for the new storage hierarchy
    course_id = lecture.section.course.id

    # 2. Extract base name & extension matching your pattern
    original_filename = file.filename
    if "." in original_filename:
        base_name, file_ext = original_filename.rsplit(".", 1)
        file_extension = file_ext.lower()
    else:
        base_name, file_extension = original_filename, ""

    clean_base_name = re.sub(r"[^\w\-]", "_", base_name)
    short_uuid = uuid.uuid4().hex[:5]

    # Reconstruct formatted key path under courses/{course_id}/resources/
    r2_key = f"courses/{course_id}/resources/{short_uuid}_{clean_base_name}"
    if file_extension:
        r2_key += f".{file_extension}"

    # 3. Upload to R2 following signature: upload_file_to_r2(r2_key, file)
    file_url = await upload_file_to_r2(r2_key, file)

    # 4. Set fallback defaults
    resource_title = title if title else original_filename
    inferred_type = resource_type or ResourceType.OTHERS

    # 5. Persist Resource record
    resource = Resource(
        lecture_id=lecture.id,
        title=resource_title,
        resource_type=inferred_type,
        file_url=file_url,
        file_extension=file_extension,
    )
    db.add(resource)
    await db.commit()
    await db.refresh(resource)

    return ResourceSchema.model_validate(resource)


async def get_resources_by_lecture_id(
    db: AsyncSession, lecture_id: int
) -> List[ResourceSchema]:
    lec_result = await db.execute(select(Lecture.id).where(Lecture.id == lecture_id))
    if not lec_result.scalar_one_or_none():
        raise NotFoundException(f"Lecture not found with ID: {lecture_id}")

    result = await db.execute(
        select(Resource)
        .where(Resource.lecture_id == lecture_id)
        .order_by(Resource.id.asc())
    )
    resources = result.scalars().all()
    return [ResourceSchema.model_validate(r) for r in resources]


async def delete_resource(
    db: AsyncSession, current_user: User, resource_id: int
) -> None:
    # 1. Fetch resource and verify relationship hierarchy
    result = await db.execute(
        select(Resource)
        .options(
            selectinload(Resource.lecture)
            .selectinload(Lecture.section)
            .selectinload(Section.course)
        )
        .where(Resource.id == resource_id)
    )
    resource = result.scalar_one_or_none()

    if (
        not resource
        or not resource.lecture
        or not resource.lecture.section
        or not resource.lecture.section.course
    ):
        raise NotFoundException(f"Resource not found with ID: {resource_id}")

    # 2. Check instructor ownership
    if resource.lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to delete this resource.")

    # 3. Delete attachment from Cloudflare R2 if URL is set
    if resource.file_url:
        try:
            await delete_file_from_r2_by_url(resource.file_url)
        except Exception as e:
            logger.warning(
                f"Failed to delete file from Cloudflare R2 for resource {resource_id}: {e}. Proceeding with DB cleanup."
            )

    # 4. Remove database entry
    await db.delete(resource)
    await db.commit()
