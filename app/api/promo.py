# app/api/promo.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.deps import require_role
from app.db.database import get_db
from app.enums.enum import UserRole
from app.models.user import User
from app.schemas.base import ApiResponse
from app.schemas.course import PromoToggleSchema
from app.services.promo_service import (
    set_global_promo_status,
    is_global_promo_active,
    get_promo_end_time,
)

router = APIRouter(prefix="/promos", tags=["Promos"])


@router.get("/status/public", status_code=status.HTTP_200_OK)
async def get_public_promo_status(
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[dict]:
    active = await is_global_promo_active(db)
    ends_at = await get_promo_end_time(db) if active else None

    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Public promo status fetched successfully",
        data={
            "isActive": active,
            "promoEndsAt": ends_at.isoformat() if ends_at else None,
        },
    )


@router.get("/status", status_code=status.HTTP_200_OK)
async def get_promo_status(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[bool]:
    active = await is_global_promo_active(db)
    return ApiResponse(
        status=200, message="Promo status fetched successfully", data=active
    )


@router.patch("/toggle", status_code=status.HTTP_200_OK)
async def toggle_promo_sales(
    payload: PromoToggleSchema,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[bool]:
    """Admin endpoint to manually switch promo sales on or off with a manual override flag."""
    await set_global_promo_status(db, payload.is_active, manual=payload.is_active)
    status_word = "activated" if payload.is_active else "deactivated"
    return ApiResponse(
        status=200,
        message=f"Global promo sales successfully {status_word}",
        data=payload.is_active,
    )
