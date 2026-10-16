from fastapi import BackgroundTasks, Request
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.core.security import create_access_token
from app.enums.enum import AuthProvider, UserRole
from app.exceptions.base import BadRequestException
from app.models.user import User
from app.services.email_service import send_email

from app.core.logging import my_logger
from app.services.location_service import (
    DEFAULT_COUNTRY,
    DEFAULT_CURRENCY,
    get_country_and_currency_from_locale,
    resolve_location_from_request,
)


logger = my_logger(__name__)


async def _get_or_create_user_from_google(
    db: AsyncSession,
    user_data: dict,
    request: Request | None = None,
) -> tuple[User, bool]:
    """Get existing user or create new one from Google data, returning (user, created) tuple."""
    email = user_data.get("email")

    if not email:
        raise BadRequestException("Google profile did not return an email address.")

    email_clean = email.lower()
    raw_first_name = user_data.get("given_name") or user_data.get("name", "")
    raw_last_name = user_data.get("family_name", "")
    picture = user_data.get("picture")

    valid_profile_url = (
        picture 
        if isinstance(picture, str) and picture.startswith(("http://", "https://")) 
        else None
    )

    user = await db.scalar(select(User).where(User.email == email_clean))

    if not user:
        # Detect country & currency ONLY during initial registration
        locale = user_data.get("locale")
        (
            detected_country,
            detected_currency,
        ) = get_country_and_currency_from_locale(locale)

        if not detected_country:
            (
                detected_country,
                detected_currency,
            ) = await resolve_location_from_request(request)

        final_country = detected_country or DEFAULT_COUNTRY
        final_currency = detected_currency or DEFAULT_CURRENCY

        formatted_first_name = raw_first_name.strip().title() if raw_first_name else ""
        formatted_last_name = raw_last_name.strip().title() if raw_last_name else None

        user = User(
            first_name=formatted_first_name,
            last_name=formatted_last_name,
            email=email_clean,
            roles=[UserRole.STUDENT],
            is_active=True,
            auth_provider=AuthProvider.GOOGLE,
            country=final_country,
            currency_prefix=final_currency,
            profile_url=valid_profile_url, 
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        logger.info(f"✅ Created new user: {email} (ID: {user.id})")

        # ── Non-Critical: Auto-subscribe to Newsletter for Google signups ──
        try:
            from app.schemas.newsletter import NewsletterSubscribeRequest
            from app.services import newsletter_service
            
            await newsletter_service.subscribe(db, NewsletterSubscribeRequest(email=user.email))
        except Exception as e:
            logger.error(f"❌ Newsletter auto-subscription failed gracefully for Google user {user.email}: {e}")

        return user, True
    else:
        logger.info(f"✅ Found existing user: {email} (ID: {user.id})")
        return user, False


async def _get_user_info(access_token: str) -> dict:
    """Get user info from Google using access token"""
    async with httpx.AsyncClient() as client:
        response = await client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        return response.json()


async def _exchange_code_for_token(code: str) -> dict:
    """Exchange authorization code for access token"""

    token_url = "https://oauth2.googleapis.com/token"

    data = {
        "code": code,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": settings.GOOGLE_REDIRECT_URL,
        "grant_type": "authorization_code",
    }

    async with httpx.AsyncClient() as client:
        response = await client.post(token_url, data=data)
        return response.json()


async def process_google_callback_workflow(
    db: AsyncSession, code: str, background_tasks: BackgroundTasks, request: Request
) -> User:
    
    token_data = await _exchange_code_for_token(code)

    access_token = token_data.get("access_token")

    if not access_token:
        raise BadRequestException(
            "Failed to get access token from Google response: {token_data}"
        )

    print("✅ Access token obtained")

    print("🔄 Fetching user info...")

    user_info = await _get_user_info(access_token)

    print(f"📧 User email: {user_info.get('email')}")

    if not user_info.get("email"):
        raise BadRequestException("Google user profile payload missing verified email key.")

    # Sync with DB engine and receive both user and created boolean flag
    user, created = await _get_or_create_user_from_google(
        db=db, user_data=user_info, request=request
    )

    # Only send welcome email if a NEW user was created during this flow
    if created:
        background_tasks.add_task(
            send_email,
            recipient=user.email,
            subject=f"Welcome to {settings.PROJECT_NAME}",
            template_name="email/welcome-email",
            template_variables={"name": user.first_name},
        )

    return user



async def generate_user_token(user: User) -> str:
    token_data = {"sub": user.email}
    return create_access_token(data=token_data)