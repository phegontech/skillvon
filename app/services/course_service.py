# # app/services/course_service.py
# import uuid
# import re
# import os
# import tempfile
# import asyncio
# from decimal import Decimal
# from fastapi import BackgroundTasks, UploadFile
# from sqlalchemy import desc, func, select
# from sqlalchemy.ext.asyncio import AsyncSession
# from sqlalchemy.orm import selectinload
# from app.core.logging import my_logger
# from app.db.database import AsyncSessionLocal
# from app.models.category import Category
# from app.core.config import settings
# from app.exceptions.base import (
#     BadRequestException,
#     ForbiddenException,
#     NotFoundException,
#     UnauthorizedException,
# )
# from app.models.user import User
# from app.enums.enum import (
#     CourseStatus,
#     EnrollmentStatus,
#     UserRole,
# )
# from app.models.course import Course, Lecture, Section
# from app.models.enrollment import Enrollment
# from app.schemas.course import (
#     CourseCloneDto,
#     CourseCreate,
#     CourseSummaryResponse,
#     CourseDetailResponse,
#     CourseUpdate,
# )
# from app.services.category_service import get_parent_category_ids_with_subcategories
# from app.services.email_service import send_email
# from app.services.promo_service import calculate_effective_price, is_global_promo_active
# from app.services.storage_service import (
#     delete_file_from_r2_by_url,
#     delete_lecture_r2_folder,
#     delete_promotional_video_r2_folder,
#     upload_file_to_r2,
# )
# from app.services.upload_progress_store import progress_store
# from app.services.video_transcode_service import transcode_and_upload_hls
# from app.utils.video import (
#     format_duration,
#     get_video_duration_seconds,
#     update_course_section_and_lecture_count,
# )

# # Get a logger for this file
# logger = my_logger(__name__)


# async def _enrich_summary_response(
#     db: AsyncSession, course: Course, promo_active: bool | None = None
# ) -> CourseSummaryResponse:
#     """Helper to inject computed promo pricing into CourseSummaryResponse."""
#     if promo_active is None:
#         promo_active = await is_global_promo_active(db)

#     summary = CourseSummaryResponse.model_validate(course, from_attributes=True)
#     base_price = course.price or Decimal("0.00")
#     summary.promo_price = calculate_effective_price(base_price, course.id, promo_active)
#     summary.is_promo_active = promo_active
#     return summary


# async def _enrich_detail_response(
#     db: AsyncSession, course: Course, promo_active: bool | None = None
# ) -> CourseDetailResponse:
#     """Helper to inject computed promo pricing into CourseDetailResponse."""
#     if promo_active is None:
#         promo_active = await is_global_promo_active(db)

#     detail = CourseDetailResponse.model_validate(course, from_attributes=True)
#     base_price = course.price or Decimal("0.00")
#     detail.promo_price = calculate_effective_price(base_price, course.id, promo_active)
#     detail.is_promo_active = promo_active
#     return detail


# async def create_course(
#     db: AsyncSession, dto: CourseCreate, instructor: User
# ) -> CourseSummaryResponse:
#     if not instructor.has_role(UserRole.INSTRUCTOR):
#         raise UnauthorizedException("Only instructors can create courses.")

#     stmt = select(Category).where(Category.id.in_(dto.category_ids))
#     res = await db.execute(stmt)
#     categories = res.scalars().all()

#     if len(categories) != len(dto.category_ids):
#         raise NotFoundException("One or more categories were not found.")

#     # Auto-generate unique slug from title
#     final_slug = await generate_unique_course_slug(db, title=dto.title)

#     course = Course(
#         title=dto.title,
#         slug=final_slug,
#         subtitle=dto.subtitle,
#         description=dto.description,
#         price=dto.price,
#         is_free=dto.is_free,
#         instructor_id=instructor.id,
#         categories=list(categories),
#         status=CourseStatus.DRAFT,
#     )
#     db.add(course)
#     await db.commit()

#     # Refresh scalar defaults (id, created_at, updated_at, average_rating, etc.)
#     await db.refresh(course)

#     return CourseSummaryResponse.model_validate(course, from_attributes=True)


# async def clone_course(
#     db: AsyncSession, source_course_id: int, instructor: User, dto: CourseCloneDto
# ) -> Course:
#     # 1. Fetch source course with sections and lectures eagerly loaded
#     result = await db.execute(
#         select(Course)
#         .options(
#             selectinload(Course.sections).selectinload(Section.lectures),
#             selectinload(Course.categories),
#         )
#         .where(Course.id == source_course_id)
#     )
#     source_course = result.scalar_one_or_none()

#     if not source_course:
#         raise NotFoundException(f"Source course not found with ID: {source_course_id}")

#     if source_course.instructor_id != instructor.id:
#         raise UnauthorizedException("You are not authorized to clone this course.")

#     # 2. Generate slug automatically
#     final_slug = await generate_unique_course_slug(db, title=dto.new_title)

#     # 3. Create the new cloned course header
#     cloned_course = Course(
#         title=dto.new_title,
#         slug=final_slug,
#         subtitle=source_course.subtitle,
#         description=source_course.description,
#         price=source_course.price,
#         is_free=source_course.is_free,
#         is_cloned=True,
#         instructor_id=instructor.id,
#         categories=list(source_course.categories),
#         status=CourseStatus.DRAFT,
#         cover_image_url=None,
#         promotional_video_url=None,
#         duration_seconds=0,  # Will be calculated based on cloned lectures
#         total_sections=0,
#         total_lectures=0,
#     )
#     db.add(cloned_course)
#     await db.flush()  # Generate cloned_course.id

#     # 4. Build a lookup map if selective cloning was requested
#     selected_sections_map = {}
#     if dto.sections:
#         for s in dto.sections:
#             # Store lecture IDs in a set for O(1) lookups, or None if whole section is wanted
#             selected_sections_map[s.section_id] = (
#                 set(s.lecture_ids) if s.lecture_ids else None
#             )

#     # 5. Iterate through source sections and apply selection rules
#     for src_section in source_course.sections:
#         # If filtering is active, skip sections not requested by the user
#         if dto.sections is not None:
#             if src_section.id not in selected_sections_map:
#                 continue
#             allowed_lecture_ids = selected_sections_map[src_section.id]
#         else:
#             allowed_lecture_ids = None  # Clone all lectures in this section

#         # Filter lectures based on selection rules
#         lectures_to_clone = []
#         for src_lecture in src_section.lectures:
#             if allowed_lecture_ids is None or src_lecture.id in allowed_lecture_ids:
#                 lectures_to_clone.append(src_lecture)

#         # Clone the section
#         cloned_section = Section(
#             course_id=cloned_course.id,
#             title=src_section.title,
#             position=src_section.position,
#         )
#         db.add(cloned_section)
#         await db.flush()  # Generate cloned_section.id

#         # Clone the selected lectures (sharing R2 content_url strings)
#         for src_lecture in lectures_to_clone:
#             cloned_lecture = Lecture(
#                 section_id=cloned_section.id,
#                 title=src_lecture.title,
#                 content_type=src_lecture.content_type,
#                 content_url=src_lecture.content_url,  # <-- Shares parent R2 asset safely!
#                 is_preview=src_lecture.is_preview,
#                 duration_seconds=src_lecture.duration_seconds,
#                 duration_string=src_lecture.duration_string,
#                 position=src_lecture.position,
#             )
#             db.add(cloned_lecture)

#     # 6. Automatically recalculate sections count, lecture count, and total duration
#     await update_course_section_and_lecture_count(db, cloned_course.id)

#     # Optional: Recalculate duration for the new subset of lectures
#     total_duration = (
#         await db.scalar(
#             select(func.coalesce(func.sum(Lecture.duration_seconds), 0))
#             .join(Section, Lecture.section_id == Section.id)
#             .where(Section.course_id == cloned_course.id)
#         )
#         or 0
#     )
#     cloned_course.duration_seconds = total_duration
#     cloned_course.duration_string = format_duration(float(total_duration))

#     await db.commit()
#     await db.refresh(cloned_course)
#     return cloned_course


# async def update_course(
#     db: AsyncSession, course_id: int, dto: CourseUpdate, instructor: User
# ) -> CourseSummaryResponse:
#     update_data = dto.model_dump(exclude_unset=True)
#     has_category_update = "category_ids" in update_data

#     stmt = select(Course).where(Course.id == course_id)
#     if has_category_update:
#         stmt = stmt.options(selectinload(Course.categories))

#     res = await db.execute(stmt)
#     course = res.scalar_one_or_none()

#     if not course:
#         raise NotFoundException(f"Course not found with ID: {course_id}")

#     if course.instructor_id != instructor.id:
#         raise UnauthorizedException("You are not authorized to modify this course.")

#     if has_category_update:
#         category_ids = update_data.pop("category_ids")
#         if category_ids is not None:
#             unique_ids = set(category_ids)
#             cat_stmt = select(Category).where(Category.id.in_(unique_ids))
#             cat_res = await db.execute(cat_stmt)
#             new_categories = list(cat_res.scalars().all())

#             if len(new_categories) != len(unique_ids):
#                 raise NotFoundException("One or more categories were not found.")

#             course.categories = new_categories

#     for field, value in update_data.items():
#         setattr(course, field, value)

#     await db.commit()
#     await db.refresh(course)

#     return CourseSummaryResponse.model_validate(course, from_attributes=True)


# async def get_course_by_id_or_slug(
#     db: AsyncSession, identifier: str
# ) -> CourseDetailResponse:
#     lecture_loader = selectinload(Course.sections).selectinload(Section.lectures)

#     if identifier.isdigit():
#         filter_condition = Course.id == int(identifier)
#     else:
#         filter_condition = Course.slug == identifier

#     stmt = (
#         select(Course)
#         .options(
#             selectinload(Course.categories),
#             lecture_loader.selectinload(Lecture.resources),
#             lecture_loader.selectinload(Lecture.links),
#         )
#         .where(filter_condition)
#     )

#     res = await db.execute(stmt)
#     course = res.scalar_one_or_none()

#     if not course:
#         raise NotFoundException(f"Course not found with identifier: {identifier}")

#     return CourseDetailResponse.model_validate(course, from_attributes=True)


# async def get_course_learning_by_id_or_slug_for_enrolled_users(
#     db: AsyncSession, identifier: str, user_id: int
# ) -> CourseDetailResponse:
#     lecture_loader = selectinload(Course.sections).selectinload(Section.lectures)

#     filter_condition = (
#         Course.id == int(identifier)
#         if identifier.isdigit()
#         else Course.slug == identifier
#     )

#     stmt = (
#         select(Course)
#         .options(
#             selectinload(Course.categories),
#             lecture_loader.selectinload(Lecture.resources),
#             lecture_loader.selectinload(Lecture.links),
#         )
#         .where(filter_condition)
#     )

#     res = await db.execute(stmt)
#     course = res.scalar_one_or_none()

#     if not course:
#         raise NotFoundException(f"Course not found with identifier: {identifier}")

#     enrollment_stmt = select(Enrollment).where(
#         Enrollment.student_id == user_id,
#         Enrollment.course_id == course.id,
#         Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
#     )
#     enrollment = await db.scalar(enrollment_stmt)

#     if not enrollment:
#         raise ForbiddenException("You are not enrolled in this course.")

#     return CourseDetailResponse.model_validate(course, from_attributes=True)


# async def search_and_get_all_courses(
#     db: AsyncSession,
#     search: str | None = None,
#     category_identifier: str | int | None = None,
#     status: CourseStatus | None = None,
#     page: int = 1,
#     size: int = 100,
# ) -> tuple[list[CourseSummaryResponse], int]:
#     stmt = select(Course)

#     if category_identifier is not None:
#         target_category_id = await resolve_category_id(db, category_identifier)
#         if target_category_id:
#             cat_ids = await get_parent_category_ids_with_subcategories(
#                 db, target_category_id
#             )
#             stmt = stmt.join(Course.categories).where(Category.id.in_(cat_ids))
#         else:
#             return [], 0

#     if search:
#         pattern = f"%{search.lower()}%"
#         stmt = stmt.where(
#             func.lower(Course.title).like(pattern)
#             | func.lower(Course.subtitle).like(pattern)
#             | func.lower(Course.description).like(pattern)
#         )

#     if status:
#         stmt = stmt.where(Course.status == status)

#     count_stmt = select(func.count()).select_from(stmt.subquery())
#     total = (await db.execute(count_stmt)).scalar() or 0

#     stmt = stmt.order_by(Course.id.desc()).offset((page - 1) * size).limit(size)
#     res = await db.execute(stmt)
#     courses = res.scalars().unique().all()

#     return [
#         CourseSummaryResponse.model_validate(c, from_attributes=True) for c in courses
#     ], total


# async def get_popular_courses(db: AsyncSession) -> list[CourseSummaryResponse]:
#     stmt = (
#         select(Course)
#         .where(Course.status == CourseStatus.LIVE)
#         .order_by(
#             desc(Course.total_enrollments),
#             desc(Course.total_reviews),
#             desc(Course.average_rating),
#         )
#         .limit(10)
#     )

#     res = await db.execute(stmt)
#     courses = res.scalars().all()

#     return [
#         CourseSummaryResponse.model_validate(c, from_attributes=True) for c in courses
#     ]


# async def get_instructor_courses(
#     db: AsyncSession,
#     instructor: User,
#     search: str | None = None,
#     page: int = 1,
#     size: int = 100,
# ) -> tuple[list[CourseSummaryResponse], int]:
#     stmt = select(Course).where(Course.instructor_id == instructor.id)

#     if search:
#         pattern = f"%{search.lower()}%"
#         stmt = stmt.where(
#             func.lower(Course.title).like(pattern)
#             | func.lower(Course.subtitle).like(pattern)
#             | func.lower(Course.description).like(pattern)
#         )

#     count_stmt = select(func.count()).select_from(stmt.subquery())
#     total = (await db.execute(count_stmt)).scalar() or 0

#     stmt = stmt.order_by(Course.id.desc()).offset((page - 1) * size).limit(size)
#     res = await db.execute(stmt)
#     courses = res.scalars().unique().all()

#     return [
#         CourseSummaryResponse.model_validate(c, from_attributes=True) for c in courses
#     ], total


# async def delete_course(db: AsyncSession, course_id: int, current_user: User) -> None:
#     # 1. Fetch course with sections and lectures loaded so we can clean up R2 folders
#     result = await db.execute(
#         select(Course)
#         .options(selectinload(Course.sections).selectinload(Section.lectures))
#         .where(Course.id == course_id)
#     )
#     course = result.scalar_one_or_none()
#     if not course:
#         raise NotFoundException("Course not found.")

#     is_admin = current_user.has_role(UserRole.ADMIN)
#     if not is_admin and course.instructor_id != current_user.id:
#         raise UnauthorizedException("You are not authorized to delete this course.")

#     # 2. Check if any students are enrolled in this course
#     enrollment_count = await db.scalar(
#         select(func.count(Enrollment.id)).where(Enrollment.course_id == course_id)
#     )
#     if enrollment_count and enrollment_count > 0:
#         raise BadRequestException(
#             "Cannot delete course because it has active student enrollments."
#         )

#     # 3. Clean up cover image if it exists
#     if course.cover_image_url:
#         await delete_file_from_r2_by_url(course.cover_image_url)

#     # 4. Clean up promotional video folder on R2 (using your recursive folder deletion helper)
#     if course.promotional_video_url:
#         await delete_promotional_video_r2_folder(course.id)

#     # 5. Clean up all lecture HLS folders for this course on R2
#     if course.sections:
#         for section in course.sections:
#             if section.lectures:
#                 for lecture in section.lectures:
#                     # Assuming you use delete_lecture_r2_folder for each lecture ID
#                     await delete_lecture_r2_folder(lecture.id)

#     # 6. Delete the course from the database (cascade will handle sections/lectures DB records)
#     await db.delete(course)
#     await db.commit()


# async def upload_course_cover(
#     db: AsyncSession, course_id: int, file: UploadFile, current_user: User
# ) -> str:
#     course = await db.get(Course, course_id)
#     if not course:
#         raise NotFoundException("Course not found.")

#     if course.instructor_id != current_user.id:
#         raise BadRequestException("User is not the owner of the course.")

#     if course.cover_image_url:
#         await delete_file_from_r2_by_url(course.cover_image_url)

#     r2_key = f"courses/{course.id}/cover/{uuid.uuid4().hex[:4]}_{file.filename}"
#     url = await upload_file_to_r2(r2_key, file)

#     course.cover_image_url = url
#     db.add(course)
#     await db.commit()
#     return url


# async def submit_course_for_review(
#     db: AsyncSession,
#     course_id: int,
#     current_user: User,
#     background_tasks: BackgroundTasks,
# ) -> None:
#     course = await db.get(Course, course_id)
#     if not course:
#         raise NotFoundException("Course not found.")

#     if course.instructor_id != current_user.id:
#         raise BadRequestException("You are not authorized to submit this course.")

#     if course.status not in (CourseStatus.DRAFT, CourseStatus.CHANGES_REQUESTED):
#         raise BadRequestException(
#             "Course must be in DRAFT or CHANGES_REQUESTED status."
#         )

#     course.status = CourseStatus.UNDER_REVIEW
#     db.add(course)
#     await db.commit()

#     background_tasks.add_task(
#         send_email,
#         recipient=settings.ADMIN_NOTIFICATION_EMAIL,
#         subject=f"New Course Submitted: {course.title}",
#         template_name="email/admin-notification",
#         template_variables={
#             "courseTitle": course.title,
#             "instructorName": current_user.full_name,
#         },
#     )


# async def approve_course(
#     db: AsyncSession, course_id: int, background_tasks: BackgroundTasks
# ) -> None:
#     stmt = (
#         select(Course)
#         .options(selectinload(Course.instructor))
#         .where(Course.id == course_id)
#     )
#     res = await db.execute(stmt)
#     course = res.scalar_one_or_none()
#     if not course:
#         raise NotFoundException("Course not found.")

#     course.status = CourseStatus.LIVE
#     db.add(course)
#     await db.commit()

#     instructor_name = (
#         course.instructor.full_name if course.instructor else "Valued Member"
#     )

#     background_tasks.add_task(
#         send_email,
#         recipient=course.instructor.email,
#         subject=f"Course Approved: {course.title}",
#         template_name="email/course-approved",
#         template_variables={
#             "courseTitle": course.title,
#             "instructorName": instructor_name,
#         },
#     )


# async def request_changes(
#     db: AsyncSession, course_id: int, feedback: str, background_tasks: BackgroundTasks
# ) -> None:
#     stmt = (
#         select(Course)
#         .options(selectinload(Course.instructor))
#         .where(Course.id == course_id)
#     )
#     res = await db.execute(stmt)
#     course = res.scalar_one_or_none()
#     if not course:
#         raise NotFoundException("Course not found.")

#     course.status = CourseStatus.CHANGES_REQUESTED
#     db.add(course)
#     await db.commit()

#     instructor_name = (
#         course.instructor.full_name if course.instructor else "Valued Member"
#     )

#     background_tasks.add_task(
#         send_email,
#         recipient=course.instructor.email,
#         subject=f"Changes Required: {course.title}",
#         template_name="email/changes-requested",
#         template_variables={
#             "courseTitle": course.title,
#             "instructorName": instructor_name,
#             "feedback": feedback,
#         },
#     )


# def slugify(text: str) -> str:
#     text = text.lower().strip()
#     text = re.sub(r"[^\w\s-]", "", text)
#     return re.sub(r"[-\s]+", "-", text).strip("-")


# async def generate_unique_course_slug(
#     db: AsyncSession, title: str, exclude_course_id: int | None = None
# ) -> str:
#     base_slug = slugify(title)[:90].rstrip("-")

#     query = select(Course).where(Course.slug == base_slug)
#     if exclude_course_id is not None:
#         query = query.where(Course.id != exclude_course_id)

#     existing = await db.execute(query)
#     if not existing.scalar_one_or_none():
#         return base_slug

#     trimmed_base = base_slug[:84].rstrip("-")

#     while True:
#         random_suffix = uuid.uuid4().hex[:5]
#         candidate_slug = f"{trimmed_base}-{random_suffix}"

#         check_query = select(Course).where(Course.slug == candidate_slug)
#         if exclude_course_id is not None:
#             check_query = check_query.where(Course.id != exclude_course_id)

#         exists = await db.execute(check_query)
#         if not exists.scalar_one_or_none():
#             return candidate_slug


# async def resolve_category_id(db: AsyncSession, identifier: str | int) -> int | None:
#     val_str = str(identifier).strip()
#     if not val_str:
#         return None

#     if val_str.isdigit():
#         cat_id = int(val_str)
#         res = await db.execute(select(Category.id).where(Category.id == cat_id))
#         found_id = res.scalar_one_or_none()
#         if found_id is not None:
#             return found_id

#     res = await db.execute(select(Category.id).where(Category.slug == val_str))
#     return res.scalar_one_or_none()


# async def queue_promotional_video_upload(
#     db: AsyncSession,
#     current_user: User,
#     course_id: int,
#     file: UploadFile,
#     background_tasks: BackgroundTasks,
# ):
#     """Validates course ownership, buffers the promotional video locally, and fires a background transcoding task."""
#     course = await db.get(Course, course_id)
#     if not course:
#         raise ValueError("Course not found")

#     if course.instructor_id != current_user.id:
#         raise PermissionError("Unauthorized")

#     upload_key = f"promo-{course_id}"

#     # Save uploaded file chunks to a temporary file immediately (1MB chunks)
#     suffix = os.path.splitext(file.filename)[1] if file.filename else ".mp4"
#     temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
#     temp_file_path = temp_file.name
#     temp_file.close()

#     await progress_store.update(
#         upload_key, 5, "uploading", "Receiving promotional video..."
#     )

#     with open(temp_file_path, "wb") as buffer:
#         while chunk := await file.read(2 * 1024 * 1024):  # 2MB chunks
#             buffer.write(chunk)

#     await progress_store.update(
#         upload_key, 20, "processing", "Promo file saved, queueing background job..."
#     )

#     # Hand off heavy lifting to FastAPI BackgroundTasks
#     background_tasks.add_task(
#         _process_background_promotional_transcode_worker,
#         course_id=course_id,
#         temp_file_path=temp_file_path,
#     )


# async def _process_background_promotional_transcode_worker(
#     course_id: int,
#     temp_file_path: str,
# ):
#     """Runs asynchronously in the background for course promotional HLS transcoding and R2 upload."""
#     async with AsyncSessionLocal() as db:
#         upload_key = f"promo-{course_id}"
#         try:
#             course = await db.get(Course, course_id)
#             if not course:
#                 return

#             # Clean up existing promotional video from R2 if replacing
#             if course.promotional_video_url:
#                 await delete_promotional_video_r2_folder(course.id)

#             await progress_store.update(
#                 upload_key,
#                 30,
#                 "processing",
#                 "Extracting promotional video duration metadata...",
#             )

#             # Extract duration using ffprobe via background thread
#             duration_seconds = (
#                 await asyncio.to_thread(get_video_duration_seconds, temp_file_path)
#                 or 0.0
#             )

#             last_sent_pct = -1

#             async def throttled_promo_progress_callback(pct: int, msg: str):
#                 nonlocal last_sent_pct
#                 if pct > last_sent_pct:
#                     last_sent_pct = pct
#                     await progress_store.update(upload_key, pct, "transcoding", msg)

#             await progress_store.update(
#                 upload_key,
#                 40,
#                 "transcoding",
#                 "Starting promotional video HLS adaptive transcoding...",
#             )

#             master_url, _ = await transcode_and_upload_hls(
#                 input_video_path=temp_file_path,
#                 custom_prefix=f"courses/{course.id}/promotional/hls/",
#                 total_duration_seconds=duration_seconds,
#                 progress_callback=throttled_promo_progress_callback,
#             )

#             await progress_store.update(
#                 upload_key, 90, "saving", "Updating database records..."
#             )

#             course.promotional_video_url = master_url
#             db.add(course)
#             await db.commit()
#             await db.refresh(course)

#             await progress_store.update(
#                 upload_key,
#                 100,
#                 "completed",
#                 "Promotional video successfully processed and uploaded!",
#             )

#         except Exception as e:
#             logger.error(
#                 f"Background promotional upload failed for course {course_id}: {e}"
#             )
#             await progress_store.update(upload_key, 0, "error", str(e))
#         finally:
#             if os.path.exists(temp_file_path):
#                 os.remove(temp_file_path)


# app/services/course_service.py
import uuid
import re
import os
import tempfile
import asyncio
from decimal import Decimal
from fastapi import BackgroundTasks, UploadFile
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.logging import my_logger
from app.db.database import AsyncSessionLocal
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
from app.schemas.course import (
    CourseCloneDto,
    CourseCreate,
    CourseSummaryResponse,
    CourseDetailResponse,
    CourseUpdate,
)
from app.services.category_service import get_parent_category_ids_with_subcategories
from app.services.email_service import send_email
from app.services.promo_service import calculate_effective_price, is_global_promo_active
from app.services.storage_service import (
    delete_file_from_r2_by_url,
    delete_lecture_r2_folder,
    delete_promotional_video_r2_folder,
    upload_file_to_r2,
)
from app.services.upload_progress_store import progress_store
from app.services.video_transcode_service import transcode_and_upload_hls
from app.utils.video import (
    format_duration,
    get_video_duration_seconds,
    update_course_section_and_lecture_count,
)

# Get a logger for this file
logger = my_logger(__name__)


async def _enrich_summary_response(
    db: AsyncSession, course: Course, promo_active: bool | None = None
) -> CourseSummaryResponse:
    """Helper to inject computed promo pricing into CourseSummaryResponse."""
    if promo_active is None:
        promo_active = await is_global_promo_active(db)

    summary = CourseSummaryResponse.model_validate(course, from_attributes=True)
    base_price = course.price or Decimal("0.00")
    summary.promo_price = calculate_effective_price(base_price, promo_active)
    summary.is_promo_active = promo_active
    return summary


async def _enrich_detail_response(
    db: AsyncSession, course: Course, promo_active: bool | None = None
) -> CourseDetailResponse:
    """Helper to inject computed promo pricing into CourseDetailResponse."""
    if promo_active is None:
        promo_active = await is_global_promo_active(db)

    detail = CourseDetailResponse.model_validate(course, from_attributes=True)
    base_price = course.price or Decimal("0.00")
    detail.promo_price = calculate_effective_price(base_price, promo_active)
    detail.is_promo_active = promo_active
    return detail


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
    )
    db.add(course)
    await db.commit()

    # Refresh scalar defaults (id, created_at, updated_at, average_rating, etc.)
    await db.refresh(course)

    return await _enrich_summary_response(db, course)


async def clone_course(
    db: AsyncSession, source_course_id: int, instructor: User, dto: CourseCloneDto
) -> Course:
    # 1. Fetch source course with sections and lectures eagerly loaded
    result = await db.execute(
        select(Course)
        .options(
            selectinload(Course.sections).selectinload(Section.lectures),
            selectinload(Course.categories),
        )
        .where(Course.id == source_course_id)
    )
    source_course = result.scalar_one_or_none()

    if not source_course:
        raise NotFoundException(f"Source course not found with ID: {source_course_id}")

    if source_course.instructor_id != instructor.id:
        raise UnauthorizedException("You are not authorized to clone this course.")

    # 2. Generate slug automatically
    final_slug = await generate_unique_course_slug(db, title=dto.new_title)

    # 3. Create the new cloned course header
    cloned_course = Course(
        title=dto.new_title,
        slug=final_slug,
        subtitle=source_course.subtitle,
        description=source_course.description,
        price=source_course.price,
        is_free=source_course.is_free,
        is_cloned=True,
        instructor_id=instructor.id,
        categories=list(source_course.categories),
        status=CourseStatus.DRAFT,
        cover_image_url=None,
        promotional_video_url=None,
        duration_seconds=0,  # Will be calculated based on cloned lectures
        total_sections=0,
        total_lectures=0,
    )
    db.add(cloned_course)
    await db.flush()  # Generate cloned_course.id

    # 4. Build a lookup map if selective cloning was requested
    selected_sections_map = {}
    if dto.sections:
        for s in dto.sections:
            # Store lecture IDs in a set for O(1) lookups, or None if whole section is wanted
            selected_sections_map[s.section_id] = (
                set(s.lecture_ids) if s.lecture_ids else None
            )

    # 5. Iterate through source sections and apply selection rules
    for src_section in source_course.sections:
        # If filtering is active, skip sections not requested by the user
        if dto.sections is not None:
            if src_section.id not in selected_sections_map:
                continue
            allowed_lecture_ids = selected_sections_map[src_section.id]
        else:
            allowed_lecture_ids = None  # Clone all lectures in this section

        # Filter lectures based on selection rules
        lectures_to_clone = []
        for src_lecture in src_section.lectures:
            if allowed_lecture_ids is None or src_lecture.id in allowed_lecture_ids:
                lectures_to_clone.append(src_lecture)

        # Clone the section
        cloned_section = Section(
            course_id=cloned_course.id,
            title=src_section.title,
            position=src_section.position,
        )
        db.add(cloned_section)
        await db.flush()  # Generate cloned_section.id

        # Clone the selected lectures (sharing R2 content_url strings)
        for src_lecture in lectures_to_clone:
            cloned_lecture = Lecture(
                section_id=cloned_section.id,
                title=src_lecture.title,
                content_type=src_lecture.content_type,
                content_url=src_lecture.content_url,  # <-- Shares parent R2 asset safely!
                is_preview=src_lecture.is_preview,
                duration_seconds=src_lecture.duration_seconds,
                duration_string=src_lecture.duration_string,
                position=src_lecture.position,
            )
            db.add(cloned_lecture)

    # 6. Automatically recalculate sections count, lecture count, and total duration
    await update_course_section_and_lecture_count(db, cloned_course.id)

    # Optional: Recalculate duration for the new subset of lectures
    total_duration = (
        await db.scalar(
            select(func.coalesce(func.sum(Lecture.duration_seconds), 0))
            .join(Section, Lecture.section_id == Section.id)
            .where(Section.course_id == cloned_course.id)
        )
        or 0
    )
    cloned_course.duration_seconds = total_duration
    cloned_course.duration_string = format_duration(float(total_duration))

    await db.commit()
    await db.refresh(cloned_course)
    return cloned_course


# async def update_course(
#     db: AsyncSession, course_id: int, dto: CourseUpdate, instructor: User
# ) -> CourseSummaryResponse:
#     update_data = dto.model_dump(exclude_unset=True)
#     has_category_update = "category_ids" in update_data

#     stmt = select(Course).where(Course.id == course_id)
#     if has_category_update:
#         stmt = stmt.options(selectinload(Course.categories))

#     res = await db.execute(stmt)
#     course = res.scalar_one_or_none()

#     if not course:
#         raise NotFoundException(f"Course not found with ID: {course_id}")

#     if course.instructor_id != instructor.id:
#         raise UnauthorizedException("You are not authorized to modify this course.")

#     if has_category_update:
#         category_ids = update_data.pop("category_ids")
#         if category_ids is not None:
#             unique_ids = set(category_ids)
#             cat_stmt = select(Category).where(Category.id.in_(unique_ids))
#             cat_res = await db.execute(cat_stmt)
#             new_categories = list(cat_res.scalars().all())

#             if len(new_categories) != len(unique_ids):
#                 raise NotFoundException("One or more categories were not found.")

#             course.categories = new_categories

#     # Determine the target price (either from update payload or existing course)
#     target_price = update_data.get("price", course.price)
#     if target_price is not None:
#         # Quantize / round to 2 decimal places to match database Decimal scale
#         rounded_price = Decimal(str(target_price)).quantize(Decimal("0.01"))

#         if rounded_price > Decimal("0.00"):
#             course.price = rounded_price
#             course.is_free = False  # Automatically force to paid if > 0
#         else:
#             course.price = Decimal("0.00")
#             course.is_free = True  # Automatically force to free if 0 or 0.00

#         # Pop them from update_data so they don't get overwritten blindly by the loop below
#         update_data.pop("price", None)
#         update_data.pop("is_free", None)

#     for field, value in update_data.items():
#         setattr(course, field, value)

#     await db.commit()
#     await db.refresh(course)

#     return await _enrich_summary_response(db, course)


async def update_course(
    db: AsyncSession, course_id: int, dto: CourseUpdate, instructor: User
) -> CourseSummaryResponse:
    update_data = dto.model_dump(exclude_unset=True)
    logger.info("inside update_course")

    stmt = select(Course).where(Course.id == course_id)
    # Always load categories relationship so we can modify or return them accurately
    stmt = stmt.options(selectinload(Course.categories))

    res = await db.execute(stmt)
    course = res.scalar_one_or_none()

    if not course:
        raise NotFoundException(f"Course not found with ID: {course_id}")

    if course.instructor_id != instructor.id:
        raise UnauthorizedException("You are not authorized to modify this course.")

    # Handle Category Additions / Removals using dto.category_ids directly
    # Check if category_ids was explicitly provided in the request body (can be a list or [] or None)
    if dto.category_ids is not None:
        category_ids = dto.category_ids
        if category_ids:
            try:
                unique_ids = {int(cid) for cid in category_ids if cid is not None}
            except ValueError, TypeError:
                raise BadRequestException("Invalid category IDs format.")

            if unique_ids:
                cat_stmt = select(Category).where(Category.id.in_(unique_ids))
                cat_res = await db.execute(cat_stmt)
                new_categories = list(cat_res.scalars().all())

                if len(new_categories) != len(unique_ids):
                    raise NotFoundException("One or more categories were not found.")

                course.categories = new_categories
            else:
                course.categories = []
        else:
            # Empty list [] passed -> clear all category associations
            course.categories = []

        # Pop it from update_data if it happened to be captured there
        update_data.pop("category_ids", None)

    # Determine the target price and handle smart free/paid interlock
    target_price = update_data.get("price", course.price)
    if target_price is not None:
        rounded_price = Decimal(str(target_price)).quantize(Decimal("0.01"))

        if rounded_price > Decimal("0.00"):
            course.price = rounded_price
            course.is_free = False
        else:
            course.price = Decimal("0.00")
            course.is_free = True

        update_data.pop("price", None)
        update_data.pop("is_free", None)

    for field, value in update_data.items():
        setattr(course, field, value)

    await db.commit()
    await db.refresh(course)

    return await _enrich_summary_response(db, course)


async def get_course_by_id_or_slug(
    db: AsyncSession, identifier: str
) -> CourseDetailResponse:
    lecture_loader = selectinload(Course.sections).selectinload(Section.lectures)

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

    return await _enrich_detail_response(db, course)


async def get_course_learning_by_id_or_slug_for_enrolled_users(
    db: AsyncSession, identifier: str, user_id: int
) -> CourseDetailResponse:
    lecture_loader = selectinload(Course.sections).selectinload(Section.lectures)

    filter_condition = (
        Course.id == int(identifier)
        if identifier.isdigit()
        else Course.slug == identifier
    )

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

    enrollment_stmt = select(Enrollment).where(
        Enrollment.student_id == user_id,
        Enrollment.course_id == course.id,
        Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
    )
    enrollment = await db.scalar(enrollment_stmt)

    if not enrollment:
        raise ForbiddenException("You are not enrolled in this course.")

    return await _enrich_detail_response(db, course)


async def search_and_get_all_courses(
    db: AsyncSession,
    search: str | None = None,
    category_identifier: str | int | None = None,
    status: CourseStatus | None = None,
    page: int = 1,
    size: int = 100,
) -> tuple[list[CourseSummaryResponse], int]:
    stmt = select(Course)

    if category_identifier is not None:
        target_category_id = await resolve_category_id(db, category_identifier)
        if target_category_id:
            cat_ids = await get_parent_category_ids_with_subcategories(
                db, target_category_id
            )
            stmt = stmt.join(Course.categories).where(Category.id.in_(cat_ids))
        else:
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

    count_stmt = select(func.count()).select_from(stmt.subquery())
    total = (await db.execute(count_stmt)).scalar() or 0

    stmt = stmt.order_by(Course.id.desc()).offset((page - 1) * size).limit(size)
    res = await db.execute(stmt)
    courses = res.scalars().unique().all()

    promo_active = await is_global_promo_active(db)
    enriched_courses = [
        await _enrich_summary_response(db, c, promo_active) for c in courses
    ]

    return enriched_courses, total


async def get_popular_courses(db: AsyncSession) -> list[CourseSummaryResponse]:
    stmt = (
        select(Course)
        .where(Course.status == CourseStatus.LIVE)
        .order_by(
            desc(Course.total_enrollments),
            desc(Course.total_reviews),
            desc(Course.average_rating),
        )
        .limit(10)
    )

    res = await db.execute(stmt)
    courses = res.scalars().all()

    promo_active = await is_global_promo_active(db)

    return [await _enrich_summary_response(db, c, promo_active) for c in courses]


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

    promo_active = await is_global_promo_active(db)
    enriched_courses = [
        await _enrich_summary_response(db, c, promo_active) for c in courses
    ]
    return enriched_courses, total


async def delete_course(db: AsyncSession, course_id: int, current_user: User) -> None:
    # 1. Fetch course with sections and lectures loaded so we can clean up R2 folders
    result = await db.execute(
        select(Course)
        .options(selectinload(Course.sections).selectinload(Section.lectures))
        .where(Course.id == course_id)
    )
    course = result.scalar_one_or_none()
    if not course:
        raise NotFoundException("Course not found.")

    is_admin = current_user.has_role(UserRole.ADMIN)
    if not is_admin and course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to delete this course.")

    # 2. Check if any students are enrolled in this course
    enrollment_count = await db.scalar(
        select(func.count(Enrollment.id)).where(Enrollment.course_id == course_id)
    )
    if enrollment_count and enrollment_count > 0:
        raise BadRequestException(
            "Cannot delete course because it has active student enrollments."
        )

    # 3. Clean up cover image if it exists
    if course.cover_image_url:
        await delete_file_from_r2_by_url(course.cover_image_url)

    # 4. Clean up promotional video folder on R2 (using your recursive folder deletion helper)
    if course.promotional_video_url:
        await delete_promotional_video_r2_folder(course.id)

    # 5. Clean up all lecture HLS folders for this course on R2
    if course.sections:
        for section in course.sections:
            if section.lectures:
                for lecture in section.lectures:
                    # Assuming you use delete_lecture_r2_folder for each lecture ID
                    await delete_lecture_r2_folder(lecture.id)

    # 6. Delete the course from the database (cascade will handle sections/lectures DB records)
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

    r2_key = f"courses/{course.id}/cover/{uuid.uuid4().hex[:4]}_{file.filename}"
    url = await upload_file_to_r2(r2_key, file)

    course.cover_image_url = url
    db.add(course)
    await db.commit()
    return url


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

    instructor_name = (
        course.instructor.full_name if course.instructor else "Valued Member"
    )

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


def slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"[-\s]+", "-", text).strip("-")


async def generate_unique_course_slug(
    db: AsyncSession, title: str, exclude_course_id: int | None = None
) -> str:
    base_slug = slugify(title)[:90].rstrip("-")

    query = select(Course).where(Course.slug == base_slug)
    if exclude_course_id is not None:
        query = query.where(Course.id != exclude_course_id)

    existing = await db.execute(query)
    if not existing.scalar_one_or_none():
        return base_slug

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
    val_str = str(identifier).strip()
    if not val_str:
        return None

    if val_str.isdigit():
        cat_id = int(val_str)
        res = await db.execute(select(Category.id).where(Category.id == cat_id))
        found_id = res.scalar_one_or_none()
        if found_id is not None:
            return found_id

    res = await db.execute(select(Category.id).where(Category.slug == val_str))
    return res.scalar_one_or_none()


async def queue_promotional_video_upload(
    db: AsyncSession,
    current_user: User,
    course_id: int,
    file: UploadFile,
    background_tasks: BackgroundTasks,
):
    """Validates course ownership, buffers the promotional video locally, and fires a background transcoding task."""
    course = await db.get(Course, course_id)
    if not course:
        raise ValueError("Course not found")

    if course.instructor_id != current_user.id:
        raise PermissionError("Unauthorized")

    upload_key = f"promo-{course_id}"

    # Save uploaded file chunks to a temporary file immediately (1MB chunks)
    suffix = os.path.splitext(file.filename)[1] if file.filename else ".mp4"
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    temp_file_path = temp_file.name
    temp_file.close()

    await progress_store.update(
        upload_key, 5, "uploading", "Receiving promotional video..."
    )

    with open(temp_file_path, "wb") as buffer:
        while chunk := await file.read(2 * 1024 * 1024):  # 2MB chunks
            buffer.write(chunk)

    await progress_store.update(
        upload_key, 20, "processing", "Promo file saved, queueing background job..."
    )

    # Hand off heavy lifting to FastAPI BackgroundTasks
    background_tasks.add_task(
        _process_background_promotional_transcode_worker,
        course_id=course_id,
        temp_file_path=temp_file_path,
    )


async def _process_background_promotional_transcode_worker(
    course_id: int,
    temp_file_path: str,
):
    """Runs asynchronously in the background for course promotional HLS transcoding and R2 upload."""
    async with AsyncSessionLocal() as db:
        upload_key = f"promo-{course_id}"
        try:
            course = await db.get(Course, course_id)
            if not course:
                return

            # Clean up existing promotional video from R2 if replacing
            if course.promotional_video_url:
                await delete_promotional_video_r2_folder(course.id)

            await progress_store.update(
                upload_key,
                30,
                "processing",
                "Extracting promotional video duration metadata...",
            )

            # Extract duration using ffprobe via background thread
            duration_seconds = (
                await asyncio.to_thread(get_video_duration_seconds, temp_file_path)
                or 0.0
            )

            last_sent_pct = -1

            async def throttled_promo_progress_callback(pct: int, msg: str):
                nonlocal last_sent_pct
                if pct > last_sent_pct:
                    last_sent_pct = pct
                    await progress_store.update(upload_key, pct, "transcoding", msg)

            await progress_store.update(
                upload_key,
                40,
                "transcoding",
                "Starting promotional video HLS adaptive transcoding...",
            )

            master_url, _ = await transcode_and_upload_hls(
                input_video_path=temp_file_path,
                custom_prefix=f"courses/{course.id}/promotional/hls/",
                total_duration_seconds=duration_seconds,
                progress_callback=throttled_promo_progress_callback,
            )

            await progress_store.update(
                upload_key, 90, "saving", "Updating database records..."
            )

            course.promotional_video_url = master_url
            db.add(course)
            await db.commit()
            await db.refresh(course)

            await progress_store.update(
                upload_key,
                100,
                "completed",
                "Promotional video successfully processed and uploaded!",
            )

        except Exception as e:
            logger.error(
                f"Background promotional upload failed for course {course_id}: {e}"
            )
            await progress_store.update(upload_key, 0, "error", str(e))
        finally:
            if os.path.exists(temp_file_path):
                os.remove(temp_file_path)
