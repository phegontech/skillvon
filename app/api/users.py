# app/api/users.py
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_role
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.auth import (
    PasswordUpdate,
    UserResponse,
    UserSocialLinksUpdateRequest,
)
from app.schemas.base import ApiResponse
from app.services import user_service
from app.db.database import get_db

router = APIRouter(prefix="/users", tags=["Users"])


@router.get("/all", status_code=status.HTTP_200_OK)
async def get_all_users(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[list[UserResponse]]:
    """Retrieves all registered users (Admin only)."""
    users = await user_service.get_all_users(db)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Users fetched successfully",
        data=users,
    )


@router.get("/account", status_code=status.HTTP_200_OK)
async def get_own_account_details(
    current_user: User = Depends(get_current_user),
) -> ApiResponse[UserResponse]:
    """Retrieves account details for the currently authenticated user."""
    user_data = await user_service.get_own_account_details(current_user)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Account details fetched successfully",
        data=user_data,
    )


@router.get("/public/{user_id}", status_code=status.HTTP_200_OK)
async def get_public_profile(
    user_id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[UserResponse]:
    """Retrieves public profile details for a specific user ID."""
    user_data = await user_service.get_public_profile(db, user_id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Public profile fetched successfully",
        data=user_data,
    )


@router.put("/update", status_code=status.HTTP_200_OK)
async def update_own_account(
    first_name: str | None = Form(None, alias="firstName"),
    last_name: str | None = Form(None, alias="lastName"),
    phone_number: str | None = Form(None, alias="phoneNumber"),
    about: str | None = Form(None),
    file: UploadFile | None = File(None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[UserResponse]:
    """Updates the authenticated user's account details and avatar."""
    updated_user = await user_service.update_own_account(
        db=db,
        current_user=current_user,
        first_name=first_name,
        last_name=last_name,
        phone_number=phone_number,
        about=about,
        file=file,
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Account updated successfully",
        data=updated_user,
    )


@router.delete("/deactivate", status_code=status.HTTP_200_OK)
async def deactivate_own_account(
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    """Deactivates the current user's account."""
    await user_service.deactivate_own_account(
        db=db,
        current_user=current_user,
        background_tasks=background_tasks,
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Account deactivated successfully",
    )


@router.put("/update-password", status_code=status.HTTP_200_OK)
async def update_password(
    body: PasswordUpdate,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    """Updates password for the currently authenticated user."""
    await user_service.update_password(
        db=db,
        current_user=current_user,
        body=body,
        background_tasks=background_tasks,
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Password changed successfully",
    )


@router.put("/social-links", status_code=status.HTTP_200_OK)
async def update_user_social_links(
    body: UserSocialLinksUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    """Adds, updates, or deletes social links for the current user."""
    await user_service.update_user_social_links(
        db=db,
        current_user=current_user,
        social_links_dto=body.user_links,
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="User social links updated successfully",
    )


# CHECK LIFETIME MEMBER STATUS
@router.get("/lifetime")
async def check_is_lifetime_status_api(
    current_user: User = Depends(get_current_user),
):
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lifetime Status Fetched Successfully",
        data={"isLifetimeMember": current_user.is_lifetime_member},
    )
