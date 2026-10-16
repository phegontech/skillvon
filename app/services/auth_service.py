# app/services/auth_service.py
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, Request
from pwdlib import PasswordHash
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import my_logger
from app.core.security import create_access_token
from app.exceptions.base import (
    BadRequestException,
    DuplicateResourceException,
    InvalidCredentialsException,
    NotFoundException,
)
from app.models.user import PasswordResetCode, User
from app.enums.enum import AuthProvider, UserRole
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    PasswordResetConfirm,
    UserCreate,
    UserResponse,
)
from app.services.email_service import send_email
from app.services.location_service import (
    DEFAULT_COUNTRY,
    DEFAULT_CURRENCY,
    clean_phone_number,
    get_country_and_currency_from_phone,
    resolve_location_from_request,
)

# Get a logger for this file
logger = my_logger(__name__)
password_hasher = PasswordHash.recommended()


async def register_user(
    db: AsyncSession,
    body: UserCreate,
    background_tasks: BackgroundTasks,
    request: Request | None = None,
) -> UserResponse:
    """Registers a new user gracefully without failing on non-critical metadata issues."""

    # 1. Critical Check: Duplicate Email
    existing = await db.scalar(select(User).where(User.email == body.email.lower()))
    if existing:
        raise DuplicateResourceException("Email already exists")

    # 2. Non-Critical: Clean Phone Number
    cleaned_phone = clean_phone_number(body.phone_number)
    # Assign Roles (Handles incoming list or defaults to [STUDENT])
    assigned_roles = body.roles if body.roles else [UserRole.STUDENT]

    # 3. Non-Critical: Phone GeoIP Lookup
    detected_country, detected_currency = None, None
    try:
        detected_country, detected_currency = get_country_and_currency_from_phone(
            cleaned_phone
        )
    except Exception as e:
        logger.error(f"❌ Country resolution from phone failed gracefully: {e}")

    # 4. Non-Critical: IP GeoIP Lookup Fallback
    if not detected_country:
        try:
            detected_country, detected_currency = await resolve_location_from_request(
                request
            )
        except Exception as e:
            logger.error(f"❌ Country resolution from IP failed gracefully: {e}")

    # 5. Defaults if all automatic resolution fails
    final_country = body.country or detected_country or DEFAULT_COUNTRY
    final_currency = body.currency_prefix or detected_currency or DEFAULT_CURRENCY

    formatted_first_name = (
        body.first_name.strip().title()
        if body.first_name and body.first_name.strip()
        else ""
    )
    formatted_last_name = (
        body.last_name.strip().title()
        if body.last_name and body.last_name.strip()
        else None
    )

    hashed_password = password_hasher.hash(body.password)

    new_user = User(
        first_name=formatted_first_name,
        last_name=formatted_last_name,
        email=body.email.lower(),
        phone_number=cleaned_phone,
        country=final_country,
        currency_prefix=final_currency,
        password=hashed_password,
        roles=assigned_roles,
        is_active=True,
        auth_provider=AuthProvider.EMAIL,
    )

    db.add(new_user)
    await db.commit()
    await db.refresh(new_user, attribute_names=["user_links"])


    # ── Non-Critical: Auto-subscribe to Newsletter ──
    try:
        from app.schemas.newsletter import NewsletterSubscribeRequest
        from app.services import newsletter_service
        
        await newsletter_service.subscribe(db, NewsletterSubscribeRequest(email=new_user.email))
    except Exception as e:
        logger.error(f"❌ Newsletter auto-subscription failed gracefully for {new_user.email}: {e}")
        

    background_tasks.add_task(
        send_email,
        recipient=new_user.email,
        subject=f"Welcome to {settings.PROJECT_NAME}",
        template_name="email/welcome-email",
        template_variables={"name": new_user.first_name},
    )

    return UserResponse.model_validate(new_user, from_attributes=True)


async def login_user(db: AsyncSession, body: LoginRequest) -> LoginResponse:
    """Authenticates credentials and returns access token with user details."""
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if not user:
        raise NotFoundException(f"Account not found for the email: {body.email}")

    # Check if the account was created via OAuth (no password set)
    if user.password is None:
        raise BadRequestException(
            "You authenticated via Google. You can click 'Forgot Password' to create a password for email login."
        )

    if not password_hasher.verify(body.password, user.password):
        raise InvalidCredentialsException("Invalid Password")

    if not user.is_active:
        raise InvalidCredentialsException(
            "User account is not active. Contact Admin for support"
        )

    token_data = {"sub": user.email}
    token = create_access_token(data=token_data)

    return LoginResponse(
        token=token,
        id=user.id,
        currency_prefix=user.currency_prefix,
        country=user.country,
        roles=user.roles,
    )


async def forgot_password(
    db: AsyncSession,
    email: str,
    background_tasks: BackgroundTasks,
) -> None:
    """Generates password reset code and emails link to user."""
    user = await db.scalar(select(User).where(User.email == email.lower()))
    if not user:
        raise NotFoundException("User with this email not found")

    await db.execute(
        delete(PasswordResetCode).where(PasswordResetCode.user_id == user.id)
    )

    code = f"{secrets.randbelow(1000000):06d}"
    expiry_time = datetime.now(timezone.utc) + timedelta(hours=5)

    reset_code = PasswordResetCode(
        user_id=user.id,
        code=code,
        expiry_date=expiry_time,
        used=False,
    )
    db.add(reset_code)
    await db.commit()

    reset_link = f"{settings.FRONTEND_URL}/reset-password?code={code}"

    background_tasks.add_task(
        send_email,
        recipient=user.email,
        subject="Password Reset Code",
        template_name="email/password-reset",
        template_variables={
            "name": user.first_name,
            "reset_code": code,
            "reset_link": reset_link,
            "valid_hours": 5,
        },
        db=db,
        user_id=user.id,
    )


async def update_password_via_code(
    db: AsyncSession,
    body: PasswordResetConfirm,
    background_tasks: BackgroundTasks,
) -> None:
    """Validates reset code and sets a new password."""
    result = await db.execute(
        select(PasswordResetCode).where(PasswordResetCode.code == body.code)
    )
    reset_code = result.scalar_one_or_none()

    if not reset_code or reset_code.used:
        raise BadRequestException("Invalid reset code")

    if reset_code.expiry_date < datetime.now(timezone.utc):
        raise BadRequestException("Reset code has expired")

    user = await db.scalar(select(User).where(User.id == reset_code.user_id))
    if not user:
        raise NotFoundException("User associated with this reset code not found")

    user.password = password_hasher.hash(body.new_password)

    await db.execute(
        delete(PasswordResetCode).where(PasswordResetCode.user_id == user.id)
    )

    await db.commit()

    background_tasks.add_task(
        send_email,
        recipient=user.email,
        subject="Password Updated Successfully",
        template_name="email/password-update-confirmation",
        template_variables={"name": user.first_name},
        db=db,
        user_id=user.id,
    )
