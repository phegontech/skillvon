# app/services/course_service.py
import uuid
import re
import json
from typing import AsyncGenerator
import asyncio
from fastapi import BackgroundTasks, UploadFile
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.logging import my_logger
from app.models.category import Category
from app.core.config import settings
from app.exceptions.base import (
    BadRequestException,
    ForbiddenException,
    NotFoundException,
    UnauthorizedException,
)
from app.models.user import User
from app.enums.enum import (
    CourseStatus,
    EnrollmentStatus,
    UserRole,
)
from app.models.course import Course, Lecture, Section
from app.models.enrollment import Enrollment
from app.models.review import Review
from app.schemas.course import (
    CourseCreate,
    CourseSummaryResponse,
    CourseDetailResponse,
    CourseUpdate,
)
from app.services.category_service import get_parent_category_ids_with_subcategories
from app.services.email_service import send_email
from app.services.storage_service import delete_file_from_r2_by_url, upload_file_to_r2
from app.services.youtube_service import (
    add_video_to_playlist,
    create_course_playlist,
    upload_video_to_youtube,
    delete_video_from_youtube,
)

# Get a logger for this file
logger = my_logger(__name__)


async def create_course(
    db: AsyncSession, dto: CourseCreate, instructor: User
) -> CourseSummaryResponse:
    if not instructor.has_role(UserRole.INSTRUCTOR):
        raise UnauthorizedException("Only instructors can create courses.")

    stmt = select(Category).where(Category.id.in_(dto.category_ids))
    res = await db.execute(stmt)
    categories = res.scalars().all()

    if len(categories) != len(dto.category_ids):
        raise NotFoundException("One or more categories were not found.")

    # Auto-generate unique slug from title
    final_slug = await generate_unique_course_slug(db, title=dto.title)

    # 1. Create unlisted YouTube playlist with course title
    youtube_playlist_id = await create_course_playlist(
        title=dto.title,
        description=dto.subtitle
        or dto.description
        or f"Course playlist for {dto.title}",
    )

    course = Course(
        title=dto.title,
        slug=final_slug,
        subtitle=dto.subtitle,
        description=dto.description,
        price=dto.price,
        is_free=dto.is_free,
        instructor_id=instructor.id,
        categories=list(categories),
        status=CourseStatus.DRAFT,
        youtube_playlist_id=youtube_playlist_id,
    )
    db.add(course)
    await db.commit()

    # Refresh scalar defaults (id, created_at, updated_at, average_rating, etc.)
    await db.refresh(course)

    return CourseSummaryResponse.model_validate(course, from_attributes=True)


async def update_course(
    db: AsyncSession, course_id: int, dto: CourseUpdate, instructor: User
) -> CourseSummaryResponse:
    # 1. Extract set fields from DTO first to determine if we need eager loading
    update_data = dto.model_dump(exclude_unset=True)
    has_category_update = "category_ids" in update_data

    # 2. Fetch course (eager load categories only if we are updating them or serializing them)
    stmt = select(Course).where(Course.id == course_id)
    if has_category_update:
        stmt = stmt.options(selectinload(Course.categories))

    res = await db.execute(stmt)
    course = res.scalar_one_or_none()

    if not course:
        raise NotFoundException(f"Course not found with ID: {course_id}")

    if course.instructor_id != instructor.id:
        raise UnauthorizedException("You are not authorized to modify this course.")

    # 3. Handle many-to-many categories update explicitly
    if has_category_update:
        category_ids = update_data.pop("category_ids")
        if category_ids is not None:
            unique_ids = set(category_ids)
            cat_stmt = select(Category).where(Category.id.in_(unique_ids))
            cat_res = await db.execute(cat_stmt)
            new_categories = list(cat_res.scalars().all())

            if len(new_categories) != len(unique_ids):
                raise NotFoundException("One or more categories were not found.")

            course.categories = new_categories

    # 4. Apply remaining scalar updates dynamically
    for field, value in update_data.items():
        setattr(course, field, value)

    await db.commit()
    await db.refresh(course)

    return CourseSummaryResponse.model_validate(course, from_attributes=True)


async def get_course_by_id_or_slug(
    db: AsyncSession, identifier: str
) -> CourseDetailResponse:
    lecture_loader = selectinload(Course.sections).selectinload(Section.lectures)

    # Use isdigit() to check for numeric ID ("5") vs slug ("vue-3-mastery")
    if identifier.isdigit():
        filter_condition = Course.id == int(identifier)
    else:
        filter_condition = Course.slug == identifier

    stmt = (
        select(Course)
        .options(
            selectinload(Course.categories),
            lecture_loader.selectinload(Lecture.resources),
            lecture_loader.selectinload(Lecture.links),
        )
        .where(filter_condition)
    )

    res = await db.execute(stmt)
    course = res.scalar_one_or_none()

    if not course:
        raise NotFoundException(f"Course not found with identifier: {identifier}")

    return CourseDetailResponse.model_validate(course, from_attributes=True)


async def get_course_learning_by_id_or_slug_for_enrolled_users(
    db: AsyncSession, identifier: str, user_id: int
) -> CourseDetailResponse:
    lecture_loader = selectinload(Course.sections).selectinload(Section.lectures)

    # 1. Determine lookup condition
    filter_condition = (
        Course.id == int(identifier)
        if identifier.isdigit()
        else Course.slug == identifier
    )

    # 2. Fetch course with relations
    stmt = (
        select(Course)
        .options(
            selectinload(Course.categories),
            lecture_loader.selectinload(Lecture.resources),
            lecture_loader.selectinload(Lecture.links),
        )
        .where(filter_condition)
    )

    res = await db.execute(stmt)
    course = res.scalar_one_or_none()

    if not course:
        raise NotFoundException(f"Course not found with identifier: {identifier}")

    # 3. Fetch user's Enrollment record
    enrollment_stmt = select(Enrollment).where(
        Enrollment.student_id == user_id,
        Enrollment.course_id == course.id,
        Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
    )
    enrollment = await db.scalar(enrollment_stmt)

    if not enrollment:
        raise ForbiddenException("You are not enrolled in this course.")

    return CourseDetailResponse.model_validate(course, from_attributes=True)


async def search_and_get_all_courses(
    db: AsyncSession,
    search: str | None = None,
    category_identifier: str | int | None = None,
    status: CourseStatus | None = None,
    page: int = 1,
    size: int = 100,
) -> tuple[list[CourseSummaryResponse], int]:
    # 1. Base query without any eager loading options
    stmt = select(Course)

    # 2. Resolve Category ID or Slug
    if category_identifier is not None:
        target_category_id = await resolve_category_id(db, category_identifier)
        if target_category_id:
            cat_ids = await get_parent_category_ids_with_subcategories(
                db, target_category_id
            )
            stmt = stmt.join(Course.categories).where(Category.id.in_(cat_ids))
        else:
            # Category slug/ID provided but doesn't exist -> Return empty result
            return [], 0

    if search:
        pattern = f"%{search.lower()}%"
        stmt = stmt.where(
            func.lower(Course.title).like(pattern)
            | func.lower(Course.subtitle).like(pattern)
            | func.lower(Course.description).like(pattern)
        )

    if status:
        stmt = stmt.where(Course.status == status)

    # Calculate total count
    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    # Paginate and execute
    stmt = stmt.order_by(Course.id.desc()).offset((page - 1) * size).limit(size)
    res = await db.execute(stmt)
    courses = res.scalars().unique().all()

    # 3. Serialize to CourseSummaryResponse
    return [
        CourseSummaryResponse.model_validate(c, from_attributes=True) for c in courses
    ], total


async def get_popular_courses(db: AsyncSession) -> list[CourseSummaryResponse]:
    stmt = (
        select(Course)
        # 1. Filter only courses that are published/live
        .where(Course.status == CourseStatus.LIVE)
        # 2. Sort by total_enrollments DESC, then total_reviews DESC, then average_rating DESC
        .order_by(
            desc(Course.total_enrollments),
            desc(Course.total_reviews),
            desc(Course.average_rating),
        )
        # 3. Grab top 10
        .limit(10)
    )

    res = await db.execute(stmt)
    courses = res.scalars().all()

    return [
        CourseSummaryResponse.model_validate(c, from_attributes=True) for c in courses
    ]


async def get_instructor_courses(
    db: AsyncSession,
    instructor: User,
    search: str | None = None,
    page: int = 1,
    size: int = 100,
) -> tuple[list[CourseSummaryResponse], int]:
    stmt = select(Course).where(Course.instructor_id == instructor.id)

    if search:
        pattern = f"%{search.lower()}%"
        stmt = stmt.where(
            func.lower(Course.title).like(pattern)
            | func.lower(Course.subtitle).like(pattern)
            | func.lower(Course.description).like(pattern)
        )

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    stmt = stmt.order_by(Course.id.desc()).offset((page - 1) * size).limit(size)
    res = await db.execute(stmt)
    courses = res.scalars().unique().all()

    return [
        CourseSummaryResponse.model_validate(c, from_attributes=True) for c in courses
    ], total


async def delete_course(db: AsyncSession, course_id: int, current_user: User) -> None:
    course = await db.get(Course, course_id)
    if not course:
        raise NotFoundException("Course not found.")

    is_admin = current_user.has_role(UserRole.ADMIN)
    if not is_admin and course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to delete this course.")

    await db.delete(course)
    await db.commit()


async def upload_course_cover(
    db: AsyncSession, course_id: int, file: UploadFile, current_user: User
) -> str:
    course = await db.get(Course, course_id)
    if not course:
        raise NotFoundException("Course not found.")

    if course.instructor_id != current_user.id:
        raise BadRequestException("User is not the owner of the course.")

    if course.cover_image_url:
        await delete_file_from_r2_by_url(course.cover_image_url)

    ext = file.filename.rsplit(".", 1)[-1] if "." in file.filename else "jpg"
    r2_key = f"cover/{uuid.uuid4().hex[:8]}_{file.filename}"
    url = await upload_file_to_r2(r2_key, file)

    course.cover_image_url = url
    db.add(course)
    await db.commit()
    return url


async def process_promotional_video_upload_stream(
    db: AsyncSession,
    course_id: int,
    file: UploadFile,
    current_user: User,
) -> AsyncGenerator[str, None]:
    """Streams promotional video upload progress percentages and final response via SSE.

    Ensures the promotional video is inserted at position 0 (the top) of the course playlist.
    """

    # 1. Authorize & Fetch Course
    course = await db.get(Course, course_id)

    if not course:
        yield json.dumps({"status": "error", "message": "Course not found."})
        return

    if course.instructor_id != current_user.id:
        yield json.dumps({"status": "error", "message": "Unauthorized."})
        return

    # Yield initial state
    yield json.dumps(
        {"status": "processing", "progress": 0, "message": "Preparing upload..."}
    )

    # 2. Ensure YouTube Playlist Exists for this Course
    if not course.youtube_playlist_id:
        playlist_id = await create_course_playlist(
            title=course.title,
            description=f"Course playlist for: {course.title}",
        )
        if playlist_id:
            course.youtube_playlist_id = playlist_id
            db.add(course)
            await db.commit()
            await db.refresh(course)

    # 3. Clean up existing promotional video from YouTube if replacing
    if course.promotional_video_url:
        # Extracts 'oYB4lnVClnM' from 'https://youtu.be/oYB4lnVClnM'
        old_video_id = course.promotional_video_url.rstrip("/").split("/")[-1]
        if old_video_id and old_video_id != "youtu.be":
            logger.info(
                f"Deleting old promotional video '{old_video_id}' from YouTube..."
            )
            await delete_video_from_youtube(old_video_id)

    # 4. Queue & callback setup for thread-safe progress ticks
    loop = asyncio.get_running_loop()
    progress_queue: asyncio.Queue[int] = asyncio.Queue()

    def sync_progress_callback(pct: int):
        loop.call_soon_threadsafe(progress_queue.put_nowait, pct)

    # 5. Offload background upload task
    upload_task = asyncio.create_task(
        upload_video_to_youtube(
            file=file,
            title=f"Promotional Video - {course.title}",
            description=f"Course promotional video for {course.title}",
            category_id="27",
            privacy_status="unlisted",
            progress_callback=sync_progress_callback,
        )
    )

    # 6. Stream SSE progress updates as ticks arrive
    while not upload_task.done():
        try:
            pct = await asyncio.wait_for(progress_queue.get(), timeout=0.5)
            yield json.dumps(
                {
                    "status": "uploading",
                    "progress": pct,
                    "message": f"Uploading to YouTube: {pct}%",
                }
            )
        except asyncio.TimeoutError:
            continue

    # 7. Collect uploaded video metadata
    yt_data = await upload_task
    video_id = yt_data.get("video_id")
    promotional_video_url = yt_data.get("short_url")

    # 8. Force insert into position 0 (the top of the playlist)
    if video_id and course.youtube_playlist_id:
        await add_video_to_playlist(
            playlist_id=course.youtube_playlist_id,
            video_id=video_id,
            position=0,  # <-- Position 0 places it at the very top
        )

    # 9. Update DB and return response
    course.promotional_video_url = promotional_video_url
    db.add(course)
    await db.commit()
    await db.refresh(course)

    # Final completed SSE event
    yield json.dumps(
        {
            "status": "completed",
            "progress": 100,
            "promotional_video_url": promotional_video_url,
            "message": "Promotional video uploaded successfully to top of playlist.",
        }
    )


async def submit_course_for_review(
    db: AsyncSession,
    course_id: int,
    current_user: User,
    background_tasks: BackgroundTasks,
) -> None:
    course = await db.get(Course, course_id)
    if not course:
        raise NotFoundException("Course not found.")

    if course.instructor_id != current_user.id:
        raise BadRequestException("You are not authorized to submit this course.")

    if course.status not in (CourseStatus.DRAFT, CourseStatus.CHANGES_REQUESTED):
        raise BadRequestException(
            "Course must be in DRAFT or CHANGES_REQUESTED status."
        )

    course.status = CourseStatus.UNDER_REVIEW
    db.add(course)
    await db.commit()

    background_tasks.add_task(
        send_email,
        recipient=settings.ADMIN_NOTIFICATION_EMAIL,
        subject=f"New Course Submitted: {course.title}",
        template_name="email/admin-notification",
        template_variables={
            "courseTitle": course.title,
            "instructorName": current_user.full_name,
        },
    )


async def approve_course(
    db: AsyncSession, course_id: int, background_tasks: BackgroundTasks
) -> None:
    stmt = (
        select(Course)
        .options(selectinload(Course.instructor))
        .where(Course.id == course_id)
    )
    res = await db.execute(stmt)
    course = res.scalar_one_or_none()
    if not course:
        raise NotFoundException("Course not found.")

    course.status = CourseStatus.LIVE
    db.add(course)
    await db.commit()

    instructor_name = (
        course.instructor.full_name if course.instructor else "Valued Member"
    )

    background_tasks.add_task(
        send_email,
        recipient=course.instructor.email,
        subject=f"Course Approved: {course.title}",
        template_name="email/course-approved",
        template_variables={
            "courseTitle": course.title,
            "instructorName": instructor_name,
        },
    )


async def request_changes(
    db: AsyncSession, course_id: int, feedback: str, background_tasks: BackgroundTasks
) -> None:
    stmt = (
        select(Course)
        .options(selectinload(Course.instructor))
        .where(Course.id == course_id)
    )
    res = await db.execute(stmt)
    course = res.scalar_one_or_none()
    if not course:
        raise NotFoundException("Course not found.")

    course.status = CourseStatus.CHANGES_REQUESTED
    db.add(course)
    await db.commit()

    instructor_name = course.instructor.full_name if course.instructor else "Valued Member"

    background_tasks.add_task(
        send_email,
        recipient=course.instructor.email,
        subject=f"Changes Required: {course.title}",
        template_name="email/changes-requested",
        template_variables={
            "courseTitle": course.title,
            "instructorName": instructor_name,
            "feedback": feedback,
        },
    )


# HELPER FUNCTION
def slugify(text: str) -> str:
    """Converts a string to a lowercased, dash-separated URL slug."""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"[-\s]+", "-", text).strip("-")


async def generate_unique_course_slug(
    db: AsyncSession, title: str, exclude_course_id: int | None = None
) -> str:
    # 1. Truncate base slug to max 90 chars (matching String(90))
    base_slug = slugify(title)[:90].rstrip("-")

    # 2. Check if base_slug already exists
    query = select(Course).where(Course.slug == base_slug)
    if exclude_course_id is not None:
        query = query.where(Course.id != exclude_course_id)

    existing = await db.execute(query)
    if not existing.scalar_one_or_none():
        return base_slug

    # 3. Collision handling: Reserve 6 slots for "-XXXXX" suffix (90 - 6 = 84 chars)
    trimmed_base = base_slug[:84].rstrip("-")

    while True:
        random_suffix = uuid.uuid4().hex[:5]
        candidate_slug = f"{trimmed_base}-{random_suffix}"

        check_query = select(Course).where(Course.slug == candidate_slug)
        if exclude_course_id is not None:
            check_query = check_query.where(Course.id != exclude_course_id)

        exists = await db.execute(check_query)
        if not exists.scalar_one_or_none():
            return candidate_slug


async def resolve_category_id(db: AsyncSession, identifier: str | int) -> int | None:
    """
    Resolves a category ID or slug string to a numeric Category.id.
    Handles edge cases where a slug contains digits (e.g. slug = "2" or "2026").
    """
    val_str = str(identifier).strip()
    if not val_str:
        return None

    # 1. If it's numeric, check if it matches an actual Primary Key ID first
    if val_str.isdigit():
        cat_id = int(val_str)
        res = await db.execute(select(Category.id).where(Category.id == cat_id))
        found_id = res.scalar_one_or_none()
        if found_id is not None:
            return found_id

    # 2. Fallback: Lookup by Category.slug (handles string slugs AND numeric slugs like "2")
    res = await db.execute(select(Category.id).where(Category.slug == val_str))
    return res.scalar_one_or_none()
