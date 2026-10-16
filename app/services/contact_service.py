# app/services/contact_service.py
from fastapi import BackgroundTasks
from app.schemas.contact import ContactRequest
from app.services.email_service import send_email
from app.core.config import settings


async def submit_contact_message(
    payload: ContactRequest,
    background_tasks: BackgroundTasks,
) -> None:
    """Dispatches contact form submission to support@skillvon.com in the background."""

    support_email = settings.ADMIN_NOTIFICATION_EMAIL
    support_recipient = (
        support_email.strip()
        if support_email and support_email.strip()
        else "support@skillvon.com"
    )

    background_tasks.add_task(
        send_email,
        recipient=support_recipient,
        subject=f"New Support Inquiry from {payload.email}",
        template_name="email/contact-support",
        template_variables={
            "name": payload.name or "Anonymous User",
            "email": payload.email,
            "message": payload.message,
        },
    )
