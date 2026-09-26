# app/enums/enum.py
from enum import StrEnum, auto


class AuthProvider(StrEnum):
    GOOGLE = auto()
    EMAIL = auto()
    GITHUB = auto()


class SocialLinkType(StrEnum):
    FACEBOOK = auto()
    INSTAGRAM = auto()
    LINKEDIN = auto()
    X = auto()
    TIKTOK = auto()
    YOUTUBE = auto()
    WEBSITE = auto()
    GITHUB = auto()
    PORTFOLIO = auto()
    BLOG = auto()
    OTHER = auto()


class CourseStatus(StrEnum):
    DRAFT = auto()
    UNDER_REVIEW = auto()
    LIVE = auto()
    CHANGES_REQUESTED = auto()
    REJECTED = auto()
    ARCHIVED = auto()


class ContentType(StrEnum):
    VIDEO = auto()
    TEXT = auto()
    QUIZ = auto()
    ASSIGNMENT = auto()


class ResourceType(StrEnum):
    PDF = auto()
    ZIP = auto()
    DOCUMENT = auto()
    IMAGE = auto()
    EXTERNAL_LINK = auto()
    OTHERS = auto()


class EnrollmentStatus(StrEnum):
    PENDING = auto()  # Payment initiated, awaiting Paystack webhook
    ACTIVE = auto()  # Has access to watch videos
    CANCELLED = auto()  # Refunded or access revoked


class CompletionStatus(StrEnum):
    NOT_STARTED = auto()
    IN_PROGRESS = auto()
    COMPLETED = auto()


class PaymentCurrency(StrEnum):
    NGN = auto()
    USD = auto()


class PaymentStatus(StrEnum):
    PENDING = auto()
    SUCCESS = auto()
    FAILED = auto()
    REFUNDED = auto()
    CANCELLED = auto()
    ABANDONED = auto()


class UserRole(StrEnum):
    ADMIN = auto()
    INSTRUCTOR = auto()
    STUDENT = auto()
    MANAGER = auto()
    AFFILIATE = auto()


class PaymentGateway(StrEnum):
    PAYSTACK = auto()
    STRIPE = auto()
    FLUTTERWAVE = auto()


class NotificationType(StrEnum):
    EMAIL = auto()
    SMS = auto()
    WHATSAPP = auto()


class EnrollmentType(StrEnum):
    PURCHASED = auto()  # One-time individual course payment
    LIFETIME = auto()  # Enrolled automatically via Lifetime Access Pass
    FREE = auto()  # Free course enrollment (no payment required)
    ADMIN_ADD = auto()  # Manually granted access by Admin


class PaystackCurrency(StrEnum):
    NGN = auto()  # Nigerian Naira (Nigeria)
    USD = auto()  # US Dollar (Supported for Nigeria & Kenya merchants)
    GHS = auto()  # Ghanaian Cedi (Ghana)
    KES = auto()  # Kenyan Shilling (Kenya)
    ZAR = auto()  # South African Rand (South Africa)
    XOF = auto()  # West African CFA Franc (Côte d'Ivoire)
