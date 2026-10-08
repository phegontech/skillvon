# app/api/auth.py
import traceback

from urllib.parse import urlencode
from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.core.config import settings
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    UserCreate,
    UserResponse,
)
from app.schemas.base import ApiResponse
from app.services.auth_service import (
    forgot_password,
    login_user,
    register_user,
    update_password_via_code,
)
from app.services.google_auth_service import (
    generate_user_token,
    process_google_callback_workflow,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", status_code=status.HTTP_200_OK)
async def register_user_api(
    request: Request,
    body: UserCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[UserResponse]:
    """Registers a new user account."""
    user_data = await register_user(db, body, background_tasks, request=request)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="User Registered Successfully",
        data=user_data,
    )


@router.post("/login", status_code=status.HTTP_200_OK)
async def login_user_api(
    request: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LoginResponse]:
    """Logs in an existing user and returns JWT token."""
    login_data = await login_user(db, request)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Login Successful",
        data=login_data,
    )


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
async def forgot_password_api(
    password_reset_request: PasswordResetRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    """Dispatches password reset token to provided user email."""
    await forgot_password(db, password_reset_request.email, background_tasks)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Password reset code sent to your email",
    )


@router.post("/reset-password", status_code=status.HTTP_200_OK)
async def reset_password_api(
    request: PasswordResetConfirm,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[None]:
    """Resets user password using reset code."""
    await update_password_via_code(db, request, background_tasks)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Password updated successfully",
    )


@router.get("/login/google")
async def google_reg_login():

    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": f"{settings.GOOGLE_REDIRECT_URL}",
        "response_type": "code",
        "scope": "email profile",
        "access_type": "offline",
    }

    auth_url = f"{settings.GOOGLE_AUTH_BASE_URL}?{urlencode(params)}"
    print(f"🔐 Google login initiated")
    print(f"   Redirect URI: {params['redirect_uri']}")

    return RedirectResponse(url=auth_url)


@router.get("/google/callback")
async def google_callback(
    background_tasks: BackgroundTasks,
    request: Request,
    code: str = None,
    db: AsyncSession = Depends(get_db),
):
    print(" ✅ Google Callback Received")

    error = request.query_params.get("error")
    if error:
        print(f"❌ Google returned error: {error}")
        return RedirectResponse(url=f"{settings.FRONTEND_URL}/auth-error?error={error}")

    if not code:
        print("❌ No authorization code received")
        return RedirectResponse(
            url=f"{settings.FRONTEND_URL}/auth-error?error=No authorization code"
        )

    try:
        user = await process_google_callback_workflow(
            db=db, code=code, background_tasks=background_tasks, request=request
        )

        auth_token = await generate_user_token(user)

        # Extract roles list safely handling both Enums and strings
        roles_list = [r.value if hasattr(r, "value") else str(r) for r in user.roles]

        # Primary role for legacy single-role frontend expectations
        primary_role = roles_list[0] if roles_list else "student"

        # Comma-separated roles for multi-role aware frontend routing
        roles_str = ",".join(roles_list)

        print(f"✅ 🔑 JWT token generated for user ID: {user.id}, Roles: {roles_list}")

        redirect_url = f"{settings.FRONTEND_URL}/auth-success?token={auth_token}&role={primary_role}&roles={roles_str}"
        print(f" ✅ 🔄 Redirecting to: {redirect_url}")
        return RedirectResponse(url=redirect_url)

    except ValueError as val_err:
        print(f"⚠️ Validation error encountered during OAuth handling: {val_err}")
        return RedirectResponse(
            url=f"{settings.FRONTEND_URL}/auth-error?error={str(val_err)}"
        )
    except Exception as e:
        print(f"❌ ERROR in Google callback pipeline: {str(e)}")
        traceback.print_exc()
        return RedirectResponse(
            url=f"{settings.FRONTEND_URL}/auth-error?error=Unexpected authentication fault processing request."
        )
