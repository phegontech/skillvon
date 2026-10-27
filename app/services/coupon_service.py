import random
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.core.logging import my_logger
from app.exceptions.base import (
    BadRequestException,
    NotFoundException,
    UnauthorizedException,
)
from app.core.config import settings
from app.models.user import User
from app.enums.enum import PaymentCurrency, UserRole
from app.models.course import Coupon, Course
from app.schemas.coupon import (
    CouponDTO,
    CouponSalesSummary,
    CouponValidationRequest,
    CouponValidationResponse,
)
from app.services.promo_service import calculate_effective_price, is_global_promo_active

# Get a logger for this file
logger = my_logger(__name__)

ALPHANUMERIC_CHARS = "ABCDEFGHIJKLMNPQRSTUVWXYZ123456789"


def _generate_code(length: int = 7) -> str:
    return "".join(random.choices(ALPHANUMERIC_CHARS, k=length))


async def create_coupon(
    db: AsyncSession, dto: CouponDTO, current_user: User
) -> CouponDTO:
    is_admin = current_user.has_role(UserRole.ADMIN)
    is_instructor = current_user.has_role(UserRole.INSTRUCTOR)

    # 1. Base Role Check
    if not is_admin and not is_instructor:
        raise UnauthorizedException("Only admins or instructors can create coupons.")

    # 2. Discount Percentage Validation
    if not (Decimal("0.00") < dto.discount_percentage <= Decimal("1.00")):
        raise BadRequestException(
            "Discount percentage must be between 0 and 1.0 (100%)."
        )

    # 3. Course Existence Check
    course = await db.get(Course, dto.applicable_course_id)
    if not course:
        raise NotFoundException(f"Course not found with ID: {dto.applicable_course_id}")

    # 4. Ownership Check: Admins pass through; instructors MUST own the course
    if not is_admin and course.instructor_id != current_user.id:
        raise UnauthorizedException(
            "Not authorized to create a coupon for this course."
        )

    # 5. Always Auto-Generate Unique Coupon Code (Ignore dto.code if passed)
    code = None
    for _ in range(50):
        generated_code = _generate_code()
        existing = await db.scalar(select(Coupon).where(Coupon.code == generated_code))
        if not existing:
            code = generated_code
            break

    if not code:
        raise BadRequestException(
            "Failed to generate a unique coupon code. Please try again."
        )

    # 🟢 Generate the target promotion URL with a fallback to https://skillvon.com if empty or null
    frontend_base_url = (settings.FRONTEND_URL or "https://skillvon.com").rstrip("/")
    promotion_url = f"{frontend_base_url}/courses/{course.slug}?coupon={code}"

    # 6. Create and Commit Coupon
    coupon = Coupon(
        code=code,
        discount_percentage=dto.discount_percentage,
        is_active=dto.is_active,
        expiration_date=dto.expiration_date,
        applicable_course_id=dto.applicable_course_id,
        promotion_url=promotion_url,
    )
    db.add(coupon)
    await db.commit()
    await db.refresh(coupon)

    return CouponDTO.model_validate(coupon, from_attributes=True)


async def get_coupon_by_code(db: AsyncSession, code: str) -> CouponDTO:
    coupon = await db.scalar(select(Coupon).where(Coupon.code == code.strip()))
    if not coupon:
        raise NotFoundException(f"Coupon not found with code: {code}")
    return CouponDTO.model_validate(coupon, from_attributes=True)


async def get_all_coupons(
    db: AsyncSession, page: int = 1, size: int = 100
) -> list[CouponDTO]:
    stmt = (
        select(Coupon).order_by(Coupon.id.desc()).offset((page - 1) * size).limit(size)
    )
    res = await db.execute(stmt)
    coupons = res.scalars().all()
    return [CouponDTO.model_validate(c, from_attributes=True) for c in coupons]


async def get_my_coupons(
    db: AsyncSession, current_user: User, page: int = 1, size: int = 100
) -> list[CouponDTO]:
    stmt = (
        select(Coupon)
        .join(Coupon.applicable_course)
        .where(Course.instructor_id == current_user.id)
        .order_by(Coupon.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    res = await db.execute(stmt)
    coupons = res.scalars().all()
    return [CouponDTO.model_validate(c, from_attributes=True) for c in coupons]


async def update_coupon(
    db: AsyncSession, coupon_id: int, dto: CouponDTO, current_user: User
) -> CouponDTO:
    stmt = (
        select(Coupon)
        .options(selectinload(Coupon.applicable_course))
        .where(Coupon.id == coupon_id)
    )
    coupon = (await db.execute(stmt)).scalar_one_or_none()
    if not coupon:
        raise NotFoundException(f"Coupon not found with ID: {coupon_id}")

    is_admin = current_user.has_role(UserRole.ADMIN)
    is_instructor = current_user.has_role(UserRole.INSTRUCTOR)

    if not is_admin and not is_instructor:
        raise UnauthorizedException("You are not authorized to update coupons.")

    if is_instructor and coupon.applicable_course.instructor_id != current_user.id:
        raise UnauthorizedException("You are not authorized to update this coupon.")

    if dto.discount_percentage:
        if not (Decimal("0.00") < dto.discount_percentage <= Decimal("1.00")):
            raise BadRequestException("Discount percentage must be between 0 and 1.0.")
        coupon.discount_percentage = dto.discount_percentage

    if dto.expiration_date:
        coupon.expiration_date = dto.expiration_date

    db.add(coupon)
    await db.commit()
    await db.refresh(coupon)
    return CouponDTO.model_validate(coupon, from_attributes=True)


async def delete_coupon(db: AsyncSession, coupon_id: int, current_user: User) -> None:
    stmt = (
        select(Coupon)
        .options(selectinload(Coupon.applicable_course))
        .where(Coupon.id == coupon_id)
    )
    coupon = (await db.execute(stmt)).scalar_one_or_none()
    if not coupon:
        raise NotFoundException(f"Coupon not found with ID: {coupon_id}")

    is_admin = current_user.has_role(UserRole.ADMIN)
    if not is_admin and coupon.applicable_course.instructor_id != current_user.id:
        raise UnauthorizedException("Not authorized to delete this coupon.")

    await db.delete(coupon)
    await db.commit()


async def toggle_coupon_status(
    db: AsyncSession, coupon_id: int, is_active: bool, current_user: User
) -> None:
    stmt = (
        select(Coupon)
        .options(selectinload(Coupon.applicable_course))
        .where(Coupon.id == coupon_id)
    )
    coupon = (await db.execute(stmt)).scalar_one_or_none()
    if not coupon:
        raise NotFoundException(f"Coupon not found with ID: {coupon_id}")

    is_admin = current_user.has_role(UserRole.ADMIN)
    if not is_admin and coupon.applicable_course.instructor_id != current_user.id:
        raise UnauthorizedException("Not authorized to alter this coupon.")

    coupon.is_active = is_active
    db.add(coupon)
    await db.commit()


async def validate_and_calculate_discount(
    db: AsyncSession, body: CouponValidationRequest
) -> CouponValidationResponse:
    coupon = await db.scalar(
        select(Coupon).where(Coupon.code == body.coupon_code.strip())
    )
    if not coupon:
        raise BadRequestException("Invalid coupon code.")

    if not coupon.is_active:
        raise BadRequestException(f"Coupon '{body.coupon_code}' is inactive.")

    if coupon.expiration_date and coupon.expiration_date < datetime.now(timezone.utc):
        raise BadRequestException(f"Coupon '{body.coupon_code}' has expired.")

    stmt = select(Course).where(Course.id.in_(body.course_ids))
    courses = (await db.execute(stmt)).scalars().all()

    paid_courses = [c for c in courses if not c.is_free]
    if not paid_courses:
        raise BadRequestException("No paid courses found in cart to apply coupon.")

    target = next(
        (c for c in paid_courses if c.id == coupon.applicable_course_id), None
    )
    if not target:
        raise BadRequestException("Coupon is not applicable to any course in cart.")

    # 🟢 Check global promo status and calculate effective prices
    promo_active = await is_global_promo_active(db)

    effective_prices = {}
    for c in paid_courses:
        base_price = c.price or Decimal("0.00")
        promo_price = calculate_effective_price(base_price, promo_active)
        effective_prices[c.id] = promo_price if promo_active else base_price

    # Use effective price of the target course for discount calculation
    target_effective_price = effective_prices[target.id]
    discount = target_effective_price * coupon.discount_percentage
    discounted_target_price = max(Decimal("0.00"), target_effective_price - discount)

    # Sum up total amount using effective prices for all cart items
    total_amount = Decimal("0.00")
    for c in paid_courses:
        if c.id == target.id:
            total_amount += discounted_target_price
        else:
            total_amount += effective_prices[c.id]

    return CouponValidationResponse(
        discounted_amount=total_amount.quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
        message="Coupon applied successfully!",
    )


async def get_coupon_sales_summary(
    db: AsyncSession, page: int = 1, size: int = 100
) -> list[CouponSalesSummary]:
    """Fetches a summary of all platform coupons along with course titles and performance metrics."""
    stmt = (
        select(Coupon, Course)
        .join(Course, Coupon.applicable_course_id == Course.id)
        .order_by(Coupon.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    results = (await db.execute(stmt)).all()

    summaries = []
    for coupon, course in results:
        # Note: total_transactions and revenues can be wired up to your Transaction table aggregates later
        summaries.append(
            CouponSalesSummary(
                code=coupon.code,
                course_title=course.title,
                discount_percentage=coupon.discount_percentage,
                is_active=coupon.is_active,
                expiration_date=coupon.expiration_date,
                total_transactions=0,
                total_revenue=Decimal("0.00"),
                platform_revenue=Decimal("0.00"),
            )
        )
    return summaries
