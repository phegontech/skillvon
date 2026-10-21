# # app/services/video_transcode_service.py

# # THIS ONE CAN TRANSCODE INTO 1080 and 720p where users can select one in the fronend like other platfrom
# import av

# # --- Hotfix for faster-whisper vs PyAV v19+ metadata_errors mismatch ---
# _original_av_open = av.open
# def _patched_av_open(*args, metadata_errors=None, **kwargs):
#     return _original_av_open(*args, **kwargs)
# av.open = _patched_av_open

# import asyncio
# import os
# import tempfile
# from typing import Callable, Awaitable
# from app.core.config import settings
# from app.core.logging import my_logger
# import aioboto3
# from faster_whisper import WhisperModel

# from app.exceptions.base import VideoTranscodingException

# logger = my_logger(__name__)
# _r2_session = aioboto3.Session()


# def parse_time_to_seconds(time_str: str) -> float:
#     """Converts FFmpeg 'HH:MM:SS.xx' timestamp to total seconds."""
#     try:
#         parts = time_str.split(":")
#         return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
#     except Exception:
#         return 0.0


# async def get_video_height(input_video_path: str) -> int:
#     """Probes the input video's vertical height using ffprobe."""
#     probe_cmd = [
#         "ffprobe",
#         "-v",
#         "error",
#         "-select_streams",
#         "v:0",
#         "-show_entries",
#         "stream=height",
#         "-of",
#         "default=noprint_wrappers=1:nokey=1",
#         input_video_path,
#     ]
#     try:
#         process = await asyncio.create_subprocess_exec(
#             *probe_cmd,
#             stdout=asyncio.subprocess.PIPE,
#             stderr=asyncio.subprocess.PIPE,
#         )
#         stdout, stderr = await process.communicate()
#         if process.returncode != 0:
#             logger.warning(
#                 f"ffprobe failed: {stderr.decode(errors='ignore').strip()}. Defaulting to 1080 max height."
#             )
#             return 1080
#         return int(stdout.decode().strip())
#     except Exception as e:
#         logger.warning(
#             f"Could not determine video height ({e}). Defaulting to 1080 max height."
#         )
#         return 1080


# async def transcode_and_upload_hls(
#     input_video_path: str,
#     lecture_id: int | None = None,
#     custom_prefix: str | None = None,
#     total_duration_seconds: float = 0.0,
#     progress_callback: Callable[[int, str], Awaitable[None]] | None = None,
# ) -> tuple[str, list[str]]:
#     """
#     Transcodes video into balanced, clean multi-bitrate HLS streams (1080p & 720p)
#     with fixed standard bitrates to prevent visual artifacting or file bloat.
#     """
#     output_dir = tempfile.mkdtemp()

#     if custom_prefix:
#         base_s3_prefix = custom_prefix.rstrip("/")
#     elif lecture_id is not None:
#         base_s3_prefix = f"lectures/hls/{lecture_id}"
#     else:
#         raise VideoTranscodingException(
#             "Either lecture_id or custom_prefix must be provided."
#         )

#     input_height = await get_video_height(input_video_path)

#     # Standard clean quality tiers (balanced for quality and server stability)
#     all_tiers = [
#         {
#             "name": "1080p",
#             "height": 1080,
#             "v_bps": "2200k",
#             "v_max": "2500k",
#             "v_buf": "4400k",
#             "a_bps": "128k",
#         },
#         {
#             "name": "720p",
#             "height": 720,
#             "v_bps": "1100k",
#             "v_max": "1250k",
#             "v_buf": "2200k",
#             "a_bps": "96k",
#         },
#     ]

#     selected_tiers = [t for t in all_tiers if input_height >= t["height"]]
#     if not selected_tiers:
#         selected_tiers = [all_tiers[-1]]  # Default to 720p if source is lower

#     available_resolutions = [t["name"] for t in selected_tiers]

#     num_tiers = len(selected_tiers)
#     split_labels = "".join([f"[v{i+1}]" for i in range(num_tiers)])
#     filter_parts = [f"[0:v]split={num_tiers}{split_labels};"]

#     for i, tier in enumerate(selected_tiers):
#         h = tier["height"]
#         filter_parts.append(
#             f"[v{i+1}]scale=w='trunc(iw/ih*{h}/2)*2':h={h}:force_original_aspect_ratio=decrease[v{i+1}out];"
#         )
#     filter_complex_str = "".join(filter_parts).rstrip(";")

#     ffmpeg_cmd = [
#         "ffmpeg",
#         "-y",
#         "-i",
#         input_video_path,
#         "-filter_complex",
#         filter_complex_str,
#     ]

#     for i, tier in enumerate(selected_tiers):
#         idx = str(i)
#         ffmpeg_cmd.extend(
#             [
#                 "-map",
#                 f"[v{i+1}out]",
#                 f"-c:v:{idx}",
#                 "libx264",
#                 "-preset",
#                 "veryfast",
#                 f"-b:v:{idx}",
#                 tier["v_bps"],
#                 f"-maxrate:{idx}",
#                 tier["v_max"],
#                 f"-bufsize:{idx}",
#                 tier["v_buf"],
#             ]
#         )

#     for i, tier in enumerate(selected_tiers):
#         idx = str(i)
#         ffmpeg_cmd.extend(
#             [
#                 "-map",
#                 "0:a",
#                 f"-c:a:{idx}",
#                 "aac",
#                 f"-b:a:{idx}",
#                 tier["a_bps"],
#             ]
#         )

#     var_stream_map_str = " ".join([f"v:{i},a:{i}" for i in range(num_tiers)])

#     ffmpeg_cmd.extend(
#         [
#             "-f",
#             "hls",
#             "-hls_time",
#             "8",
#             "-hls_list_size",
#             "0",
#             "-hls_segment_filename",
#             os.path.join(output_dir, "v%v/segment_%03d.ts"),
#             "-master_pl_name",
#             "master.m3u8",
#             "-var_stream_map",
#             var_stream_map_str,
#             "-progress",
#             "pipe:2",
#             os.path.join(output_dir, "v%v/prog.m3u8"),
#         ]
#     )

#     process = await asyncio.create_subprocess_exec(
#         *ffmpeg_cmd,
#         stdout=asyncio.subprocess.PIPE,
#         stderr=asyncio.subprocess.PIPE,
#     )

#     last_reported_pct = -1
#     fallback_counter = 40

#     while True:
#         line = await process.stderr.readline()
#         if not line:
#             break
#         decoded = line.decode("utf-8", errors="ignore").strip()

#         if decoded.startswith("out_time="):
#             time_str = decoded.split("=")[1]
#             current_seconds = parse_time_to_seconds(time_str)

#             if total_duration_seconds > 0 and progress_callback:
#                 raw_pct = int((current_seconds / total_duration_seconds) * 40) + 40
#                 mapped_pct = min(80, max(40, raw_pct))

#                 if mapped_pct > last_reported_pct:
#                     last_reported_pct = mapped_pct
#                     await progress_callback(mapped_pct, f"Transcoding: {mapped_pct}%")
#             elif progress_callback:
#                 if fallback_counter < 80:
#                     fallback_counter += 1
#                     last_reported_pct = fallback_counter
#                     await progress_callback(
#                         fallback_counter, f"Transcoding ({fallback_counter}%)..."
#                     )

#     await process.wait()

#     if process.returncode != 0:
#         logger.error(f"FFmpeg execution failed for prefix {base_s3_prefix}.")
#         raise VideoTranscodingException("Video transcoding failed.")

#     if progress_callback:
#         await progress_callback(81, "Preparing upload...")

#     all_files = []
#     for root, _, files in os.walk(output_dir):
#         for file in files:
#             all_files.append(os.path.join(root, file))

#     total_files = len(all_files)
#     uploaded_count = 0
#     public_domain = settings.R2_PUBLIC_URL.rstrip("/")

#     async with _r2_session.client(
#         "s3",
#         endpoint_url=settings.R2_ENDPOINT,
#         aws_access_key_id=settings.R2_ACCESS_KEY,
#         aws_secret_access_key=settings.R2_SECRET_KEY,
#     ) as s3_client:
#         for local_path in all_files:
#             relative_path = os.path.relpath(local_path, output_dir)
#             s3_key = f"{base_s3_prefix}/{relative_path}".replace("\\", "/")
#             content_type = (
#                 "application/vnd.apple.mpegurl"
#                 if local_path.endswith(".m3u8")
#                 else "video/MP2T"
#             )

#             with open(local_path, "rb") as f:
#                 await s3_client.put_object(
#                     Bucket=settings.R2_BUCKET_NAME,
#                     Key=s3_key,
#                     Body=f.read(),
#                     ContentType=content_type,
#                 )

#             uploaded_count += 1

#             if total_files > 0 and progress_callback:
#                 upload_pct = 81 + int((uploaded_count / total_files) * 9)
#                 await progress_callback(
#                     upload_pct,
#                     f"Uploading ({uploaded_count}/{total_files})...",
#                 )

#     for root, _, files in os.walk(output_dir, topdown=False):
#         for file in files:
#             os.remove(os.path.join(root, file))
#         os.rmdir(root)

#     master_url = f"{public_domain}/{base_s3_prefix}/master.m3u8"
#     return master_url, available_resolutions


# async def generate_english_subtitles(
#     input_video_path: str,
#     base_s3_prefix: str,
# ) -> dict[str, str]:
#     """
#     Uses faster-whisper ('tiny' model on CPU, int8) for lightning-fast,
#     English-only transcription, formats as WebVTT, and uploads to R2.
#     """
#     # Using 'tiny' model ensures maximum speed and minimal memory footprint on the Netcup server
#     model = WhisperModel("tiny", device="cpu", compute_type="int8")

#     def run_transcription():
#         segments_generator, _ = model.transcribe(
#             input_video_path, task="transcribe", language="en"
#         )
#         return [
#             {"start": seg.start, "end": seg.end, "text": seg.text}
#             for seg in segments_generator
#         ]

#     segments = await asyncio.to_thread(run_transcription)

#     vtt_content = "WEBVTT - Auto-generated English subtitles\n\n"

#     for i, segment in enumerate(segments, start=1):
#         start = format_vtt_timestamp(segment["start"])
#         end = format_vtt_timestamp(segment["end"])
#         text = segment["text"].strip()

#         if not text:
#             continue

#         vtt_content += f"{i}\n{start} --> {end}\n{text}\n\n"

#     vtt_s3_key = f"{base_s3_prefix}/subtitles_en.vtt"
#     public_domain = settings.R2_PUBLIC_URL.rstrip("/")

#     async with _r2_session.client(
#         "s3",
#         endpoint_url=settings.R2_ENDPOINT,
#         aws_access_key_id=settings.R2_ACCESS_KEY,
#         aws_secret_access_key=settings.R2_SECRET_KEY,
#     ) as s3_client:
#         await s3_client.put_object(
#             Bucket=settings.R2_BUCKET_NAME,
#             Key=vtt_s3_key,
#             Body=vtt_content.encode("utf-8"),
#             ContentType="text/vtt",
#         )

#     return {"en": f"{public_domain}/{vtt_s3_key}"}


# def format_vtt_timestamp(seconds: float) -> str:
#     hours = int(seconds // 3600)
#     minutes = int((seconds % 3600) // 60)
#     secs = int(seconds % 60)
#     millis = int((seconds - int(seconds)) * 1000)
#     return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


# FOR MVP. JUST ONE RESOLUTION
# app/services/video_transcode_service.py

import av

# --- Hotfix for faster-whisper vs PyAV v19+ metadata_errors mismatch ---
_original_av_open = av.open


def _patched_av_open(*args, metadata_errors=None, **kwargs):
    return _original_av_open(*args, **kwargs)


av.open = _patched_av_open

import asyncio
import os
import tempfile
from typing import Callable, Awaitable
from app.core.config import settings
from app.core.logging import my_logger
import aioboto3
from faster_whisper import WhisperModel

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
                f"ffprobe failed: {stderr.decode(errors='ignore').strip()}. Defaulting to 1080 max height."
            )
            return 1080
        return int(stdout.decode().strip())
    except Exception as e:
        logger.warning(
            f"Could not determine video height ({e}). Defaulting to 1080 max height."
        )
        return 1080


async def transcode_and_upload_hls(
    input_video_path: str,
    lecture_id: int | None = None,
    custom_prefix: str | None = None,
    total_duration_seconds: float = 0.0,
    progress_callback: Callable[[int, str], Awaitable[None]] | None = None,
) -> tuple[str, list[str]]:
    """
    MVP Single-Stream Transcoder using a clean configuration profile array.
    """
    output_dir = tempfile.mkdtemp()

    if custom_prefix:
        base_s3_prefix = custom_prefix.rstrip("/")
    elif lecture_id is not None:
        base_s3_prefix = f"lectures/hls/{lecture_id}"
    else:
        raise VideoTranscodingException(
            "Either lecture_id or custom_prefix must be provided."
        )

    input_height = await get_video_height(input_video_path)

    # --- Clean Profile Dictionary / Array Configuration ---
    profiles = {
        "enhanced_1080p": {
            "name": "1080p",
            "height": 1080,
            "v_bps": "2800k",
            "v_max": "3200k",
            "v_buf": "5600k",
            "a_bps": "128k",
        },
        "standard_1080p": {
            "name": "1080p",
            "height": 1080,
            "v_bps": "2200k",
            "v_max": "2500k",
            "v_buf": "4400k",
            "a_bps": "128k",
        },
        "720p": {
            "name": "720p",
            "height": 720,
            "v_bps": "1100k",
            "v_max": "1250k",
            "v_buf": "2200k",
            "a_bps": "96k",
        },
    }

    # Select the right profile based on source height
    if input_height > 1080:
        selected_profile = profiles["enhanced_1080p"]
        logger.info(
            "High-resolution source detected (>1080p). Using enhanced 1080p profile."
        )
    elif input_height >= 1080:
        selected_profile = profiles["standard_1080p"]
        logger.info("Using standard 1080p profile.")
    else:
        selected_profile = profiles["720p"]
        logger.info("Using 720p profile.")

    available_resolutions = [selected_profile["name"]]
    target_height = selected_profile["height"]

    # Build single-stream FFmpeg command using the selected profile
    filter_scale_str = f"scale=w='trunc(iw/ih*{target_height}/2)*2':h={target_height}:force_original_aspect_ratio=decrease"

    ffmpeg_cmd = [
        "ffmpeg",
        "-y",
        "-i",
        input_video_path,
        "-vf",
        filter_scale_str,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-b:v",
        selected_profile["v_bps"],
        "-maxrate",
        selected_profile["v_max"],
        "-bufsize",
        selected_profile["v_buf"],
        "-c:a",
        "aac",
        "-b:a",
        selected_profile["a_bps"],
        "-f",
        "hls",
        "-hls_time",
        "8",
        "-hls_list_size",
        "0",
        "-hls_segment_filename",
        os.path.join(output_dir, "segment_%03d.ts"),
        os.path.join(output_dir, "playlist.m3u8"),
        "-progress",
        "pipe:2",
    ]

    process = await asyncio.create_subprocess_exec(
        *ffmpeg_cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    last_reported_pct = -1
    fallback_counter = 40

    while True:
        line = await process.stderr.readline()
        if not line:
            break
        decoded = line.decode("utf-8", errors="ignore").strip()

        if decoded.startswith("out_time="):
            time_str = decoded.split("=")[1]
            current_seconds = parse_time_to_seconds(time_str)

            if total_duration_seconds > 0 and progress_callback:
                raw_pct = int((current_seconds / total_duration_seconds) * 40) + 40
                mapped_pct = min(80, max(40, raw_pct))

                if mapped_pct > last_reported_pct:
                    last_reported_pct = mapped_pct
                    await progress_callback(mapped_pct, f"Transcoding: {mapped_pct}%")
            elif progress_callback:
                if fallback_counter < 80:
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
        await progress_callback(81, "Preparing upload...")

    all_files = []
    for root, _, files in os.walk(output_dir):
        for file in files:
            all_files.append(os.path.join(root, file))

    total_files = len(all_files)
    uploaded_count = 0
    public_domain = settings.R2_PUBLIC_URL.rstrip("/")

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
                upload_pct = 81 + int((uploaded_count / total_files) * 9)
                await progress_callback(
                    upload_pct,
                    f"Uploading ({uploaded_count}/{total_files})...",
                )

    for root, _, files in os.walk(output_dir, topdown=False):
        for file in files:
            os.remove(os.path.join(root, file))
        os.rmdir(root)

    playlist_url = f"{public_domain}/{base_s3_prefix}/playlist.m3u8"
    return playlist_url, available_resolutions


async def generate_english_subtitles(
    input_video_path: str,
    base_s3_prefix: str,
) -> dict[str, str]:
    """
    Uses faster-whisper ('tiny' model on CPU, int8) for lightning-fast,
    English-only transcription, formats as WebVTT, and uploads to R2.
    """
    model = WhisperModel("tiny", device="cpu", compute_type="int8")

    def run_transcription():
        segments_generator, _ = model.transcribe(
            input_video_path, task="transcribe", language="en"
        )
        return [
            {"start": seg.start, "end": seg.end, "text": seg.text}
            for seg in segments_generator
        ]

    segments = await asyncio.to_thread(run_transcription)

    vtt_content = "WEBVTT - Auto-generated English subtitles\n\n"

    for i, segment in enumerate(segments, start=1):
        start = format_vtt_timestamp(segment["start"])
        end = format_vtt_timestamp(segment["end"])
        text = segment["text"].strip()

        if not text:
            continue

        vtt_content += f"{i}\n{start} --> {end}\n{text}\n\n"

    vtt_s3_key = f"{base_s3_prefix}/subtitles_en.vtt"
    public_domain = settings.R2_PUBLIC_URL.rstrip("/")

    async with _r2_session.client(
        "s3",
        endpoint_url=settings.R2_ENDPOINT,
        aws_access_key_id=settings.R2_ACCESS_KEY,
        aws_secret_access_key=settings.R2_SECRET_KEY,
    ) as s3_client:
        await s3_client.put_object(
            Bucket=settings.R2_BUCKET_NAME,
            Key=vtt_s3_key,
            Body=vtt_content.encode("utf-8"),
            ContentType="text/vtt",
        )

    return {"en": f"{public_domain}/{vtt_s3_key}"}


def format_vtt_timestamp(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds - int(seconds)) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"
