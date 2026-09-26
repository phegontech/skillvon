# app/services/lecture_service.py
from typing import List
from sqlalchemy import func, select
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
    ManualYouTubeLectureUpdate,
)
from app.services.course_duration_service import update_section_and_course_duration
from app.services.youtube_service import delete_video_from_youtube
from app.utils.video import format_duration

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
        video_id=lecture_in.video_id,
        is_preview=lecture_in.is_preview,
        duration_seconds=lecture_in.duration_seconds,
        duration_string=lecture_in.duration_string,
        position=next_position,
    )
    db.add(lecture)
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
    # 1. Fetch existing lecture and traverse section -> course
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

    # 2. Authorization check
    if lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException(
            "You are not authorized to update this lecture as you are not the instructor of the associated course."
        )

    # 3. Apply non-null updates
    update_data = lecture_in.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if value is not None and hasattr(lecture, field):
            setattr(lecture, field, value)

    await db.commit()
    await db.refresh(lecture)

    return LectureResponse.model_validate(lecture)


async def delete_lecture(db: AsyncSession, current_user: User, lecture_id: int) -> None:
    # 1. Fetch existing lecture along with parent Section and Course
    result = await db.execute(
        select(Lecture)
        .options(selectinload(Lecture.section).selectinload(Section.course))
        .where(Lecture.id == lecture_id)
    )
    lecture = result.scalar_one_or_none()
    if not lecture or not lecture.section or not lecture.section.course:
        raise NotFoundException(f"Lecture not found with id: {lecture_id}")

    # 2. Authorization check
    if lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException(
            "You are not authorized to delete this lecture as you are not the instructor of the associated course."
        )

    # 3. Store references before deleting DB record
    video_id_to_delete = lecture.video_id
    section_id = lecture.section_id

    # 4. If an associated YouTube video exists, delete it from YouTube
    if video_id_to_delete:
        await delete_video_from_youtube(video_id_to_delete)

    # 5. Delete lecture from database
    await db.delete(lecture)
    await db.commit()

    # 6. Recalculate and update cumulative section and course durations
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


async def update_lecture_youtube_manual(
    db: AsyncSession, current_user: User, lecture_in: ManualYouTubeLectureUpdate
) -> LectureResponse:
    # 1. Fetch existing lecture with section and course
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

    # 2. Authorization check
    if lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException(
            "You are not authorized to update this lecture as you are not the instructor of the associated course."
        )

    # 3. Apply manual updates (excluding 'id')
    update_data = lecture_in.model_dump(exclude={"id"}, exclude_unset=True)
    for field, value in update_data.items():
        if hasattr(lecture, field):
            setattr(lecture, field, value)

    # 4. Auto-calculate duration_string from duration_seconds
    lecture.duration_string = format_duration(lecture.duration_seconds)

    await db.commit()
    await db.refresh(lecture)

    # 5. Recalculate and persist section + course cumulative durations
    if lecture.section_id:
        await update_section_and_course_duration(db, lecture.section_id)

    return LectureResponse.model_validate(lecture)
