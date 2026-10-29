# app/services/section_service.py
from typing import List
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload
from app.core.logging import my_logger
from app.exceptions.base import BadRequestException, NotFoundException, UnauthorizedException
from app.models.user import User
from app.models.course import Course, Lecture, Section
from app.schemas.course import SectionCreate, SectionResponse, SectionUpdate
from app.services.storage_service import delete_file_from_r2_by_url, delete_lecture_r2_folder
from app.utils.video import update_course_section_and_lecture_count

# Get a logger for this file
logger = my_logger(__name__)


async def create_section(
    db: AsyncSession, current_user: User, section_in: SectionCreate
) -> SectionResponse:
    # 1. Fetch course and verify instructor authorization
    result = await db.execute(select(Course).where(Course.id == section_in.course_id))
    course = result.scalar_one_or_none()
    if not course:
        raise NotFoundException(f"Course not found with id: {section_in.course_id}")

    if course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to modify this course.")

    # 2. Calculate next position automatically using MAX(position) + 1
    pos_result = await db.execute(
        select(func.coalesce(func.max(Section.position), 0)).where(
            Section.course_id == course.id
        )
    )
    next_position = pos_result.scalar_one() + 1

    # 3. Create and persist section
    section = Section(
        course_id=course.id,
        title=section_in.title,
        position=next_position,
    )
    db.add(section)

    # recalculate and update course lecture and section count
    await update_course_section_and_lecture_count(db, course.id)
    await db.commit()
    await db.refresh(section)

    return SectionResponse.model_validate(section)


async def get_section_by_id(db: AsyncSession, section_id: int) -> SectionResponse:
    result = await db.execute(select(Section).where(Section.id == section_id))
    section = result.scalar_one_or_none()
    if not section:
        raise NotFoundException(f"Section not found with id: {section_id}")

    return SectionResponse.model_validate(section)


async def update_section(
    db: AsyncSession, current_user: User, section_in: SectionUpdate
) -> SectionResponse:
    result = await db.execute(
        select(Section)
        .options(selectinload(Section.course))
        .where(Section.id == section_in.id)
    )
    section = result.scalar_one_or_none()
    if not section:
        raise NotFoundException(f"Section not found with id: {section_in.id}")

    if section.course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to modify this section.")

    if section_in.title is not None:
        section.title = section_in.title

    # Handle position reordering safely
    if section_in.position is not None and section_in.position != section.position:

        # ── FORCE POSTGRES TO DEFER CONSTRAINT VALIDATION ──
        await db.execute(text("SET CONSTRAINTS uq_section_course_position DEFERRED"))

        sections_result = await db.execute(
            select(Section)
            .where(Section.course_id == section.course_id)
            .order_by(Section.position.asc())
        )
        sections = [s for s in sections_result.scalars().all() if s.id != section.id]

        # Fixed the typo here (- 1 instead of missing operator)
        new_index = max(0, min(section_in.position - 1, len(sections)))
        sections.insert(new_index, section)

        for idx, s in enumerate(sections, start=1):
            s.position = idx

    await db.commit()
    await db.refresh(section)

    return SectionResponse.model_validate(section)


# async def delete_section(db: AsyncSession, current_user: User, section_id: int) -> None:
#     stmt = (
#         select(Section)
#         .where(Section.id == section_id)
#         .options(joinedload(Section.course))
#     )
#     result = await db.execute(stmt)
#     section = result.scalar_one_or_none()

#     if not section:
#         raise NotFoundException(f"Section not found with id: {section_id}")

#     if section.course.instructor_id != current_user.id:
#         raise UnauthorizedException("You are not authorized to delete this section.")

#     await db.delete(section)

#     # Recalculate both section & lecture counts
#     await update_course_section_and_lecture_count(db, section.course.id)
#     await db.commit()



async def delete_section(db: AsyncSession, current_user: User, section_id: int) -> None:
    stmt = (
        select(Section)
        .options(
            joinedload(Section.course),
            selectinload(Section.lectures).selectinload(Lecture.resources)
        )
        .where(Section.id == section_id)
    )
    result = await db.execute(stmt)
    section = result.scalar_one_or_none()

    if not section:
        raise NotFoundException(f"Section not found with id: {section_id}")

    if section.course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to delete this section.")

    course_id = section.course.id

    # 1. Check if any lecture in this section is shared with other courses (clone dependency)
    if section.lectures:
        for lecture in section.lectures:
            if lecture.content_url:
                usage_check = await db.execute(
                    select(func.count(Lecture.id)).where(Lecture.content_url == lecture.content_url)
                )
                total_sharing = usage_check.scalar_one()
                if total_sharing > 1:
                    raise BadRequestException(
                        "Cannot delete section because its lecture videos are shared with other courses (clone dependency)."
                    )

    # 2. Clean up all lectures and resources in this section from R2
    if section.lectures:
        for lecture in section.lectures:
            # Delete lecture resources from R2
            if lecture.resources:
                for resource in lecture.resources:
                    if resource.file_url:
                        await delete_file_from_r2_by_url(resource.file_url)

            # Delete lecture HLS folder from R2 (safe since total_sharing <= 1)
            if lecture.content_url:
                await delete_lecture_r2_folder(course_id, lecture.id)

    # 3. Delete the section from database
    await db.delete(section)

    # 4. Recalculate both section & lecture counts and commit
    await update_course_section_and_lecture_count(db, course_id)
    await db.commit()


async def get_all_sections_by_course_id(
    db: AsyncSession, course_id: int
) -> List[SectionResponse]:
    result = await db.execute(
        select(Section)
        .where(Section.course_id == course_id)
        .order_by(Section.position.asc())
    )
    sections = result.scalars().all()
    return [SectionResponse.model_validate(s) for s in sections]
