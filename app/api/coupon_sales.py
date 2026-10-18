# app/api/coupon_sales.py
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.database import get_db
from app.api.deps import require_role
from app.models.user import User
from app.enums.enum import UserRole
from app.schemas.base import ApiResponse
from app.schemas.coupon import CouponSalesReport, CouponSalesSummary
from app.services import coupon_service

router = APIRouter(prefix="/coupon-sales", tags=["Coupon Sales"])


@router.get("/by-code/{coupon_code}", status_code=status.HTTP_200_OK)
async def get_sales_by_coupon_code(
    coupon_code: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_role(UserRole.INSTRUCTOR)),
) -> ApiResponse[CouponSalesReport]:
    report = await coupon_service.get_sales_report_by_code(
        db, coupon_code, current_user
    )
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Coupon sales report retrieved successfully",
        data=report,
    )


@router.get("/summary", status_code=status.HTTP_200_OK)
async def get_coupon_sales_summary(
    page: int = Query(1, ge=1),
    size: int = Query(100, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
) -> ApiResponse[list[CouponSalesSummary]]:
    summary = await coupon_service.get_coupon_sales_summary(db, page, size)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Coupon sales summary retrieved successfully",
        data=summary,
    )
