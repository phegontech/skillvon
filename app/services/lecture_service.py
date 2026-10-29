# app/services/lecture_service.py
from typing import List
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.logging import my_logger
from app.exceptions.base import NotFoundException, UnauthorizedException
from app.models.user import User
from app.models.course import Lecture, Section
from app.schemas.course import (
    LectureCreate,
    LectureResponse,
    LectureUpdate,
)
from app.services.course_duration_service import update_section_and_course_duration
from app.services.storage_service import delete_file_from_r2_by_url, delete_lecture_r2_folder
from app.utils.video import update_course_section_and_lecture_count

# Get a logger for this file
logger = my_logger(__name__)


async def create_lecture(
    db: AsyncSession, current_user: User, lecture_in: LectureCreate
) -> LectureResponse:
    # 1. Fetch section and traverse relationship to course to check instructor access
    result = await db.execute(
        select(Section)
        .options(selectinload(Section.course))
        .where(Section.id == lecture_in.section_id)
    )
    section = result.scalar_one_or_none()
    if not section or not section.course:
        raise NotFoundException(f"Section not found with id: {lecture_in.section_id}")

    if section.course.instructor_id != current_user.id:
        raise UnauthorizedException(
            "You are not authorized to add lectures to this section."
        )

    # 2. Calculate auto-incremented position inside the target section
    pos_result = await db.execute(
        select(func.coalesce(func.max(Lecture.position), 0)).where(
            Lecture.section_id == section.id
        )
    )
    next_position = pos_result.scalar_one() + 1

    # 3. Instantiate and persist Lecture
    lecture = Lecture(
        section_id=section.id,
        title=lecture_in.title,
        content_type=lecture_in.content_type,
        content_url=lecture_in.content_url,
        is_preview=lecture_in.is_preview,
        duration_seconds=lecture_in.duration_seconds,
        duration_string=lecture_in.duration_string,
        position=next_position,
    )
    db.add(lecture)

    # 4.update course lecture count
    await update_course_section_and_lecture_count(db, section.course.id)
    await db.commit()

    # Re-fetch with eager-loaded resources/links for clean response mapping
    return await get_lecture_by_id(db=db, lecture_id=lecture.id)


async def get_lecture_by_id(db: AsyncSession, lecture_id: int) -> LectureResponse:
    result = await db.execute(
        select(Lecture)
        .options(
            selectinload(Lecture.resources),
            selectinload(Lecture.links),
        )
        .where(Lecture.id == lecture_id)
    )
    lecture = result.scalar_one_or_none()
    if not lecture:
        raise NotFoundException(f"Lecture not found with id: {lecture_id}")

    return LectureResponse.model_validate(lecture)


async def update_lecture(
    db: AsyncSession, current_user: User, lecture_in: LectureUpdate
) -> LectureResponse:
    result = await db.execute(
        select(Lecture)
        .options(
            selectinload(Lecture.section).selectinload(Section.course),
            selectinload(Lecture.resources),
            selectinload(Lecture.links),
        )
        .where(Lecture.id == lecture_in.id)
    )
    lecture = result.scalar_one_or_none()
    if not lecture or not lecture.section or not lecture.section.course:
        raise NotFoundException(f"Lecture not found with id: {lecture_in.id}")

    if lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException("Unauthorized")

    old_section_id = lecture.section_id
    target_section_id = (
        lecture_in.section_id if lecture_in.section_id is not None else old_section_id
    )

    # Verify target section if moving across sections
    if target_section_id != old_section_id:
        target_section_result = await db.execute(
            select(Section)
            .options(selectinload(Section.course))
            .where(Section.id == target_section_id)
        )
        target_section = target_section_result.scalar_one_or_none()
        if not target_section or target_section.course_id != lecture.section.course.id:
            raise NotFoundException("Target section not found.")
        lecture.section_id = target_section_id

    # Update standard fields
    if lecture_in.title is not None:
        lecture.title = lecture_in.title
    if lecture_in.is_preview is not None:
        lecture.is_preview = lecture_in.is_preview
    if lecture_in.content_url is not None:
        lecture.content_url = lecture_in.content_url
    if lecture_in.duration_seconds is not None:
        lecture.duration_seconds = lecture_in.duration_seconds
        lecture.duration_string = lecture_in.duration_string

    # Handle Reordering & Section shifting cleanly
    if target_section_id != old_section_id or (
        lecture_in.position is not None and lecture_in.position != lecture.position
    ):

        # ── FORCE POSTGRES TO DEFER CONSTRAINT VALIDATION FOR THIS TRANSACTION ──
        await db.execute(text("SET CONSTRAINTS uq_lecture_section_position DEFERRED"))

        # 1. Clean up old section sequence if moved cross-section
        if target_section_id != old_section_id:
            old_sec_lectures = (
                (
                    await db.execute(
                        select(Lecture)
                        .where(Lecture.section_id == old_section_id)
                        .order_by(Lecture.position.asc())
                    )
                )
                .scalars()
                .all()
            )

            remaining = [l for l in old_sec_lectures if l.id != lecture.id]
            for idx, l in enumerate(remaining, start=1):
                l.position = idx

        # 2. Re-sequence target section with the lecture inserted at its new position
        target_sec_lectures = (
            (
                await db.execute(
                    select(Lecture)
                    .where(Lecture.section_id == target_section_id)
                    .order_by(Lecture.position.asc())
                )
            )
            .scalars()
            .all()
        )

        target_list = [l for l in target_sec_lectures if l.id != lecture.id]
        new_pos = (
            lecture_in.position
            if lecture_in.position is not None
            else len(target_list) + 1
        )
        new_index = max(0, min(new_pos - 1, len(target_list)))
        target_list.insert(new_index, lecture)

        for idx, l in enumerate(target_list, start=1):
            l.position = idx

        await update_section_and_course_duration(db, old_section_id)
        if target_section_id != old_section_id:
            await update_section_and_course_duration(db, target_section_id)

    await db.commit()
    await db.refresh(lecture)
    return await get_lecture_by_id(db=db, lecture_id=lecture.id)


# async def delete_lecture(db: AsyncSession, current_user: User, lecture_id: int) -> None:
#     result = await db.execute(
#         select(Lecture)
#         .options(selectinload(Lecture.section).selectinload(Section.course))
#         .where(Lecture.id == lecture_id)
#     )
#     lecture = result.scalar_one_or_none()
#     if not lecture or not lecture.section or not lecture.section.course:
#         raise NotFoundException(f"Lecture not found with id: {lecture_id}")

#     if lecture.section.course.instructor_id != current_user.id:
#         raise UnauthorizedException("Unauthorized")

#     content_url = lecture.content_url
#     section_id = lecture.section_id
#     course_id = lecture.section.course.id

#     # 1. Check how many lectures share this exact same R2 content_url BEFORE deleting
#     is_shared = False
#     if content_url:
#         usage_check = await db.execute(
#             select(func.count(Lecture.id)).where(Lecture.content_url == content_url)
#         )
#         total_sharing = usage_check.scalar_one()
#         # If total sharing is greater than 1, it means other lectures (e.g., in the parent course) use it
#         is_shared = total_sharing > 1

#     # 2. Delete the lecture row from database
#     await db.delete(lecture)

#     # 3. Update cached course counts & commit DB state
#     await update_course_section_and_lecture_count(db, course_id)
#     await db.commit()

#     # 4. R2 Safe-Cleanup: Only delete physical files from R2 if NO OTHER lectures shared this content_url
#     if content_url and not is_shared:
#         await delete_lecture_r2_folder(
#             lecture_id
#         )  # Safe to delete from R2 because it's completely orphaned

#     if section_id:
#         await update_section_and_course_duration(db, section_id)


async def delete_lecture(db: AsyncSession, current_user: User, lecture_id: int) -> None:
    result = await db.execute(
        select(Lecture)
        .options(
            selectinload(Lecture.section).selectinload(Section.course),
            selectinload(Lecture.resources),
        )
        .where(Lecture.id == lecture_id)
    )
    lecture = result.scalar_one_or_none()
    if not lecture or not lecture.section or not lecture.section.course:
        raise NotFoundException(f"Lecture not found with id: {lecture_id}")

    if lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException("Unauthorized")

    content_url = lecture.content_url
    section_id = lecture.section_id
    course_id = lecture.section.course.id

    # 1. Delete all attached resources from R2 first
    if lecture.resources:
        for resource in lecture.resources:
            if resource.file_url:
                await delete_file_from_r2_by_url(resource.file_url)

    # 2. Check how many lectures share this exact same R2 content_url BEFORE deleting
    is_shared = False
    if content_url:
        usage_check = await db.execute(
            select(func.count(Lecture.id)).where(Lecture.content_url == content_url)
        )
        total_sharing = usage_check.scalar_one()
        is_shared = total_sharing > 1

    # 3. Delete the lecture row from database (cascade will handle resource rows)
    await db.delete(lecture)

    # 4. Update cached course counts & commit DB state
    await update_course_section_and_lecture_count(db, course_id)
    await db.commit()

    # 5. R2 Safe-Cleanup: Only delete physical files from R2 if NO OTHER lectures shared this content_url
    if content_url and not is_shared:
        await delete_lecture_r2_folder(course_id, lecture.id)

    if section_id:
        await update_section_and_course_duration(db, section_id)
        


async def get_all_lectures_by_section_id(
    db: AsyncSession, section_id: int
) -> List[LectureResponse]:
    result = await db.execute(
        select(Lecture)
        .options(
            selectinload(Lecture.resources),
            selectinload(Lecture.links),
        )
        .where(Lecture.section_id == section_id)
        .order_by(Lecture.position.asc())
    )
    lectures = result.scalars().all()
    return [LectureResponse.model_validate(l) for l in lectures]
