# app/services/video_transcode_service.py
import asyncio
import os
import tempfile
from typing import Callable, Awaitable
from app.core.config import settings
from app.core.logging import my_logger
import aioboto3

from app.exceptions.base import VideoTranscodingException

logger = my_logger(__name__)
_r2_session = aioboto3.Session()


def parse_time_to_seconds(time_str: str) -> float:
    """Converts FFmpeg 'HH:MM:SS.xx' timestamp to total seconds."""
    try:
        parts = time_str.split(":")
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
    except Exception:
        return 0.0


async def transcode_and_upload_hls(
    input_video_path: str,
    lecture_id: int | None = None,
    custom_prefix: str | None = None,
    total_duration_seconds: float = 0.0,
    progress_callback: Callable[[int, str], Awaitable[None]] | None = None,
) -> tuple[str, list[str]]:
    """
    Transcodes an input video into multi-bitrate HLS adaptive streams (2K, 1080p, 720p)
    using the 'veryfast' speed preset and even-number dimension safeguards.
    Uploads all segments recursively to Cloudflare R2 with live file counters.
    """
    output_dir = tempfile.mkdtemp()

    # Determine base S3 prefix dynamically
    if custom_prefix:
        base_s3_prefix = custom_prefix.rstrip("/")
    elif lecture_id is not None:
        base_s3_prefix = f"lectures/hls/{lecture_id}"
    else:
        raise VideoTranscodingException("Either lecture_id or custom_prefix must be provided.")

    # FFmpeg multi-bitrate HLS transcoding command
    ffmpeg_cmd = [
        "ffmpeg",
        "-y",
        "-i",
        input_video_path,
        "-filter_complex",
        (
            "[0:v]split=3[v1][v2][v3];"
            "[v1]scale=w='trunc(iw/ih*1440/2)*2':h=1440:force_original_aspect_ratio=decrease[v1out];"
            "[v2]scale=w='trunc(iw/ih*1080/2)*2':h=1080:force_original_aspect_ratio=decrease[v2out];"
            "[v3]scale=w='trunc(iw/ih*720/2)*2':h=720:force_original_aspect_ratio=decrease[v3out]"
        ),
        # 2K Video Stream
        "-map",
        "[v1out]",
        "-c:v:0",
        "libx264",
        "-preset",
        "veryfast",
        "-b:v:0",
        "5000k",
        "-maxrate:0",
        "5350k",
        "-bufsize:0",
        "10000k",
        # 1080p Video Stream
        "-map",
        "[v2out]",
        "-c:v:1",
        "libx264",
        "-preset",
        "veryfast",
        "-b:v:1",
        "2500k",
        "-maxrate:1",
        "2675k",
        "-bufsize:1",
        "5000k",
        # 720p Video Stream
        "-map",
        "[v3out]",
        "-c:v:2",
        "libx264",
        "-preset",
        "veryfast",
        "-b:v:2",
        "1000k",
        "-maxrate:2",
        "1070k",
        "-bufsize:2",
        "2000k",
        # Audio Mappings
        "-map",
        "0:a",
        "-c:a:0",
        "aac",
        "-b:a:0",
        "128k",
        "-map",
        "0:a",
        "-c:a:1",
        "aac",
        "-b:a:1",
        "128k",
        "-map",
        "0:a",
        "-c:a:2",
        "aac",
        "-b:a:2",
        "96k",
        # HLS Packaging Settings
        "-f",
        "hls",
        "-hls_time",
        "8",
        "-hls_list_size",
        "0",
        "-hls_segment_filename",
        os.path.join(output_dir, "v%v/segment_%03d.ts"),
        "-master_pl_name",
        "master.m3u8",
        "-var_stream_map",
        "v:0,a:0 v:1,a:1 v:2,a:2",
        # Stream metrics out to stderr for real-time progress parsing
        "-progress",
        "pipe:2",
        os.path.join(output_dir, "v%v/prog.m3u8"),
    ]

    logger.info(f"Starting HLS transcoding for target prefix: {base_s3_prefix}...")

    process = await asyncio.create_subprocess_exec(
        *ffmpeg_cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    last_reported_pct = -1
    fallback_counter = 40  # Safeguard counter if duration is missing

    # Read FFmpeg stderr line by line out-of-band to track progress
    while True:
        line = await process.stderr.readline()
        if not line:
            break
        decoded = line.decode("utf-8", errors="ignore").strip()

        if decoded.startswith("out_time="):
            time_str = decoded.split("=")[1]
            current_seconds = parse_time_to_seconds(time_str)

            if total_duration_seconds > 0 and progress_callback:
                raw_pct = int((current_seconds / total_duration_seconds) * 44) + 40
                mapped_pct = min(84, max(40, raw_pct))

                if mapped_pct > last_reported_pct:
                    last_reported_pct = mapped_pct
                    await progress_callback(
                        mapped_pct, f"Transcoding: {mapped_pct}%"
                    )
            elif progress_callback:
                # Fallback ticker to keep progress moving if duration is 0
                if fallback_counter < 84:
                    fallback_counter += 1
                    last_reported_pct = fallback_counter
                    await progress_callback(
                        fallback_counter, f"Transcoding ({fallback_counter}%)..."
                    )

    await process.wait()

    if process.returncode != 0:
        logger.error(f"FFmpeg execution failed for prefix {base_s3_prefix}.")
        raise VideoTranscodingException("Video transcoding failed.")

    if progress_callback:
        await progress_callback(85, "Preparing upload...")

    # Gather all generated files recursively for upload
    all_files = []
    for root, _, files in os.walk(output_dir):
        for file in files:
            all_files.append(os.path.join(root, file))

    total_files = len(all_files)
    uploaded_count = 0

    public_domain = settings.R2_PUBLIC_URL.rstrip("/")

    # Upload files to Cloudflare R2 with live file-by-file progress scaling
    async with _r2_session.client(
        "s3",
        endpoint_url=settings.R2_ENDPOINT,
        aws_access_key_id=settings.R2_ACCESS_KEY,
        aws_secret_access_key=settings.R2_SECRET_KEY,
    ) as s3_client:
        for local_path in all_files:
            relative_path = os.path.relpath(local_path, output_dir)
            s3_key = f"{base_s3_prefix}/{relative_path}".replace("\\", "/")
            content_type = (
                "application/vnd.apple.mpegurl"
                if local_path.endswith(".m3u8")
                else "video/MP2T"
            )

            with open(local_path, "rb") as f:
                await s3_client.put_object(
                    Bucket=settings.R2_BUCKET_NAME,
                    Key=s3_key,
                    Body=f.read(),
                    ContentType=content_type,
                )

            uploaded_count += 1

            if total_files > 0 and progress_callback:
                upload_pct = 85 + int((uploaded_count / total_files) * 14)
                await progress_callback(
                    upload_pct,
                    f"Uploading ({uploaded_count}/{total_files})...",
                )

    # Clean up local temporary transcode directory
    for root, _, files in os.walk(output_dir, topdown=False):
        for file in files:
            os.remove(os.path.join(root, file))
        os.rmdir(root)

    master_url = f"{public_domain}/{base_s3_prefix}/master.m3u8"
    available_resolutions = ["2k", "1080p", "720p"]

    return master_url, available_resolutions