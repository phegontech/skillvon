# app/api/deps.py
from typing import Callable
import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.config import settings
from app.db.database import get_db
from app.exceptions.base import UnauthorizedException, ForbiddenException
from app.models.user import User
from app.enums.enum import UserRole

security = HTTPBearer(auto_error=False)


async def get_current_user(
    auth: HTTPAuthorizationCredentials | None = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:

    if not auth or not auth.credentials:
        raise UnauthorizedException("Authentication token missing")

    token = auth.credentials

    try:
        # Decode JWT token
        payload = jwt.decode(
            token,
            settings.SECRET_JWT_KEY,
            algorithms=[settings.ALGORITHM],
        )
        user_email: str = payload.get("sub")
        if not user_email:
            raise UnauthorizedException("Invalid token payload")

    except jwt.ExpiredSignatureError:
        raise UnauthorizedException("Token has expired")
    except jwt.PyJWTError:
        raise UnauthorizedException("Could not validate credentials")

    # Retrieve user from database via Async database query
    result = await db.execute(select(User).where(User.email == user_email))
    user = result.scalar_one_or_none()

    if not user:
        raise UnauthorizedException("User not found")

    if not user.is_active:
        raise ForbiddenException("Account is deactivated")

    return user


def require_role(*allowed_roles: UserRole) -> Callable:
    """
    Role-based access control dependency factory.
    Enforces strict role checking against current_user.roles.

    Examples:
        - Single Role: Depends(require_role(UserRole.ADMIN))
        - Multiple Roles: Depends(require_role(UserRole.ADMIN, UserRole.INSTRUCTOR))
    """

    async def role_checker(current_user: User = Depends(get_current_user)) -> User:
        # Check if the user has ANY of the allowed roles
        has_permission = any(current_user.has_role(role) for role in allowed_roles)

        if not has_permission:
            raise ForbiddenException(
                "You do not have permission to perform this action"
            )
        return current_user

    return role_checker
