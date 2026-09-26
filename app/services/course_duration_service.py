# add/services/course_duration_service.py
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.logging import my_logger
from app.models.course import Course, Lecture, Section
from app.utils.video import format_duration

logger = my_logger(__name__)


async def update_section_and_course_duration(db: AsyncSession, section_id: int) -> None:
    """Recalculates section and course cumulative durations after lecture video update."""
    # 1. Fetch Section to get course_id
    result = await db.execute(select(Section).where(Section.id == section_id))
    section = result.scalar_one_or_none()
    if not section:
        return

    # 2. Recalculate Section Total Duration
    sec_duration_stmt = select(
        func.coalesce(func.sum(Lecture.duration_seconds), 0)
    ).where(Lecture.section_id == section_id)

    section_total = (await db.execute(sec_duration_stmt)).scalar() or 0
    section.duration_seconds = int(section_total)
    section.duration_string = format_duration(section_total)

    # 3. Recalculate Course Total Duration
    course_duration_stmt = (
        select(func.coalesce(func.sum(Lecture.duration_seconds), 0))
        .join(Section, Section.id == Lecture.section_id)
        .where(Section.course_id == section.course_id)
    )
    course_total = (await db.execute(course_duration_stmt)).scalar() or 0

    course_result = await db.execute(
        select(Course).where(Course.id == section.course_id)
    )
    course = course_result.scalar_one_or_none()

    if course:
        course.duration_seconds = int(course_total)
        course.duration_string = format_duration(course_total)

    # Commit updated section and course durations
    await db.commit()
