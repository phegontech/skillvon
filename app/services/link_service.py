# app/services/link_service.py
from typing import List
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.logging import my_logger
from app.exceptions.base import NotFoundException, UnauthorizedException
from app.models.user import User
from app.models.course import Lecture, Link, Section
from app.schemas.course import LinkCreate, LinkSchema



# Get a logger for this file
logger = my_logger(__name__)

async def add_link_to_lecture(
    db: AsyncSession, current_user: User, dto: LinkCreate
) -> LinkSchema:
    # 1. Fetch lecture and traverse section -> course to verify ownership
    result = await db.execute(
        select(Lecture)
        .options(selectinload(Lecture.section).selectinload(Section.course))
        .where(Lecture.id == dto.lecture_id)
    )
    lecture = result.scalar_one_or_none()

    if not lecture or not lecture.section or not lecture.section.course:
        raise NotFoundException(f"Lecture not found with ID: {dto.lecture_id}")

    if lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to add a link to this lecture.")

    # 2. Instantiate and persist link
    link = Link(
        lecture_id=lecture.id,
        title=dto.title,
        url=dto.url,
    )
    db.add(link)
    await db.commit()
    await db.refresh(link)

    return LinkSchema.model_validate(link)


async def get_links_by_lecture_id(
    db: AsyncSession, lecture_id: int
) -> List[LinkSchema]:
    # Validate lecture existence
    lec_result = await db.execute(select(Lecture.id).where(Lecture.id == lecture_id))
    if not lec_result.scalar_one_or_none():
        raise NotFoundException(f"Lecture not found with ID: {lecture_id}")

    result = await db.execute(
        select(Link).where(Link.lecture_id == lecture_id).order_by(Link.id.asc())
    )
    links = result.scalars().all()
    return [LinkSchema.model_validate(l) for l in links]


async def delete_link(db: AsyncSession, current_user: User, link_id: int) -> None:
    result = await db.execute(
        select(Link)
        .options(
            selectinload(Link.lecture)
            .selectinload(Lecture.section)
            .selectinload(Section.course)
        )
        .where(Link.id == link_id)
    )
    link = result.scalar_one_or_none()

    if not link or not link.lecture or not link.lecture.section or not link.lecture.section.course:
        raise NotFoundException(f"Link not found with ID: {link_id}")

    if link.lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to delete this link.")

    await db.delete(link)
    await db.commit()