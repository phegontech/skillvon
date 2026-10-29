# app/services/storage_service.py
import re
from urllib.parse import quote, unquote

import aioboto3
from fastapi import UploadFile

from app.core.config import settings
from app.core.logging import my_logger
from app.exceptions.base import BadRequestException

# Get a logger for this file
logger = my_logger(__name__)

# Single shared aioboto3 session
_r2_session = aioboto3.Session()


# --- 1. CLOUDFLARE R2 FILE FUNCTIONS ---


async def upload_file_to_r2(key_name: str, file: UploadFile) -> str:
    """Uploads a file to Cloudflare R2 asynchronously and returns its public URL."""
    if not file:
        raise BadRequestException("File is empty or missing")

    contents = await file.read()
    await file.seek(0)  # Reset stream pointer

    # Sanitize key path
    cleaned_key = re.sub(r"\s+", "_", key_name)
    cleaned_key = re.sub(r"[^a-zA-Z0-9._/-]", "_", cleaned_key)
    encoded_key = quote(cleaned_key)
    public_domain = settings.R2_PUBLIC_URL.rstrip("/")

    async with _r2_session.client(
        "s3",
        endpoint_url=settings.R2_ENDPOINT,
        aws_access_key_id=settings.R2_ACCESS_KEY,
        aws_secret_access_key=settings.R2_SECRET_KEY,
    ) as s3_client:
        await s3_client.put_object(
            Bucket=settings.R2_BUCKET_NAME,
            Key=cleaned_key,
            Body=contents,
            ContentType=file.content_type or "application/octet-stream",
        )

    return f"{public_domain}/{encoded_key}"


async def delete_file_from_r2_by_url(file_url_or_path: str | None) -> None:
    """Deletes an object from R2 by its public URL or key path asynchronously."""
    if not file_url_or_path:
        return

    public_domain = settings.R2_PUBLIC_URL.rstrip("/")

    try:
        if file_url_or_path.startswith("http"):
            prefix = f"{public_domain}/"
            if not file_url_or_path.startswith(prefix):
                logger.warning(
                    f"URL domain mismatch. Skipping delete: {file_url_or_path}"
                )
                return
            key = unquote(file_url_or_path[len(prefix) :])
        else:
            key = unquote(file_url_or_path)

        async with _r2_session.client(
            "s3",
            endpoint_url=settings.R2_ENDPOINT,
            aws_access_key_id=settings.R2_ACCESS_KEY,
            aws_secret_access_key=settings.R2_SECRET_KEY,
        ) as s3_client:
            await s3_client.delete_object(Bucket=settings.R2_BUCKET_NAME, Key=key)
    except Exception as e:
        logger.error(f"Failed to delete R2 object {file_url_or_path}: {e}")




async def delete_lecture_r2_folder(course_id: int, lecture_id: int) -> None:
    """Deletes all R2 objects strictly within the given course and lecture folder prefix."""
    prefix = f"courses/{course_id}/lectures/hls/{lecture_id}/"

    try:
        async with _r2_session.client(
            "s3",
            endpoint_url=settings.R2_ENDPOINT,
            aws_access_key_id=settings.R2_ACCESS_KEY,
            aws_secret_access_key=settings.R2_SECRET_KEY,
        ) as s3_client:
            paginator = s3_client.get_paginator("list_objects_v2")
            async for page in paginator.paginate(
                Bucket=settings.R2_BUCKET_NAME, Prefix=prefix
            ):
                objects = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
                if objects:
                    await s3_client.delete_objects(
                        Bucket=settings.R2_BUCKET_NAME, Delete={"Objects": objects}
                    )
    except Exception as e:
        logger.error(
            f"Failed to delete R2 files for course {course_id}, lecture {lecture_id}: {e}"
        )


async def delete_promotional_video_r2_folder(course_id: int) -> None:
    """Deletes all R2 objects strictly within the promotional folder prefix."""
    prefix = f"courses/{course_id}/promotional/hls/"

    try:
        async with _r2_session.client(
            "s3",
            endpoint_url=settings.R2_ENDPOINT,
            aws_access_key_id=settings.R2_ACCESS_KEY,
            aws_secret_access_key=settings.R2_SECRET_KEY,
        ) as s3_client:
            paginator = s3_client.get_paginator("list_objects_v2")
            async for page in paginator.paginate(
                Bucket=settings.R2_BUCKET_NAME, Prefix=prefix
            ):
                objects = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
                if objects:
                    await s3_client.delete_objects(
                        Bucket=settings.R2_BUCKET_NAME, Delete={"Objects": objects}
                    )
    except Exception as e:
        logger.error(
            f"Failed to delete promotional video files for course {course_id}: {e}"
        )




async def delete_folder_prefix(prefix: str) -> None:
    """Deletes all R2 objects strictly within the given prefix path."""
    try:
        async with _r2_session.client(
            "s3",
            endpoint_url=settings.R2_ENDPOINT,
            aws_access_key_id=settings.R2_ACCESS_KEY,
            aws_secret_access_key=settings.R2_SECRET_KEY,
        ) as s3_client:
            paginator = s3_client.get_paginator("list_objects_v2")
            async for page in paginator.paginate(
                Bucket=settings.R2_BUCKET_NAME, Prefix=prefix
            ):
                objects = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
                if objects:
                    await s3_client.delete_objects(
                        Bucket=settings.R2_BUCKET_NAME, Delete={"Objects": objects}
                    )
    except Exception as e:
        logger.error(f"Failed to delete R2 objects under prefix {prefix}: {e}")