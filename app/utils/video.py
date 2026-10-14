# app/utils/video.py
# Here I am switching from hachoir to ffprobe
import subprocess
import json
from datetime import timedelta
from app.core.logging import my_logger

logger = my_logger(__name__)


def get_video_duration_seconds(file_path: str) -> float | None:
    """Extracts duration from video files using ffprobe for maximum reliability."""
    try:
        cmd = [
            "ffprobe",
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            file_path,
        ]
        result = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True
        )
        data = json.loads(result.stdout)
        duration = float(data["format"]["duration"])
        return duration
    except Exception as e:
        logger.error(f"❌ Error extracting duration with ffprobe for {file_path}: {e}")
        return None


def format_duration(seconds: float | None) -> str:
    """Formats seconds into human-readable strings like '1h 05m' or '03m 45s'."""
    if seconds is None or seconds <= 0:
        return "N/A"

    td = timedelta(seconds=int(seconds))
    total_seconds = int(td.total_seconds())
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)

    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    elif minutes > 0:
        return f"{minutes}m {secs:02d}s"
    else:
        return f"{secs}s"
