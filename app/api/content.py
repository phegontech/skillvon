# app/api/content.py

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from sse_starlette.sse import EventSourceResponse
from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import ContentType, UserRole
from app.services import content_service
from app.db.database import get_db
router = APIRouter(prefix="/contents", tags=["Contents"])




@router.post("/lecture-video-stream")
async def upload_lecture_content_stream(
    lectureId: int = Form(...),
    contentType: ContentType = Form(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
):
    """Streams YouTube upload percentage progress in real-time using Server-Sent Events (SSE)."""
    
    async def event_generator():
        async for data_str in content_service.process_lecture_content_upload_stream(
            db=db,
            current_user=instructor,
            lecture_id=lectureId,
            file=file,
            content_type=contentType,
        ):
            yield {"data": data_str}

    return EventSourceResponse(event_generator())