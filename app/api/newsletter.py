# app/api/newsletter.py
from fastapi import APIRouter, BackgroundTasks, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.newsletter import (
    NewsletterBroadcastRequest,
    NewsletterSubscribeRequest,
    NewsletterSubscriberResponse,
)
from app.services import newsletter_service
from app.db.database import get_db

router = APIRouter(prefix="/newsletter", tags=["Newsletter"])


@router.post("/subscribe", status_code=status.HTTP_201_CREATED)
async def subscribe_to_newsletter(
    payload: NewsletterSubscribeRequest,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[NewsletterSubscriberResponse]:
    """Public endpoint to subscribe to the newsletter."""
    subscriber = await newsletter_service.subscribe(db, payload)
    return ApiResponse(
        status=status.HTTP_201_CREATED,
        message="Subscribed successfully",
        data=NewsletterSubscriberResponse.model_validate(subscriber),
    )


@router.post("/unsubscribe", status_code=status.HTTP_200_OK)
async def unsubscribe_from_newsletter(
    payload: NewsletterSubscribeRequest,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    """Public endpoint to unsubscribe from the newsletter."""
    await newsletter_service.unsubscribe(db, payload.email)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Unsubscribed successfully",
        data=None,
    )


@router.post("/broadcast", status_code=status.HTTP_202_ACCEPTED)
async def broadcast_newsletter(
    payload: NewsletterBroadcastRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[str]:
    """Admin-only endpoint to dispatch a batch newsletter email in the background."""
    background_tasks.add_task(
        newsletter_service.process_broadcast,
        db=db,
        subject=payload.subject,
        body_html=payload.body_html,
    )

    return ApiResponse(
        status=status.HTTP_202_ACCEPTED,
        message="Newsletter broadcast job initiated in background",
        data="Processing",
    )
