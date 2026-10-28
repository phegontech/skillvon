# app/services/content_service.py
import asyncio
import os
import tempfile
import aiofiles
from fastapi import BackgroundTasks, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.logging import my_logger
from app.exceptions.base import NotFoundException, UnauthorizedException
from app.models.user import User
from app.enums.enum import ContentType
from app.models.course import Lecture, Section
from app.db.database import AsyncSessionLocal
from app.services.course_duration_service import update_section_and_course_duration
from app.services.storage_service import delete_lecture_r2_folder
from app.services.video_transcode_service import (
    transcode_and_upload_hls,
    generate_english_subtitles,
)
from app.services.upload_progress_store import progress_store
from app.utils.video import get_video_duration_seconds, format_duration

logger = my_logger(__name__)

# --- Concurrency Limiter for 8GB Server ---
# Limits heavy FFmpeg / Whisper jobs to 2 at a time.
transcode_semaphore = asyncio.Semaphore(2)


# async def queue_lecture_video_upload(
#     db: AsyncSession,
#     current_user: User,
#     lecture_id: int,
#     file: UploadFile,
#     background_tasks: BackgroundTasks,
#     content_type: ContentType,
# ):
#     """Validates authorization, buffers the file locally, and fires a background transcoding task."""
#     result = await db.execute(
#         select(Lecture)
#         .options(selectinload(Lecture.section).selectinload(Section.course))
#         .where(Lecture.id == lecture_id)
#     )
#     lecture = result.scalar_one_or_none()

#     if not lecture or not lecture.section or not lecture.section.course:
#         raise NotFoundException("Lecture not found")

#     if lecture.section.course.instructor_id != current_user.id:
#         raise UnauthorizedException("Unauthorized")

#     # Save uploaded file chunks (4MB buffer) to temporary file
#     suffix = os.path.splitext(file.filename)[1] if file.filename else ".mp4"
#     temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
#     temp_file_path = temp_file.name
#     temp_file.close()

#     await progress_store.update(lecture_id, 5, "uploading", "Receiving file...")

#     with open(temp_file_path, "wb") as buffer:
#         while chunk := await file.read(4 * 1024 * 1024):
#             buffer.write(chunk)

#     await progress_store.update(
#         lecture_id, 20, "processing", "File saved, queueing background job..."
#     )

#     background_tasks.add_task(
#         _process_background_transcode_worker,
#         lecture_id=lecture_id,
#         temp_file_path=temp_file_path,
#         content_type=content_type,
#     )


async def queue_lecture_video_upload(
    db: AsyncSession,
    current_user: User,
    lecture_id: int,
    file: UploadFile,
    background_tasks: BackgroundTasks,
    content_type: ContentType,
):
    """Validates authorization, buffers the file locally, and fires a background transcoding task."""
    result = await db.execute(
        select(Lecture)
        .options(selectinload(Lecture.section).selectinload(Section.course))
        .where(Lecture.id == lecture_id)
    )
    lecture = result.scalar_one_or_none()

    if not lecture or not lecture.section or not lecture.section.course:
        raise NotFoundException("Lecture not found")

    if lecture.section.course.instructor_id != current_user.id:
        raise UnauthorizedException("Unauthorized")

    # Save uploaded file chunks (4MB buffer) to temporary file
    suffix = os.path.splitext(file.filename)[1] if file.filename else ".mp4"
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    temp_file_path = temp_file.name
    temp_file.close()

    await progress_store.update(lecture_id, 5, "uploading", "Receiving file...")

    # FIX: Use async with aiofiles.open to stream chunks without blocking the event loop
    async with aiofiles.open(temp_file_path, "wb") as buffer:
        while chunk := await file.read(4 * 1024 * 1024):
            await buffer.write(chunk)

    await progress_store.update(
        lecture_id, 20, "processing", "File saved, queueing background job..."
    )

    background_tasks.add_task(
        _process_background_transcode_worker,
        lecture_id=lecture_id,
        temp_file_path=temp_file_path,
        content_type=content_type,
    )


async def _process_background_transcode_worker(
    lecture_id: int,
    temp_file_path: str,
    content_type: ContentType,
):
    """Runs asynchronously in the background, controlled by the concurrency semaphore."""
    async with transcode_semaphore:
        async with AsyncSessionLocal() as db:
            try:
                # Fix: Use select with selectinload to eagerly load section and course relations
                result = await db.execute(
                    select(Lecture)
                    .options(selectinload(Lecture.section).selectinload(Section.course))
                    .where(Lecture.id == lecture_id)
                )
                lecture = result.scalar_one_or_none()
                if not lecture or not lecture.section or not lecture.section.course:
                    return

                course_id = lecture.section.course.id
                content_url: str = ""
                duration_seconds: float = 0.0
                resolutions: list[str] = []
                subtitles_dict: dict[str, str] = {}

                if lecture.content_url:
                    await delete_lecture_r2_folder(course_id, lecture.id)

                if content_type == ContentType.VIDEO:
                    await progress_store.update(
                        lecture_id,
                        30,
                        "processing",
                        "Extracting video duration metadata...",
                    )
                    duration_seconds = (
                        await asyncio.to_thread(
                            get_video_duration_seconds, temp_file_path
                        )
                        or 0.0
                    )

                    last_sent_pct = -1

                    async def throttled_progress_callback(pct: int, msg: str):
                        nonlocal last_sent_pct
                        if pct > last_sent_pct:
                            last_sent_pct = pct
                            await progress_store.update(
                                lecture_id, pct, "transcoding", msg
                            )

                    await progress_store.update(
                        lecture_id,
                        40,
                        "transcoding",
                        "Starting adaptive transcoding...",
                    )

                    # 1. Transcode and upload HLS streams
                    master_url, available_resolutions = await transcode_and_upload_hls(
                        input_video_path=temp_file_path,
                        custom_prefix=f"courses/{course_id}/lectures/hls/{lecture.id}",
                        total_duration_seconds=duration_seconds,
                        progress_callback=throttled_progress_callback,
                    )

                    content_url = master_url
                    resolutions = available_resolutions

                    # ENABLE TO GENERATE English Subtitle
                    # 2. Generate English-only subtitles
                    # await progress_store.update(
                    #     lecture_id,
                    #     90,
                    #     "subtitles",
                    #     "Generating English subtitles...",
                    # )

                    # subtitles_dict = await generate_english_subtitles(
                    #     input_video_path=temp_file_path,
                    #     base_s3_prefix=f"courses/{course_id}/lectures/hls/{lecture.id}",
                    # )

                else:
                    await progress_store.update(
                        lecture_id, 50, "uploading", "Uploading resource..."
                    )
                    with open(temp_file_path, "rb") as f:
                        pass

                await progress_store.update(
                    lecture_id, 95, "saving", "Updating database records..."
                )

                lecture.content_url = content_url
                lecture.content_type = content_type
                lecture.available_resolutions = resolutions
                lecture.subtitles = subtitles_dict

                if duration_seconds > 0:
                    lecture.duration_seconds = int(duration_seconds)
                    lecture.duration_string = format_duration(duration_seconds)

                await db.commit()
                await db.refresh(lecture)

                if content_type == ContentType.VIDEO and lecture.section_id:
                    await update_section_and_course_duration(db, lecture.section_id)

                await progress_store.update(
                    lecture_id, 100, "completed", "Upload and processing complete!"
                )

            except Exception as e:
                logger.error(f"Background upload failed for lecture {lecture_id}: {e}")
                await progress_store.update(lecture_id, 0, "error", str(e))
            finally:
                if os.path.exists(temp_file_path):
                    os.remove(temp_file_path)
