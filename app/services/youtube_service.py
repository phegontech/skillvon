# app/services/youtube_service.py

import asyncio
import mimetypes
import os
import tempfile
from typing import Any, Callable, Dict, List

import aiofiles
from fastapi import UploadFile
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build
from googleapiclient.http import MediaFileUpload

from app.core.config import settings
from app.core.logging import my_logger
from app.exceptions.base import BadRequestException
from app.utils.video import get_video_duration_seconds

logger = my_logger(__name__)

DEFAULT_YOUTUBE_TAGS: List[str] = [
    "software development",
    "web development",
    "education",
    "it courses",
    "teaching",
    "it tutorials",
]

# Type hint for progress tracking callback
ProgressCallback = Callable[[int], None]


# -----------------------------------------------------------------------------
# PRIVATE SYNCHRONOUS WORKER FUNCTIONS (EXECUTED IN THREAD POOL)
# -----------------------------------------------------------------------------


def _get_youtube_client() -> Resource:
    """Builds and returns an authenticated YouTube API client using OAuth2 refresh tokens."""
    credentials = Credentials(
        token=None,
        refresh_token=settings.YOUTUBE_REFRESH_TOKEN,
        client_id=settings.YOUTUBE_CLIENT_ID,
        client_secret=settings.YOUTUBE_CLIENT_SECRET,
        token_uri="https://oauth2.googleapis.com/token",
    )
    return build("youtube", "v3", credentials=credentials)


def _sync_create_playlist(
    title: str, description: str = "", privacy_status: str = "unlisted"
) -> str:
    """Synchronous worker function to create a YouTube playlist."""
    youtube = _get_youtube_client()
    body = {
        "snippet": {
            "title": title,
            "description": description or f"Playlist for course: {title}",
        },
        "status": {
            "privacyStatus": privacy_status,
        },
    }
    response = youtube.playlists().insert(part="snippet,status", body=body).execute()
    playlist_id = response.get("id")
    logger.info(f"✅ Created YouTube playlist '{title}' (ID: {playlist_id})")
    return playlist_id


# app/services/youtube_service.py


def _sync_get_playlist_item_details(
    playlist_id: str, video_id: str
) -> Dict[str, Any] | None:
    """Finds the playlistItem ID and position of a video with full pagination."""
    youtube = _get_youtube_client()
    next_page_token = None

    while True:
        request = youtube.playlistItems().list(
            part="snippet",
            playlistId=playlist_id,
            maxResults=50,  # <-- Fetches 50 items per page (YouTube's max limit)
            pageToken=next_page_token,
        )
        response = request.execute()

        for item in response.get("items", []):
            if item["snippet"]["resourceId"]["videoId"] == video_id:
                return {
                    "playlist_item_id": item["id"],
                    "position": item["snippet"]["position"],
                }

        # Check if there are more pages (e.g., items 51-100, 101-150, etc.)
        next_page_token = response.get("nextPageToken")
        if not next_page_token:
            break

    return None


def _sync_add_video_to_playlist(
    playlist_id: str, video_id: str, position: int | None = None
) -> str | None:
    """Appends or inserts a video into a YouTube playlist and returns the playlistItem ID."""
    youtube = _get_youtube_client()
    snippet = {
        "playlistId": playlist_id,
        "resourceId": {
            "kind": "youtube#video",
            "videoId": video_id,
        },
    }

    if position is not None:
        snippet["position"] = position

    body = {"snippet": snippet}
    response = youtube.playlistItems().insert(part="snippet", body=body).execute()
    playlist_item_id = response.get("id")
    logger.info(
        f"✅ Added video {video_id} to playlist {playlist_id} at position {position}"
    )
    return playlist_item_id


def _sync_youtube_delete(video_id: str) -> None:
    """Synchronous worker function executing video deletion via YouTube API."""
    youtube = _get_youtube_client()
    youtube.videos().delete(id=video_id).execute()
    logger.info(f"✅ Successfully deleted video ID '{video_id}' from YouTube.")


def _sync_youtube_upload(
    file_path: str,
    title: str,
    description: str,
    category_id: str,
    privacy_status: str,
    tags: List[str],
    self_declared_made_for_kids: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> Dict[str, Any]:
    """Synchronous worker function that executes chunked video upload to YouTube."""
    youtube = _get_youtube_client()

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": category_id,
            "tags": tags,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": self_declared_made_for_kids,
        },
    }

    # Stream upload in 5MB chunks
    mime_type, _ = mimetypes.guess_type(file_path)
    media = MediaFileUpload(
        file_path,
        chunksize=5 * 1024 * 1024,
        resumable=True,
        mimetype=mime_type or "video/mp4",
    )

    request = youtube.videos().insert(
        part="snippet,status", body=body, media_body=media
    )

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            pct = int(status.progress() * 100)
            logger.info(f"🚀 YouTube Upload Progress: {pct}%")
            if progress_callback:
                progress_callback(pct)

    video_id = response.get("id")
    logger.info(f"✅ Upload completed. YouTube Video ID: {video_id}")

    return {
        "video_id": video_id,
        "short_url": f"https://youtu.be/{video_id}",
        "watch_url": f"https://www.youtube.com/watch?v={video_id}",
        "embed_url": f"https://www.youtube.com/embed/{video_id}",
    }


# -----------------------------------------------------------------------------
# PUBLIC ASYNC SERVICE INTERFACES
# -----------------------------------------------------------------------------


async def create_course_playlist(title: str, description: str = "") -> str | None:
    """Creates an unlisted YouTube playlist offloaded to a worker thread."""
    try:
        playlist_id = await asyncio.to_thread(
            _sync_create_playlist, title, description, "unlisted"
        )
        return playlist_id
    except Exception as e:
        logger.error(f"❌ Failed to create YouTube playlist for course '{title}': {e}")
        return None


async def get_playlist_item_details(
    playlist_id: str, video_id: str
) -> Dict[str, Any] | None:
    """Fetches the playlistItem ID and index position of a video in a playlist."""
    if not playlist_id or not video_id:
        return None

    try:
        return await asyncio.to_thread(
            _sync_get_playlist_item_details, playlist_id, video_id
        )
    except Exception as e:
        logger.error(
            f"❌ Failed to fetch playlist item details for video {video_id}: {e}"
        )
        return None


async def add_video_to_playlist(
    playlist_id: str, video_id: str, position: int | None = None
) -> str | None:
    """Adds or inserts a video into a YouTube playlist offloaded to a worker thread."""
    if not playlist_id or not video_id:
        return None

    try:
        return await asyncio.to_thread(
            _sync_add_video_to_playlist, playlist_id, video_id, position
        )
    except Exception as e:
        logger.error(
            f"❌ Failed to add video {video_id} to playlist {playlist_id}: {e}"
        )
        return None


async def delete_video_from_youtube(video_id: str) -> bool:
    """Deletes a video asynchronously from YouTube by offloading API execution to a thread pool."""
    if not video_id:
        return False

    try:
        await asyncio.to_thread(_sync_youtube_delete, video_id)
        return True
    except Exception as e:
        logger.error(f"❌ Failed to delete video ID '{video_id}' from YouTube: {e}")
        return False


async def upload_video_to_youtube(
    file: UploadFile,
    title: str,
    description: str = "",
    category_id: str = "27",
    privacy_status: str = "unlisted",
    tags: List[str] | None = None,
    progress_callback: ProgressCallback | None = None,
) -> Dict[str, Any]:
    """Streams UploadFile chunks asynchronously to local temp storage, extracts video duration

    using hachoir, and uploads the video to YouTube.
    """
    if not file:
        raise BadRequestException("Video file is missing or empty.")

    final_tags = DEFAULT_YOUTUBE_TAGS.copy()
    if tags:
        final_tags.extend(tags)

    suffix = os.path.splitext(file.filename)[1] if file.filename else ".mp4"

    # Create temporary file path
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp_file:
        temp_file_path = tmp_file.name

    try:
        # Stream file in 1MB chunks to disk without loading entire video into RAM
        async with aiofiles.open(temp_file_path, "wb") as out_file:
            while chunk := await file.read(1024 * 1024):  # 1MB chunks
                await out_file.write(chunk)

        # Extract duration from header using hachoir (offloaded to thread)
        duration_seconds = await asyncio.to_thread(
            get_video_duration_seconds, temp_file_path
        )

        # Offload blocking network upload to worker thread
        result = await asyncio.to_thread(
            _sync_youtube_upload,
            temp_file_path,
            title,
            description,
            category_id,
            privacy_status,
            final_tags,
            False,
            progress_callback,
        )

        result["duration_seconds"] = duration_seconds
        return result

    finally:
        # Guarantee local temporary file deletion
        if os.path.exists(temp_file_path):
            os.remove(temp_file_path)
