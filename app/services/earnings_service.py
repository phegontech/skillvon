from decimal import Decimal
from sqlalchemy import extract, select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.earning import InstructorEarning
from app.models.course import Course
from app.models.user import User


async def get_instructor_dashboard_stats(db: AsyncSession, instructor: User) -> dict:
    """Calculates aggregated metrics for instructor analytics dashboard."""
    
    # 1. Total & Pending Earnings breakdown
    earnings_stmt = select(
        func.coalesce(func.sum(InstructorEarning.instructor_share), Decimal("0.00")),
        func.coalesce(func.sum(InstructorEarning.gross_amount), Decimal("0.00")),
    ).where(InstructorEarning.instructor_id == instructor.id)
    
    res = (await db.execute(earnings_stmt)).first()
    total_instructor_earnings = res[0] if res else Decimal("0.00")
    total_gross_sales = res[1] if res else Decimal("0.00")

    # 2. Total active courses taught
    courses_count = await db.scalar(
        select(func.count(Course.id)).where(Course.instructor_id == instructor.id)
    )

    # 3. Total students enrolled across instructor's courses
    total_students = await db.scalar(
        select(func.coalesce(func.sum(Course.total_enrollments), 0)).where(
            Course.instructor_id == instructor.id
        )
    )

    return {
        "totalGrossSales": total_gross_sales,
        "totalInstructorEarnings": total_instructor_earnings,
        "platformFeeRetained": total_gross_sales - total_instructor_earnings,
        "totalCourses": courses_count or 0,
        "totalStudents": total_students or 0,
    }


async def get_instructor_earnings_history(
    db: AsyncSession, 
    instructor: User, 
    year: int | None = None,
    month: int | None = None,
    skip: int = 0, 
    limit: int = 500
) -> list[InstructorEarning]:
    """Retrieves paginated sale earnings ledger for the instructor, with optional year & month filters."""
    stmt = (
        select(InstructorEarning)
        .where(InstructorEarning.instructor_id == instructor.id)
    )

    if year is not None:
        stmt = stmt.where(extract('year', InstructorEarning.created_at) == year)
    
    if month is not None:
        stmt = stmt.where(extract('month', InstructorEarning.created_at) == month)

    stmt = stmt.order_by(InstructorEarning.created_at.desc()).offset(skip).limit(limit)
    
    return (await db.execute(stmt)).scalars().all()