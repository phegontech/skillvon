# app/api/content.py
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    UploadFile,
    HTTPException,
)
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import ContentType, UserRole
from app.services import content_service
from app.services.upload_progress_store import progress_store
from app.db.database import get_db

router = APIRouter(prefix="/contents", tags=["Contents"])


@router.post("/lecture-video-async")
async def upload_lecture_content_async(
    lectureId: int = Form(...),
    contentType: ContentType = Form(...),
    file: UploadFile = File(...),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_db),
    instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
):
    """
    Instantly accepts the upload, kicks off background transcoding,
    and returns 200 OK so instructors can upload multiple lectures simultaneously.
    """
    try:
        await content_service.queue_lecture_video_upload(
            db=db,
            current_user=instructor,
            lecture_id=lectureId,
            file=file,
            background_tasks=background_tasks,
            content_type=contentType,
        )
        return {
            "status": "success",
            "message": "Lecture upload started in the background.",
            "lecture_id": lectureId,
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.get("/lecture-status/{lecture_id}")
async def get_lecture_upload_status(
    lecture_id: int,
    # instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
):
    """Lightweight endpoint polled by Nuxt to track multiple independent upload progress bars."""
    return await progress_store.get(lecture_id)
