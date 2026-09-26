from decimal import Decimal

from app.schemas.base import CamelBaseModel


class PlatformStatisticsResponse(CamelBaseModel):
    # User Breakdown
    total_students: int
    total_instructors: int
    total_admins: int

    # Financials (Separated by Currency)
    total_revenue: Decimal
    total_successful_payments: int
    total_failed_payments: int
    total_pending_payments: int

    # Enrollments Breakdown
    total_enrollments_overall: int
    total_enrollments_by_free: int
    total_enrollments_by_purchased: int
    total_enrollments_by_lifetime: int
    total_enrollments_by_manual_grant:int
    total_enrollments_active: int
    total_enrollments_completed: int

    # Engagement & Content Metrics
    total_students_completed_courses: int
    total_certificates: int
    total_courses: int
    total_categories: int
    total_newsletter_subscribers: int
    total_reviews: int
