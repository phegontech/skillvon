# # app/services/video_transcode_service.py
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


async def get_video_height(input_video_path: str) -> int:
    """Probes the input video's vertical height using ffprobe."""
    probe_cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=height",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        input_video_path,
    ]
    try:
        process = await asyncio.create_subprocess_exec(
            *probe_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode != 0:
            logger.warning(
                f"ffprobe failed: {stderr.decode(errors='ignore').strip()}. Defaulting to 1440 max height."
            )
            return 1440
        return int(stdout.decode().strip())
    except Exception as e:
        logger.warning(
            f"Could not determine video height ({e}). Defaulting to 1440 max height."
        )
        return 1440


async def transcode_and_upload_hls(
    input_video_path: str,
    lecture_id: int | None = None,
    custom_prefix: str | None = None,
    total_duration_seconds: float = 0.0,
    progress_callback: Callable[[int, str], Awaitable[None]] | None = None,
) -> tuple[str, list[str]]:
    """
    Dynamically transcodes an input video into multi-bitrate HLS adaptive streams
    based on the source video's maximum supported height.
    Uploads all segments recursively to Cloudflare R2 with live file counters.
    """
    output_dir = tempfile.mkdtemp()

    # Determine base S3 prefix dynamically
    if custom_prefix:
        base_s3_prefix = custom_prefix.rstrip("/")
    elif lecture_id is not None:
        base_s3_prefix = f"lectures/hls/{lecture_id}"
    else:
        raise VideoTranscodingException(
            "Either lecture_id or custom_prefix must be provided."
        )

    # 1. Detect source video height
    input_height = await get_video_height(input_video_path)
    logger.info(f"Detected source video height: {input_height}px")

    # 2. Define all possible quality tiers
    all_tiers = [
        {
            "name": "2k",
            "height": 1440,
            "v_bps": "5000k",
            "v_max": "5350k",
            "v_buf": "10000k",
            "a_bps": "128k",
        },
        {
            "name": "1080p",
            "height": 1080,
            "v_bps": "2500k",
            "v_max": "2675k",
            "v_buf": "5000k",
            "a_bps": "128k",
        },
        {
            "name": "720p",
            "height": 720,
            "v_bps": "1000k",
            "v_max": "1070k",
            "v_buf": "2000k",
            "a_bps": "96k",
        },
    ]

    # Filter tiers to only include resolutions supported by the source height
    selected_tiers = [t for t in all_tiers if input_height >= t["height"]]

    # Fallback if source video is lower than 720p (e.g., 480p)
    if not selected_tiers:
        selected_tiers = [all_tiers[-1]]  # Default to 720p tier

    available_resolutions = [t["name"] for t in selected_tiers]
    logger.info(
        f"Selected HLS transcoding resolutions for this video: {available_resolutions}"
    )

    # 3. Dynamically construct FFmpeg filter_complex string
    num_tiers = len(selected_tiers)
    split_labels = "".join([f"[v{i+1}]" for i in range(num_tiers)])
    filter_parts = [f"[0:v]split={num_tiers}{split_labels};"]

    for i, tier in enumerate(selected_tiers):
        h = tier["height"]
        filter_parts.append(
            f"[v{i+1}]scale=w='trunc(iw/ih*{h}/2)*2':h={h}:force_original_aspect_ratio=decrease[v{i+1}out];"
        )
    filter_complex_str = "".join(filter_parts).rstrip(";")

    # 4. Build dynamic FFmpeg argument list
    ffmpeg_cmd = [
        "ffmpeg",
        "-y",
        "-i",
        input_video_path,
        "-filter_complex",
        filter_complex_str,
    ]

    # Map video streams per selected tier
    for i, tier in enumerate(selected_tiers):
        idx = str(i)
        ffmpeg_cmd.extend(
            [
                "-map",
                f"[v{i+1}out]",
                f"-c:v:{idx}",
                "libx264",
                "-preset",
                "veryfast",
                f"-b:v:{idx}",
                tier["v_bps"],
                f"-maxrate:{idx}",
                tier["v_max"],
                f"-bufsize:{idx}",
                tier["v_buf"],
            ]
        )

    # Map audio streams per selected tier
    for i, tier in enumerate(selected_tiers):
        idx = str(i)
        ffmpeg_cmd.extend(
            [
                "-map",
                "0:a",
                f"-c:a:{idx}",
                "aac",
                f"-b:a:{idx}",
                tier["a_bps"],
            ]
        )

    var_stream_map_str = " ".join([f"v:{i},a:{i}" for i in range(num_tiers)])

    # HLS Packaging Settings
    ffmpeg_cmd.extend(
        [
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
            var_stream_map_str,
            "-progress",
            "pipe:2",
            os.path.join(output_dir, "v%v/prog.m3u8"),
        ]
    )

    logger.info(
        f"Starting dynamic HLS transcoding for target prefix: {base_s3_prefix}..."
    )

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
                    await progress_callback(mapped_pct, f"Transcoding: {mapped_pct}%")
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

    return master_url, available_resolutions
