from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List  # Assumes you have an instructor role dependency
from app.api.deps import require_role
from app.db.database import get_db
from app.enums.enum import UserRole
from app.models.user import User
from app.services.earnings_service import (
    get_instructor_dashboard_stats,
    get_instructor_earnings_history,
)

router = APIRouter(prefix="/earnings", tags=["Instructor Dashboard"])


@router.get("/analytics")
async def instructor_analytics_endpoint(
    db: AsyncSession = Depends(get_db),
    current_instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
):
    """Fetch high-level revenue metrics, total sales, and student counts for instructor."""
    stats = await get_instructor_dashboard_stats(db, current_instructor)
    return {
        "status": "success",
        "data": stats,
    }



@router.get("/earnings")
async def instructor_earnings_history_endpoint(
    year: int | None = Query(None, description="Filter by year (e.g. 2026)"),
    month: int | None = Query(None, ge=1, le=12, description="Filter by month (1-12)"),
    skip: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_instructor: User = Depends(require_role(UserRole.INSTRUCTOR)),
):
    """Fetch paginated revenue logs showing exact 70% shares per course sale, filtered by year/month."""
    earnings = await get_instructor_earnings_history(
        db, current_instructor, year=year, month=month, skip=skip, limit=limit
    )

    earnings_data = [
        {
            "id": e.id,
            "courseId": e.course_id,
            "grossAmount": float(e.gross_amount),
            "instructorShare": float(e.instructor_share),
            "platformShare": float(e.platform_share),
            "currency": e.currency,
            "status": e.status,
            "createdAt": e.created_at,
        }
        for e in earnings
    ]

    return {
        "status": "success",
        "data": earnings_data,
    }
