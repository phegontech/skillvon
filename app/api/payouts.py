# app/api/payouts.py
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_role
from app.db.database import get_db
from app.enums.enum import UserRole
from app.models.user import User
from app.schemas.payout import InstructorManualPayoutRequest
from app.services.payout_service import (
    get_admin_instructors_monthly_report,
    get_instructor_monthly_payout_tracker,
    pay_specific_instructor_monthly,
    process_monthly_payouts_for_all_instructors,
)
from app.schemas.base import ApiResponse

router = APIRouter(prefix="/payouts", tags=["Instructor Payouts"])


@router.get("/tracker", status_code=status.HTTP_200_OK)
async def instructor_payout_tracker_endpoint(
    db: AsyncSession = Depends(get_db),
    current_instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
):
    """
    Instructor Page Tracker:
    Tracks total earnings, exact payout stats per month, and whether it has been paid out or is below minimum.
    """
    tracker = await get_instructor_monthly_payout_tracker(db, current_instructor)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Instructor payout tracker retrieved successfully",
        data=tracker,
    )


@router.post(
    "/admin/process-monthly",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)
async def admin_process_monthly_payouts_endpoint(
    db: AsyncSession = Depends(get_db),
):
    """
    Admin-only utility endpoint to execute monthly payouts for previous month's earnings.
    Enforces the 10,000 Naira minimum payout and marks qualified records as PAID.
    """
    summary = await process_monthly_payouts_for_all_instructors(db)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Monthly payouts processed successfully",
        data=summary,
    )


@router.post(
    "/admin/pay-instructor",
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(require_role(UserRole.ADMIN))],
)
async def admin_pay_specific_instructor_endpoint(
    payload: InstructorManualPayoutRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Admin-only endpoint to manually pay a specific instructor for a given month/year.
    Validates accumulated earnings and marks the month as PAID.
    """
    payout = await pay_specific_instructor_monthly(db, payload)

    return ApiResponse(
        status=status.HTTP_200_OK,
        message=f"Successfully processed payout for {payload.email} for {payload.month}/{payload.year}",
        data={
            "instructorId": payout.instructor_id,
            "year": payout.year,
            "month": payout.month,
            "amountPaid": float(payout.amount),
            "status": payout.status,
            "paidAt": payout.paid_at,
        },
    )



@router.get("/admin/monthly-report", status_code=status.HTTP_200_OK)
async def get_admin_monthly_report_api(
    year: int = Query(..., ge=2026, le=2100, description="Target earnings year"),
    month: int = Query(..., ge=1, le=12, description="Target earnings month (1-12)"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_role(UserRole.ADMIN)),
):
    """Admin endpoint to fetch monthly earnings and payout status for all instructors."""
    report = await get_admin_instructors_monthly_report(db, year, month)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Instructors monthly report fetched successfully",
        data=report,
    )