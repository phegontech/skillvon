# app/api/coupon.py
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.database import get_db
from app.api.deps import get_current_user, require_role
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.coupon import (
    CouponDTO,
    CouponValidationRequest,
    CouponValidationResponse,
    ToggleCouponStatusDTO,
)
from app.services import coupon_service

router = APIRouter(prefix="/coupons", tags=["Coupons"])


@router.post("", status_code=status.HTTP_200_OK)
async def create_coupon(
    dto: CouponDTO,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[CouponDTO]:
    data = await coupon_service.create_coupon(db, dto, current_user)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Coupon created successfully", data=data
    )


@router.get("/code/{code}", status_code=status.HTTP_200_OK)
async def get_coupon_by_code(
    code: str,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CouponDTO]:
    data = await coupon_service.get_coupon_by_code(db, code)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Coupon retrieved successfully", data=data
    )


@router.get("/instructor", status_code=status.HTTP_200_OK)
async def get_my_created_coupons(
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[list[CouponDTO]]:
    data = await coupon_service.get_my_coupons(
        db=db, current_user=current_user, page=page, size=size
    )
    return ApiResponse(
        status=status.HTTP_200_OK, message="My created coupons retrieved", data=data
    )


@router.get("", status_code=status.HTTP_200_OK)
async def get_all_coupons(
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[list[CouponDTO]]:
    data = await coupon_service.get_all_coupons(db, page, size)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Coupons retrieved successfully", data=data
    )


@router.put("/{coupon_id}", status_code=status.HTTP_200_OK)
async def update_coupon(
    coupon_id: int,
    dto: CouponDTO,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[CouponDTO]:
    data = await coupon_service.update_coupon(db, coupon_id, dto, current_user)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Coupon updated successfully", data=data
    )


@router.delete("/{coupon_id}", status_code=status.HTTP_200_OK)
async def delete_coupon(
    coupon_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    await coupon_service.delete_coupon(db, coupon_id, current_user)
    return ApiResponse(status=status.HTTP_200_OK, message="Coupon deleted successfully")


@router.patch("/status", status_code=status.HTTP_200_OK)
async def toggle_coupon_active_status(
    dto: ToggleCouponStatusDTO,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    await coupon_service.toggle_coupon_status(
        db=db, coupon_id=dto.id, is_active=dto.is_active, current_user=current_user
    )
    return ApiResponse(status=status.HTTP_200_OK, message="Coupon status updated")


@router.post("/validate", status_code=status.HTTP_200_OK)
async def validate_coupon(
    request: CouponValidationRequest,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[CouponValidationResponse]:
    data = await coupon_service.validate_and_calculate_discount(db, request)
    return ApiResponse(
        status=status.HTTP_200_OK, message="Coupon validated successfully", data=data
    )
