# app/services/user_service.py
import re
import uuid

from fastapi import BackgroundTasks, UploadFile
from pwdlib import PasswordHash
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import my_logger
from app.enums.enum import UserRole
from app.exceptions.base import BadRequestException, NotFoundException
from app.models.course import Course
from app.models.user import User, UserSocialLink
from app.schemas.auth import (
    InstructorBankingUpdateRequest,
    PasswordUpdate,
    UserResponse,
    UserSocialLinkSchema,
)
from app.services.email_service import send_email
from app.services.location_service import clean_phone_number
from app.services.storage_service import delete_file_from_r2_by_url, upload_file_to_r2

password_hasher = PasswordHash.recommended()


# Get a logger for this file
logger = my_logger(__name__)


def _capitalize(text: str | None) -> str | None:
    """Capitalizes the first letter of a string, matching Spring Boot's helper."""
    if not text:
        return text
    return text.strip().capitalize()


async def get_all_users(
    db: AsyncSession, role: UserRole | None = None
) -> list[UserResponse]:
    stmt = select(User).order_by(desc(User.id))

    if role:
        role_value = role.value if hasattr(role, "value") else str(role)
        stmt = stmt.where(User.roles.contains([role_value]))

    result = await db.execute(stmt)
    users = result.scalars().all()
    return [UserResponse.model_validate(u, from_attributes=True) for u in users]


async def get_own_account_details(current_user: User) -> UserResponse:
    """Returns profile details for the currently authenticated user."""
    return UserResponse.model_validate(current_user, from_attributes=True)


async def get_public_profile(db: AsyncSession, user_id: int) -> UserResponse:
    """Retrieves public profile information for a specific user ID."""
    user = await db.get(User, user_id)
    if not user:
        raise NotFoundException("Public Information Not Found")

    return UserResponse.model_validate(user, from_attributes=True)


async def update_own_account(
    db: AsyncSession,
    current_user: User,
    first_name: str | None = None,
    last_name: str | None = None,
    phone_number: str | None = None,
    about: str | None = None,
    file: UploadFile | None = None,
) -> UserResponse:
    """
    Updates the authenticated user's account details.
    Handles R2 image upload and previous image deletion if a new file is provided.
    """
    if file and file.filename:
        if current_user.profile_url:
            await delete_file_from_r2_by_url(current_user.profile_url)

        if "." in file.filename:
            base_name, file_ext = file.filename.rsplit(".", 1)
        else:
            base_name, file_ext = file.filename, "jpg"

        clean_base_name = re.sub(r"[^\w\-]", "_", base_name)
        short_uuid = uuid.uuid4().hex[:5]

        # Profile image structured under user ID folder
        r2_key = f"profile/{current_user.id}/{short_uuid}_{clean_base_name}.{file_ext.lower()}"

        new_image_url = await upload_file_to_r2(r2_key, file)
        current_user.profile_url = new_image_url

    if first_name is not None:
        current_user.first_name = _capitalize(first_name)
    if last_name is not None:
        current_user.last_name = _capitalize(last_name)
    if phone_number is not None:
        current_user.phone_number = clean_phone_number(phone_number)
    if about is not None:
        current_user.about = about

    db.add(current_user)
    await db.commit()
    await db.refresh(current_user)

    return UserResponse.model_validate(current_user, from_attributes=True)


async def deactivate_own_account(
    db: AsyncSession,
    current_user: User,
    background_tasks: BackgroundTasks,
) -> None:
    """Deactivates current user's account and dispatches a notification email."""
    current_user.is_active = False
    db.add(current_user)
    await db.commit()

    background_tasks.add_task(
        send_email,
        recipient=current_user.email,
        subject="Account Deactivated",
        template_name="email/account-deactivated",
        template_variables={"name": current_user.first_name},
        db=db,
        user_id=current_user.id,
    )


async def update_password(
    db: AsyncSession,
    current_user: User,
    body: PasswordUpdate,
    background_tasks: BackgroundTasks,
) -> None:
    """
    Updates password. Checks old password if user already has a password set (local auth).
    If user authenticated via OAuth (no password set), sets a new password directly.
    """
    if current_user.password:
        if not body.old_password or not body.new_password:
            raise BadRequestException("Old and New Password Required")

        if not password_hasher.verify(body.old_password, current_user.password):
            raise BadRequestException("Old Password not Correct")
    else:
        if not body.new_password:
            raise BadRequestException("New Password Required")

    current_user.password = password_hasher.hash(body.new_password)
    db.add(current_user)
    await db.commit()

    background_tasks.add_task(
        send_email,
        recipient=current_user.email,
        subject="Your Password Was Successfully Changed",
        template_name="email/password-update-confirmation",
        template_variables={"name": current_user.first_name},
        db=db,
        user_id=current_user.id,
    )


async def update_user_social_links(
    db: AsyncSession,
    current_user: User,
    social_links_dto: list[UserSocialLinkSchema],
) -> None:
    """
    Upserts or deletes specific social links for the user.
    """
    if not social_links_dto:
        return

    stmt = select(User).where(User.id == current_user.id)
    result = await db.execute(stmt)
    user = result.scalar_one()

    existing_links_map = {link.social_link_type: link for link in user.user_links}

    for dto in social_links_dto:
        if not dto.social_link_type:
            raise BadRequestException("socialLinkType is required for every link.")

        clean_url = dto.url.strip() if dto.url else ""

        if dto.social_link_type in existing_links_map:
            existing_link = existing_links_map[dto.social_link_type]
            if not clean_url:
                user.user_links.remove(existing_link)
            else:
                existing_link.url = clean_url
        else:
            if clean_url:
                new_link = UserSocialLink(
                    user_id=user.id,
                    social_link_type=dto.social_link_type,
                    url=clean_url,
                )
                user.user_links.append(new_link)

    db.add(user)
    await db.commit()


async def update_instructor_banking(
    db: AsyncSession,
    current_user: User,
    payload: InstructorBankingUpdateRequest,
) -> User:
    """Updates bank account payout details for an instructor."""
    current_user.bank_name = payload.bank_name.strip()
    current_user.account_number = payload.account_number.strip()
    current_user.account_name = payload.account_name.strip()
    current_user.payout_currency = "NGN"  # Enforced Naira currency

    db.add(current_user)
    await db.commit()
    await db.refresh(current_user)
    return current_user


async def get_instructor_public_profile_by_name(
    db: AsyncSession, name_slug: str
) -> dict:
    """Retrieves public profile, social links, ratings, and taught courses by name slug."""
    parts = name_slug.split("-")
    if len(parts) < 2:
        raise NotFoundException("Invalid instructor profile URL format.")

    first_name_query = parts[0].capitalize()
    last_name_query = " ".join(parts[1:]).title()

    stmt = select(User).where(
        User.first_name.ilike(first_name_query),
        User.last_name.ilike(last_name_query),
        User.roles.any(UserRole.INSTRUCTOR),
    )
    user = (await db.execute(stmt)).scalar_one_or_none()
    if not user:
        raise NotFoundException("Instructor profile not found.")

    # Fetch courses taught by this instructor
    courses_stmt = select(Course).where(Course.instructor_id == user.id)
    courses = (await db.execute(courses_stmt)).scalars().all()

    return {
        "id": user.id,
        "fullName": user.full_name,
        "profileUrl": user.profile_url,
        "about": user.about,
        "socialLinks": user.user_links,
        "courses": [
            {
                "id": c.id,
                "title": c.title,
                "slug": c.slug,
                "coverImageUrl": c.cover_image_url,
                "price": float(c.price),
                "totalEnrollments": c.total_enrollments,
            }
            for c in courses
        ],
    }


async def admin_update_user_role(
    db: AsyncSession, userId: int, role: UserRole, action: str
) -> UserResponse:
    """Admin function to add or remove a specific role from any user."""
    user = await db.get(User, userId)
    if not user:
        raise NotFoundException(f"User not found with ID: {userId}")

    if action == "ADD":
        user.add_role(role)
    elif action == "REMOVE":
        user.remove_role(role)
    else:
        raise BadRequestException("Invalid action. Must be 'ADD' or 'REMOVE'.")

    db.add(user)
    await db.commit()
    await db.refresh(user)

    return UserResponse.model_validate(user, from_attributes=True)
