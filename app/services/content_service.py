# app/services/content_service.py

import asyncio
import json
from typing import AsyncGenerator
from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.logging import my_logger
from app.models.user import User
from app.enums.enum import ContentType
from app.models.course import Lecture, Section
from app.services.course_duration_service import update_section_and_course_duration
from app.services.storage_service import upload_file_to_r2
from app.services.youtube_service import (
    add_video_to_playlist,
    delete_video_from_youtube,
    get_playlist_item_details,
    upload_video_to_youtube,
)
from app.utils.video import format_duration

logger = my_logger(__name__)


async def process_lecture_content_upload_stream(
    db: AsyncSession,
    current_user: User,
    lecture_id: int,
    file: UploadFile,
    content_type: ContentType,
) -> AsyncGenerator[str, None]:
    """Streams upload progress percentages and final response object via SSE format."""

    # 1. Authorize & Fetch Lecture along with parent Section and Course
    result = await db.execute(
        select(Lecture)
        .options(selectinload(Lecture.section).selectinload(Section.course))
        .where(Lecture.id == lecture_id)
    )
    lecture = result.scalar_one_or_none()

    if not lecture or not lecture.section or not lecture.section.course:
        yield json.dumps({"status": "error", "message": "Lecture not found"})
        return

    if lecture.section.course.instructor_id != current_user.id:
        yield json.dumps({"status": "error", "message": "Unauthorized"})
        return

    # Yield initial state
    yield json.dumps(
        {"status": "processing", "progress": 0, "message": "Preparing upload..."}
    )

    content_url: str = ""
    video_id: str | None = None
    duration_seconds: float | None = None
    new_playlist_item_id: str | None = None

    if content_type == ContentType.VIDEO:
        course = lecture.section.course
        existing_position: int | None = None

        # If replacing an existing video, capture its original position in the playlist
        if lecture.video_id and course.youtube_playlist_id:
            item_details = await get_playlist_item_details(
                playlist_id=course.youtube_playlist_id, video_id=lecture.video_id
            )
            if item_details:
                existing_position = item_details.get("position")

            # Delete existing video from YouTube
            await delete_video_from_youtube(lecture.video_id)

        # Async queue to pass progress callbacks into SSE stream generator
        loop = asyncio.get_running_loop()
        progress_queue: asyncio.Queue[int] = asyncio.Queue()

        def sync_progress_callback(pct: int):
            loop.call_soon_threadsafe(progress_queue.put_nowait, pct)

        # Run background upload task
        upload_task = asyncio.create_task(
            upload_video_to_youtube(
                file=file,
                title=lecture.title or file.filename,
                description=f"Lecture for: {lecture.title}",
                privacy_status="unlisted",
                progress_callback=sync_progress_callback,
            )
        )

        # Yield SSE progress updates as ticks arrive from background queue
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

        yt_res = await upload_task
        video_id = yt_res.get("video_id")
        content_url = yt_res.get("short_url")
        duration_seconds = yt_res.get("duration_seconds")

        # Assign newly uploaded video to playlist
        if video_id and course.youtube_playlist_id:
            # If replacing an existing video, pass existing_position to preserve index
            # If fresh upload, position=None naturally appends it to the bottom
            new_playlist_item_id = await add_video_to_playlist(
                playlist_id=course.youtube_playlist_id,
                video_id=video_id,
                position=existing_position,
            )

    else:
        # Non-video resources go to R2 storage
        s3_key = f"lectures/files/{lecture.id}_{file.filename}"
        content_url = await upload_file_to_r2(file=file, key=s3_key)

    # 2. Update Lecture entity
    lecture.content_url = content_url
    lecture.content_type = content_type
    lecture.video_id = video_id
    lecture.youtube_playlist_item_id = new_playlist_item_id

    if duration_seconds is not None:
        lecture.duration_seconds = int(duration_seconds)
        lecture.duration_string = format_duration(duration_seconds)

    await db.commit()
    await db.refresh(lecture)

    # 3. Recalculate Section and Course aggregate durations
    if content_type == ContentType.VIDEO and lecture.section_id:
        await update_section_and_course_duration(db, lecture.section_id)

    # Final completed event
    yield json.dumps(
        {
            "status": "completed",
            "progress": 100,
            "content_url": content_url,
            "duration_seconds": lecture.duration_seconds,
            "duration_string": lecture.duration_string,
            "message": "Content uploaded successfully",
        }
    )
