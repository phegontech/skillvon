# app/services/newsletter_service.py
import logging
from datetime import datetime
from typing import AsyncGenerator

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.base import BadRequestException, NotFoundException
from app.models.notification import NewsletterSubscriber
from app.schemas.newsletter import BroadcastResultResponse, NewsletterSubscribeRequest

logger = logging.getLogger(__name__)



async def subscribe(
    db: AsyncSession, payload: NewsletterSubscribeRequest
) -> NewsletterSubscriber:
    """Subscribes an email or reactivates an existing unsubscribed user."""
    result = await db.execute(
        select(NewsletterSubscriber).where(NewsletterSubscriber.email == payload.email)
    )
    subscriber = result.scalar_one_or_none()

    if subscriber:
        if subscriber.is_active:
            raise BadRequestException("This email is already subscribed.")
        
        # Reactivate subscription and ALWAYS fix missing/null subscribed_at timestamps
        subscriber.is_active = True
        subscriber.unsubscribed_at = None
        subscriber.subscribed_at = datetime.utcnow()
    else:
        # Create new subscriber
        subscriber = NewsletterSubscriber(
            email=payload.email,
            is_active=True,
            subscribed_at=datetime.utcnow(),
        )
        db.add(subscriber)

    await db.commit()
    await db.refresh(subscriber)
    return subscriber


async def unsubscribe(db: AsyncSession, email: str) -> None:
    """Deactivates a subscriber record."""
    result = await db.execute(
        select(NewsletterSubscriber).where(NewsletterSubscriber.email == email)
    )
    subscriber = result.scalar_one_or_none()

    if not subscriber or not subscriber.is_active:
        raise NotFoundException("Active subscription not found for this email.")

    subscriber.is_active = False
    subscriber.unsubscribed_at = datetime.utcnow()
    await db.commit()


async def get_active_subscribers_batch(
    db: AsyncSession, batch_size: int = 500
) -> AsyncGenerator[list[str], None]:
    """Yields batches of active subscriber emails using chunking to save memory."""
    offset = 0
    while True:
        result = await db.execute(
            select(NewsletterSubscriber.email)
            .where(
                NewsletterSubscriber.is_active == True
            )  # Leverages idx_newsletter_active_email
            .order_by(NewsletterSubscriber.id)
            .offset(offset)
            .limit(batch_size)
        )
        emails = list(result.scalars().all())
        if not emails:
            break
        yield emails
        offset += batch_size


async def process_broadcast(
    db: AsyncSession, subject: str, body_html: str
) -> BroadcastResultResponse:
    """Processes batch sending of email newsletter across all active subscribers."""
    total_sent = 0
    total_failed = 0
    total_subscribers = 0

    async for email_batch in get_active_subscribers_batch(db, batch_size=500):
        total_subscribers += len(email_batch)
        for email in email_batch:
            try:
                # TODO: Replace with your actual email service call (e.g., SendGrid, AWS SES, Resend)
                # await send_email(to=email, subject=subject, body=body_html)
                total_sent += 1
            except Exception as e:
                logger.error(f"Failed to send newsletter to {email}: {str(e)}")
                total_failed += 1

    return BroadcastResultResponse(
        total_subscribers=total_subscribers,
        sent_count=total_sent,
        failed_count=total_failed,
    )
