# app/utils/video.py
from datetime import timedelta
from hachoir.metadata import extractMetadata
from hachoir.parser import createParser
from app.core.logging import my_logger

logger = my_logger(__name__)


def get_video_duration_seconds(file_path: str) -> float | None:
    """Extracts duration from .mp4/.mov files using hachoir header metadata parsing."""
    try:
        parser = createParser(file_path)
        if not parser:
            logger.warning(f"⚠️ Hachoir could not create parser for {file_path}")
            return None

        with parser:
            metadata = extractMetadata(parser)
            if metadata and metadata.has("duration"):
                duration: timedelta = metadata.get("duration")
                return float(duration.total_seconds())

        logger.warning(f"⚠️ No duration metadata found in {file_path}")
        return None
    except Exception as e:
        logger.error(f"❌ Error extracting duration with hachoir for {file_path}: {e}")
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
