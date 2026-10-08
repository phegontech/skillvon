# app/services/section_service.py
from typing import List
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload
from app.core.logging import my_logger
from app.exceptions.base import NotFoundException, UnauthorizedException
from app.models.user import User
from app.models.course import Course, Section
from app.schemas.course import SectionCreate, SectionResponse, SectionUpdate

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
    # Eagerly load course so accessing section.course doesn't trigger lazy loading
    result = await db.execute(
        select(Section)
        .options(selectinload(Section.course))
        .where(Section.id == section_in.id)
    )
    section = result.scalar_one_or_none()
    if not section:
        raise NotFoundException(f"Section not found with id: {section_in.id}")

    # Safe to access now
    if section.course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to modify this section.")

    if section_in.title is not None:
        section.title = section_in.title

    await db.commit()
    await db.refresh(section)

    return SectionResponse.model_validate(section)


async def delete_section(db: AsyncSession, current_user: User, section_id: int) -> None:
    # 1. Fetch section and eager-load course for ownership verification
    stmt = (
        select(Section)
        .where(Section.id == section_id)
        .options(joinedload(Section.course))
    )
    result = await db.execute(stmt)
    section = result.scalar_one_or_none()

    if not section:
        raise NotFoundException(f"Section not found with id: {section_id}")

    # 2. Check ownership
    if section.course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to delete this section.")

    # 3. Delete section (PostgreSQL automatically deletes associated lectures)
    await db.delete(section)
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
