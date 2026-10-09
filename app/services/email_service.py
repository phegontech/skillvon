# app/services/email_service.py
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict
from datetime import datetime
import aiosmtplib
from jinja2 import Environment, FileSystemLoader
import resend
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import my_logger
from app.enums.enum import NotificationType
from app.models.notification import Notification

# Get a logger for this file
logger = my_logger(__name__)

# Initialize Resend API Key globally
resend.api_key = settings.RESEND_API_KEY

# Configure Jinja2 Template Directory: app/templates
TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
jinja_env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=True)


async def send_email(
    recipient: str,
    subject: str,
    template_name: str | None = None,
    template_variables: Dict[str, Any] | None = None,
    body: str | None = None,
    db: AsyncSession | None = None,
    user_id: int | None = None,  # Pass user ID here
) -> None:
    """
    Sends an email using aiosmtplib and records the notification in the DB.
    Equivalent to Spring Boot EmailServiceImpl.
    """

    try:
        logger.info(f"✅ Attempting To Send Email out to {recipient}")
        # Prepare context variables and include global defaults
        context = template_variables or {}
        context.setdefault("project_name", settings.PROJECT_NAME)
        context.setdefault("frontend_url", settings.FRONTEND_URL)
        context.setdefault("current_year", datetime.now().year)

        # Render HTML content if template is provided
        if template_name:
            # Append .html extension if missing
            full_template_name = (
                template_name
                if template_name.endswith(".html")
                else f"{template_name}.html"
            )
            template = jinja_env.get_template(full_template_name)
            html_content = template.render(**context)
        else:
            html_content = body or ""

        # # EMAIL SENDING USING RESEND HERE
        # Construct Resend Payload using your custom domain alias
        params: resend.Emails.SendParams = {
            "from": settings.MAIL_FROM,  # Evaluates to: skillvon <support@skillvon.com>
            "to": [recipient],
            "subject": subject,
            "html": html_content,
        }

        # Send asynchronously over HTTPS
        response = await resend.Emails.send_async(params)
        logger.info(
            f"✅ Email successfully sent out to {recipient}. Resend ID: {response.get('id')}"
        )

        # # EMAIL SENDING USING SMTP HERE
        # # Construct Email Message
        # message = EmailMessage()
        # message["From"] = settings.MAIL_FROM
        # message["To"] = recipient
        # message["Subject"] = subject
        # message.add_alternative(html_content, subtype="html")

        # # Send via aiosmtplib

        # is_port_465 = settings.MAIL_PORT == 465

        # await aiosmtplib.send(
        #     message,
        #     hostname=settings.MAIL_HOST,
        #     port=settings.MAIL_PORT,
        #     username=settings.MAIL_USERNAME,
        #     password=settings.MAIL_PASSWORD,
        #     use_tls=is_port_465,  # True for 465, False for 587
        #     start_tls=not is_port_465,  # False for 465, True for 587
        #     timeout=15.0,
        # )

        # logger.info(f"✅ Email successfully sent out to {recipient}")

        # Save record in Database if DB session is provided
        if db:
            notification = Notification(
                user_id=user_id,
                recipient=recipient,
                subject=subject,
                body=f"Email notification: {subject}",  # Lightweight text summary instead of full HTML
                type=NotificationType.EMAIL,
                is_read=True,
            )
            db.add(notification)
            await db.commit()

    except Exception as e:
        logger.error(f"❌ Failed to send email to {recipient}: {str(e)}", exc_info=True)
