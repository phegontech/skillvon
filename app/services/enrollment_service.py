# # app/services/enrollment_service.py
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from typing import List, Tuple
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from fastapi import BackgroundTasks
from app.core.config import settings
from app.core.logging import my_logger
from app.exceptions.base import (
    BadRequestException,
    NotFoundException,
    PaymentException,
)
from app.models.user import User
from app.models.cart import Cart
from app.models.course import Coupon, Course, Section
from app.models.enrollment import Enrollment
from app.enums.enum import (
    CompletionStatus,
    EnrollmentStatus,
    EnrollmentType,
    PaymentCurrency,
)
from app.schemas.enrollment import EnrollmentRequest, EnrollmentResponse
from app.services.email_service import send_email
from app.services import payment_service
from app.services.certificate_service import generate_and_save_certificate

# Get a logger for this file
logger = my_logger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _effective_price(course: Course, currency: PaymentCurrency) -> Decimal:
    """Return the course price the user should actually be charged.

    A course is effectively free if either:
      - ``is_free`` is True, or
      - its price is zero/None.

    Raises PaymentException on unsupported currencies so we never silently
    charge in the wrong currency.
    """
    if course.is_free:
        return Decimal("0.00")

    if currency != PaymentCurrency.NGN:
        raise PaymentException(f"Unsupported currency: {currency}")

    return (course.price or Decimal("0.00")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def _build_enrollment(
    user: User,
    course: Course,
    *,
    amount: Decimal,
    currency: PaymentCurrency,
    enrollment_type: EnrollmentType,
    transaction_id: int | None = None,
) -> Enrollment:
    """Construct a fully-formed, ACTIVE enrollment row."""
    return Enrollment(
        student_id=user.id,
        course_id=course.id,
        transaction_id=transaction_id,
        amount=amount,
        currency=currency,
        enrollment_status=EnrollmentStatus.ACTIVE,
        completion_status=CompletionStatus.NOT_STARTED,
        enrollment_type=enrollment_type,
        progress=0,
        completed_lectures=[],
        enrolled_at=datetime.now(timezone.utc),
    )


async def get_enrollment(
    db: AsyncSession, user: User, course_id: int
) -> Enrollment | None:
    """Return the user's enrollment row for a course, if any."""
    res = await db.execute(
        select(Enrollment).where(
            Enrollment.student_id == user.id,
            Enrollment.course_id == course_id,
        )
    )
    return res.scalar_one_or_none()


# ---------------------------------------------------------------------------
# Main entrypoint
# ---------------------------------------------------------------------------


async def enroll_in_course(
    db: AsyncSession,
    user: User,
    course_id: int,
    background_tasks: BackgroundTasks,
    currency: PaymentCurrency = PaymentCurrency.NGN,
) -> str | None:
    """Enroll user into a single course directly.

    - If free, zero-priced, OR user is a lifetime member: Enrolls immediately (ACTIVE) & sends email.
    - If paid & standard user: Returns Paystack auth URL for checkout.
    """
    res = await db.execute(select(Course).where(Course.id == course_id))
    course = res.scalar_one_or_none()
    if not course:
        raise NotFoundException(f"Course not found with ID: {course_id}")

    if await check_enrollment(db, user, course_id):
        raise BadRequestException("You are already enrolled in this course.")

    course_price = course.price or Decimal("0.00")

    # 1. DIRECT ENROLLMENT SCENARIO:
    # Free course, zero price, OR user has lifetime membership
    if course.is_free or course_price <= Decimal("0.00") or user.is_lifetime_member:
        enrollment = Enrollment(
            student_id=user.id,
            course_id=course.id,
            amount=Decimal("0.00"),
            currency=currency,
            enrollment_status=EnrollmentStatus.ACTIVE,
            completion_status=CompletionStatus.NOT_STARTED,
            enrollment_type=EnrollmentType.PURCHASED,  # or custom EnrollmentType if applicable
            progress=0,
            enrolled_at=datetime.now(timezone.utc),
            completed_lectures=[],
        )
        db.add(enrollment)
        course.total_enrollments = (course.total_enrollments or 0) + 1

        await db.commit()

        # Queue enrollment email
        send_enrollment_email(background_tasks, user, course)
        return None

    # 2. STANDARD PAID COURSE SCENARIO (Initialize payment flow)
    auth_url = await payment_service.initiate_payment(
        db=db,
        user=user,
        course_ids=[course.id],
        total_amount=course_price,
        currency=currency,
    )
    return auth_url


async def enroll_from_cart(
    db: AsyncSession,
    user: User,
    body: EnrollmentRequest,
    background_tasks: BackgroundTasks,
) -> str | None:
    """Process a cart checkout.

    Returns:
        - ``str``  : Paystack authorization URL (redirect the user there).
        - ``None`` : nothing to pay (free, lifetime, already owned, or 100% off).

    Rules (in priority order):
        1. Courses already ACTIVE for the user are skipped and removed from cart.
        2. Stale PENDING / CANCELLED rows are deleted so retries are clean.
        3. Lifetime members get every remaining course as ACTIVE / LIFETIME.
        4. Free / zero-priced courses enroll directly as ACTIVE / FREE.
        5. Coupons are strictly validated; 100% off enrolls as ACTIVE / PURCHASED.
        6. Only remaining paid courses (> 0) go to Paystack as PENDING.
    """
    # 1. Fetch the cart with its courses
    cart_res = await db.execute(
        select(Cart).options(selectinload(Cart.courses)).where(Cart.user_id == user.id)
    )
    cart = cart_res.scalar_one_or_none()
    if not cart or not cart.courses:
        raise NotFoundException("No courses in cart to enroll.")

    courses_in_cart: list[Course] = list(cart.courses)

    # 2. Filter: drop already-owned, purge stale rows so retries work.
    courses_to_process: list[Course] = []
    for course in courses_in_cart:
        existing = await get_enrollment(db, user, course.id)

        if existing and existing.enrollment_status == EnrollmentStatus.ACTIVE:
            cart.courses.remove(course)
            continue

        if existing and existing.enrollment_status in (
            EnrollmentStatus.PENDING,
            EnrollmentStatus.CANCELLED,
        ):
            # Clear the stale row so re-creating doesn't hit
            # uq_student_course_enrollment.
            await db.delete(existing)

        courses_to_process.append(course)

    if not courses_to_process:
        await db.commit()
        return None

    # 3. Lifetime members: direct grant, no Paystack, no coupon math.
    if user.is_lifetime_member:
        for course in courses_to_process:
            db.add(
                _build_enrollment(
                    user,
                    course,
                    amount=Decimal("0.00"),
                    currency=body.currency,
                    enrollment_type=EnrollmentType.LIFETIME,
                )
            )
            course.total_enrollments = (course.total_enrollments or 0) + 1
            cart.courses.remove(course)
            send_enrollment_email(background_tasks, user, course)

        await db.commit()
        return None

    # 4. Split into free vs. paid using effective price (not just is_free).
    free_courses: list[Course] = []
    paid_courses: list[Course] = []
    for course in courses_to_process:
        if _effective_price(course, body.currency) <= Decimal("0.00"):
            free_courses.append(course)
        else:
            paid_courses.append(course)

    # 5. Coupon validation & total calculation
    expected_final_amount = sum(
        (_effective_price(c, body.currency) for c in paid_courses),
        Decimal("0.00"),
    )
    applied_coupon: Coupon | None = None

    if body.coupon_code and body.coupon_code.strip():
        code = body.coupon_code.strip()
        coupon_res = await db.execute(select(Coupon).where(Coupon.code == code))
        applied_coupon = coupon_res.scalar_one_or_none()

        if not applied_coupon or not applied_coupon.is_active:
            raise BadRequestException(f"Coupon '{code}' is invalid or inactive.")

        if (
            applied_coupon.expiration_date
            and applied_coupon.expiration_date < datetime.now(timezone.utc)
        ):
            raise BadRequestException(f"Coupon '{code}' has expired.")

        course_to_discount = next(
            (c for c in paid_courses if c.id == applied_coupon.applicable_course_id),
            None,
        )
        if not course_to_discount:
            raise BadRequestException(
                f"Coupon '{code}' is not applicable to any paid items in your cart."
            )

        orig_price = _effective_price(course_to_discount, body.currency)
        discount_amount = orig_price * applied_coupon.discount_percentage
        discounted_price = max(Decimal("0.00"), orig_price - discount_amount)

        expected_final_amount = Decimal("0.00")
        for course in paid_courses:
            if course.id == applied_coupon.applicable_course_id:
                expected_final_amount += discounted_price
            else:
                expected_final_amount += _effective_price(course, body.currency)

    expected_final_amount = expected_final_amount.quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )

    # 6. Free courses -> direct ACTIVE / FREE enrollment.
    for course in free_courses:
        db.add(
            _build_enrollment(
                user,
                course,
                amount=Decimal("0.00"),
                currency=body.currency,
                enrollment_type=EnrollmentType.FREE,
            )
        )
        course.total_enrollments = (course.total_enrollments or 0) + 1
        cart.courses.remove(course)
        send_enrollment_email(background_tasks, user, course)

    # 7. Paid courses
    if paid_courses:
        # 7a. 100% coupon discount -> all paid courses are actually free.
        if expected_final_amount <= Decimal("0.00"):
            for course in paid_courses:
                db.add(
                    _build_enrollment(
                        user,
                        course,
                        amount=Decimal("0.00"),
                        currency=body.currency,
                        enrollment_type=EnrollmentType.PURCHASED,
                    )
                )
                course.total_enrollments = (course.total_enrollments or 0) + 1
                cart.courses.remove(course)
                send_enrollment_email(background_tasks, user, course)

            await db.commit()
            return None

        # 7b. Real payment needed -> clear cart, hand off to Paystack.
        cart.courses.clear()

        paid_course_ids = [c.id for c in paid_courses]
        auth_url = await payment_service.initiate_payment(
            db=db,
            user=user,
            course_ids=paid_course_ids,
            total_amount=expected_final_amount,
            currency=body.currency,
            coupon_code=body.coupon_code,
        )
        await db.commit()
        return auth_url

    # Only free courses were left -> already handled above.
    await db.commit()
    return None


async def get_my_enrollments(
    db: AsyncSession, user: User, page: int = 1, size: int = 100
) -> Tuple[List[EnrollmentResponse], int]:
    offset = (page - 1) * size

    # 1. Fetch active enrollments
    query = (
        select(Enrollment)
        .where(
            Enrollment.student_id == user.id,
            Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
        )
        .order_by(Enrollment.id.desc())
    )

    # 2. Total count
    count_res = await db.execute(select(func.count()).select_from(query.subquery()))
    total_count = count_res.scalar_one()

    # 3. Fetch paginated records
    result = await db.execute(query.offset(offset).limit(size))
    enrollments = result.scalars().all()

    # 4. Check user is lifetime status
    is_lifetime_member = user.is_lifetime_member

    # 5. Transform directly to Pydantic Schemas before returning
    response_data = [
        EnrollmentResponse.model_validate(e).model_copy(
            update={"is_lifetime_member": is_lifetime_member}
        )
        for e in enrollments
    ]

    return response_data, total_count


async def check_enrollment(db: AsyncSession, user: User, course_id: int) -> bool:
    """
    Returns True ONLY IF the user already owns a direct PURCHASED lifetime enrollment.
    Subscription-based enrollments return False so the user can upgrade/purchase lifetime access.
    """
    res = await db.execute(
        select(Enrollment).where(
            Enrollment.student_id == user.id,
            Enrollment.course_id == course_id,
            Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
            Enrollment.enrollment_type == EnrollmentType.PURCHASED,
        )
    )
    return res.scalar_one_or_none() is not None


def send_enrollment_email(
    background_tasks: BackgroundTasks, user: User, course: Course
) -> None:
    logger.info("✅ about to send email out")
    """Helper to queue background enrollment confirmation email for completed free enrollments."""
    background_tasks.add_task(
        send_email,
        recipient=user.email,
        subject=f"Enrollment Confirmation: {course.title}",
        template_name="email/enrollment-success",
        template_variables={
            "studentName": f"{user.first_name}".strip(),
            "courseTitle": course.title,
            "courseUrl": f"{settings.FRONTEND_URL}/courses/{course.id}",
        },
    )


async def get_enrollment_by_id(db: AsyncSession, enrollment_id: int) -> Enrollment:
    res = await db.execute(select(Enrollment).where(Enrollment.id == enrollment_id))
    enrollment = res.scalar_one_or_none()
    if not enrollment:
        raise NotFoundException(f"Enrollment not found with ID: {enrollment_id}")
    return enrollment


async def mark_lecture_complete(
    db: AsyncSession, user: User, course_id: int, lecture_id: int
) -> None:
    enrollment = await get_my_enrollment_by_course(db, user, course_id)

    completed = set(enrollment.completed_lectures or [])
    completed.add(lecture_id)
    enrollment.completed_lectures = list(completed)

    # ✅ Eagerly load sections and lectures to prevent lazy-loading crashes
    course_res = await db.execute(
        select(Course)
        .options(selectinload(Course.sections).selectinload(Section.lectures))
        .where(Course.id == course_id)
    )
    course = course_res.scalar_one()

    total_lectures = sum(len(sec.lectures) for sec in course.sections)

    if total_lectures > 0:
        enrollment.progress = min(100, int((len(completed) / total_lectures) * 100))

    # Auto-complete and generate certificate if 100% complete
    if enrollment.progress >= 100:
        enrollment.completion_status = CompletionStatus.COMPLETED

        # Save completion state first
        await db.commit()

        # ✅ Auto-generate certificate if the course is not free
        if not course.is_free:
            try:
                await generate_and_save_certificate(db, student=user, course=course)
            except Exception as e:
                # Log error or let it complete gracefully so marking the lecture done doesn't fail
                logger(
                    f" ❌ Failed to auto-generate certificate for user {user.id}: {e}"
                )
    else:
        await db.commit()


async def update_course_progress(
    db: AsyncSession, user: User, course_id: int, progress: int
) -> None:
    enrollment = await get_my_enrollment_by_course(db, user, course_id)
    enrollment.progress = progress

    if progress >= 100:
        enrollment.completion_status = CompletionStatus.COMPLETED
    elif progress > 0:
        enrollment.completion_status = CompletionStatus.IN_PROGRESS
    else:
        enrollment.completion_status = CompletionStatus.NOT_STARTED

    await db.commit()

    # ✅ Auto-generate certificate if manual progress update hits 100%
    if progress >= 100:
        course_res = await db.execute(select(Course).where(Course.id == course_id))
        course = course_res.scalar_one_or_none()
        if course and not course.is_free:
            try:
                await generate_and_save_certificate(db, student=user, course=course)
            except Exception as e:
                logger(
                    f" ❌ Failed to auto-generate certificate on progress update: {e}"
                )


async def get_my_enrollment_by_course_api_method(
    db: AsyncSession, user: User, course_id: int
) -> EnrollmentResponse:
    # 1. Fetch active enrollment record
    stmt = select(Enrollment).where(
        Enrollment.student_id == user.id,
        Enrollment.course_id == course_id,
        Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
    )
    res = await db.execute(stmt)
    enrollment = res.scalar_one_or_none()

    if not enrollment:
        raise NotFoundException("Enrollment not found for this course.")

    # 2. Check subscription status if enrollment is subscription-based
    is_lifetime_member = user.is_lifetime_member

    # 3. Hydrate Pydantic schema so `is_accessible` computes correctly
    return EnrollmentResponse.model_validate(enrollment).model_copy(
        update={"is_lifetime_member": is_lifetime_member}
    )


async def get_my_enrollment_by_course(
    db: AsyncSession, user: User, course_id: int
) -> Enrollment:
    res = await db.execute(
        select(Enrollment).where(
            Enrollment.student_id == user.id,
            Enrollment.course_id == course_id,
            Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
        )
    )
    enrollment = res.scalar_one_or_none()
    if not enrollment:
        raise NotFoundException("Enrollment not found for this course.")
    return enrollment


# NOT NEEDED
async def get_enrollment_progress(
    db: AsyncSession, user: User, course_id: int
) -> Enrollment:
    """Retrieves progress data for a student's completed enrollment in a specific course."""
    enrollment = await get_my_enrollment_by_course(db, user, course_id)

    # Update last_accessed_at timestamp upon progress check (optional, matching Spring logic)
    enrollment.last_accessed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    await db.commit()
    await db.refresh(enrollment)

    return enrollment


async def check_course_access(
    db: AsyncSession, student_id: int, course_id: int
) -> bool:
    """Determines if a student has valid access to a course.

    1. Direct PURCHASED & ACTIVE -> True (Lifetime Access).
    2. SUBSCRIPTION -> True if subscription is ACTIVE or PAST_DUE (Grace period).
    """
    # 1. Look up existing enrollment record
    stmt = select(Enrollment).where(
        Enrollment.student_id == student_id,
        Enrollment.course_id == course_id,
    )
    res = await db.execute(stmt)
    enrollment = res.scalar_one_or_none()

    # Case A: User bought the course individually (Lifetime access)
    if (
        enrollment
        and enrollment.enrollment_type == EnrollmentType.PURCHASED
        and enrollment.enrollment_status == EnrollmentStatus.ACTIVE
    ):
        return True

    # Case B: Check for a lifetime membership
    user_check = select(User).where(User.id == student_id)
    is_lifetime_member = user_check.is_lifetime_member

    if is_lifetime_member:
        # Auto-enroll user under is_lifetime_member type if no record exists yet
        if not enrollment:
            enrollment = Enrollment(
                student_id=student_id,
                course_id=course_id,
                enrolled_at=datetime.now(timezone.utc),
                enrollment_type=EnrollmentType.LIFETIME,
                enrollment_status=EnrollmentStatus.ACTIVE,
            )
            db.add(enrollment)
            await db.commit()
            await db.refresh(enrollment)
            logger.info(
                f"Auto-created Lifetime enrollment for student {student_id} on course {course_id}"
            )
        elif enrollment.enrollment_status != EnrollmentStatus.ACTIVE:
            # Re-activate subscription enrollment if previously suspended
            enrollment.enrollment_status = EnrollmentStatus.ACTIVE
            await db.commit()

        return True

    # Case C: No direct purchase and no active/past_due subscription
    return False


# Inside your paystack transaction verifier / webhook handler where enrollments are activated:


async def satisfy_course_enrollment(
    db: AsyncSession,
    user_id: int,
    course_id: int,
    amount: Decimal,
    currency: PaymentCurrency,
    transaction_id: int,
):
    # Check if user already has an active subscription enrollment
    stmt = select(Enrollment).where(
        Enrollment.student_id == user_id,
        Enrollment.course_id == course_id,
        Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
    )
    res = await db.execute(stmt)
    existing_enrollment = res.scalar_one_or_none()

    if existing_enrollment:
        # 🔄 UPGRADE: Convert existing SUBSCRIPTION enrollment to direct PURCHASED lifetime access
        existing_enrollment.enrollment_type = EnrollmentType.PURCHASED
        existing_enrollment.amount = amount
        existing_enrollment.currency = currency
        existing_enrollment.transaction_id = transaction_id
    else:
        # ➕ NEW: Create brand new PURCHASED enrollment
        new_enrollment = Enrollment(
            student_id=user_id,
            course_id=course_id,
            amount=amount,
            currency=currency,
            enrollment_type=EnrollmentType.PURCHASED,
            enrollment_status=EnrollmentStatus.ACTIVE,
            completion_status=CompletionStatus.NOT_STARTED,
            progress=0,
            enrolled_at=datetime.now(timezone.utc),
            completed_lectures=[],
            transaction_id=transaction_id,
        )
        db.add(new_enrollment)

    await db.commit()
