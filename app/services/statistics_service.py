from decimal import Decimal
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.enums.enum import (
    CompletionStatus,
    CourseStatus,
    EnrollmentStatus,
    EnrollmentType,
    PaymentCurrency,
    PaymentStatus,
    UserRole,
)
from app.models.category import Category
from app.models.course import Course
from app.models.enrollment import Certificate, Enrollment
from app.models.notification import NewsletterSubscriber
from app.models.transaction import Transaction
from app.models.review import Review
from app.schemas.statistics import PlatformStatisticsResponse


async def get_all_time_statistics(db: AsyncSession) -> PlatformStatisticsResponse:
    # 1. Users Aggregation using JSON array containment
    user_stmt = select(
        func.count(User.id)
        .filter(User.roles.contains([UserRole.STUDENT]))
        .label("total_students"),
        func.count(User.id)
        .filter(User.roles.contains([UserRole.INSTRUCTOR]))
        .label("total_instructors"),
        func.count(User.id)
        .filter(User.roles.contains([UserRole.ADMIN]))
        .label("total_admins"),
        func.count(User.is_lifetime_member).label("lifetime_members"),
    )
    user_res = (await db.execute(user_stmt)).one()

    # 2. Transactions Aggregation
    tx_stmt = select(
        func.coalesce(
            func.sum(Transaction.amount).filter(
                Transaction.status == PaymentStatus.SUCCESS),
            0.00,
        ).label("total_revenue"),
        func.count(Transaction.id)
        .filter(Transaction.status == PaymentStatus.SUCCESS)
        .label("total_successful_payments"),
        func.count(Transaction.id)
        .filter(Transaction.status == PaymentStatus.PENDING)
        .label("total_pending_payments"),
        func.count(Transaction.id)
        .filter(Transaction.status == PaymentStatus.FAILED)
        .label("total_failed_payments"),
    )
    tx_res = (await db.execute(tx_stmt)).one()

    # 4. Enrollments Aggregation
    enrollment_stmt = select(
        func.count(Enrollment.id).label("total_overall"),
        func.count(Enrollment.id)
        .filter(Enrollment.enrollment_type == EnrollmentType.PURCHASED)
        .label("total_purchased"),
        func.count(Enrollment.id)
        .filter(Enrollment.enrollment_type == EnrollmentType.LIFETIME)
        .label("total_lifetime"),
        func.count(Enrollment.id)
        .filter(Enrollment.enrollment_type == EnrollmentType.FREE)
        .label("total_free"),
        func.count(Enrollment.id)
        .filter(Enrollment.enrollment_type == EnrollmentType.ADMIN_ADD)
        .label("total_manual"),
        func.count(Enrollment.id)
        .filter(Enrollment.enrollment_status == EnrollmentStatus.ACTIVE)
        .label("total_active"),
        func.count(Enrollment.id)
        .filter(Enrollment.completion_status == CompletionStatus.COMPLETED)
        .label("total_completed"),
        func.count(func.distinct(Enrollment.student_id))
        .filter(Enrollment.completion_status == CompletionStatus.COMPLETED)
        .label("total_students_completed_courses"),
    )
    enrollment_res = (await db.execute(enrollment_stmt)).one()

    # 5. Simple Count Aggregations
    total_certificates = (
        await db.execute(select(func.count(Certificate.id)))
    ).scalar() or 0

    # Total courses strictly filtered by LIVE status
    total_courses = (
        await db.execute(
            select(func.count(Course.id)).where(Course.status == CourseStatus.LIVE)
        )
    ).scalar() or 0

    total_categories = (await db.execute(select(func.count(Category.id)))).scalar() or 0
    total_newsletter_subscribers = (
        await db.execute(
            select(func.count(NewsletterSubscriber.id)).where(
                NewsletterSubscriber.is_active == True
            )
        )
    ).scalar() or 0
    total_reviews = (await db.execute(select(func.count(Review.id)))).scalar() or 0

    return PlatformStatisticsResponse(
        total_students=user_res.total_students,
        total_instructors=user_res.total_instructors,
        total_admins=user_res.total_admins,
        total_revenue=Decimal(str(tx_res.total_revenue)),
        total_successful_payments=tx_res.total_successful_payments,
        total_pending_payments=tx_res.total_pending_payments,
        total_failed_payments=tx_res.total_failed_payments,
        total_lifetime_members=user_res.lifetime_members,
        total_enrollments_overall=enrollment_res.total_overall,
        total_enrollments_by_free=enrollment_res.total_free,
        total_enrollments_by_manual_grant=enrollment_res.total_manual,
        total_enrollments_by_purchased=enrollment_res.total_purchased,
        total_enrollments_by_lifetime=enrollment_res.total_lifetime,
        total_enrollments_active=enrollment_res.total_active,
        total_enrollments_completed=enrollment_res.total_completed,
        total_students_completed_courses=enrollment_res.total_students_completed_courses,
        total_certificates=total_certificates,
        total_courses=total_courses,
        total_categories=total_categories,
        total_newsletter_subscribers=total_newsletter_subscribers,
        total_reviews=total_reviews,
    )
