# app/models/__init__.py
from app.models.base import Base
from app.models.cart import Cart
from app.models.category import Category
from app.models.course import (
    Coupon,
    Course,
    Lecture,
    Link,
    Resource,
    Section,
    cart_courses,
    course_categories,
)
from app.models.enrollment import Certificate, Enrollment
from app.models.notification import Notification, NewsletterSubscriber
from app.models.review import Review
from app.models.transaction import Transaction
from app.models.user import PasswordResetCode, User, UserSocialLink
from app.models.earning import InstructorEarning
from app.models.instructor_onboarding import InstructorOnboardingApplication
from app.models.payout import InstructorPayout
from app.models.setting import AppSetting

__all__ = [
    # Base declarative class
    "Base",
    # User-related models
    "User",
    "UserSocialLink",
    "PasswordResetCode",
    # Course-related models & association tables
    "Course",
    "Section",
    "Lecture",
    "Resource",
    "Link",
    "Coupon",
    "cart_courses",
    "course_categories",
    # Category model
    "Category",
    # Cart model
    "Cart",
    # Enrollment & Certificate models
    "Enrollment",
    "Certificate",
    # Transaction model
    "Transaction",
    # Review model
    "Review",
    # Notification & Newsletter models
    "Notification",
    "NewsletterSubscriber",
    "InstructorEarning",
    "InstructorOnboardingApplication",
    "InstructorPayout",
    "AppSetting",
]
