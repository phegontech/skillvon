# # app/services/payment_service.py


from decimal import Decimal
from typing import List

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.logging import my_logger
from app.core.config import settings
from app.exceptions.base import BadRequestException, NotFoundException, PaymentException
from app.models.user import User
from app.models.course import Course
from app.enums.enum import (
    CompletionStatus,
    EnrollmentStatus,
    EnrollmentType,
    PaymentCurrency,
    PaymentGateway,
    PaymentStatus,
)
from app.models.transaction import Transaction
from app.models.enrollment import Enrollment
from app.services.email_service import send_email
from app.utils.reference import generate_payment_reference
from app.models.earning import InstructorEarning

logger = my_logger(__name__)


def _map_paystack_status(paystack_status: str | None) -> PaymentStatus:
    if not paystack_status:
        return PaymentStatus.PENDING

    status_str = paystack_status.lower()
    if status_str == "success":
        return PaymentStatus.SUCCESS
    elif status_str == "failed":
        return PaymentStatus.FAILED
    elif status_str == "abandoned":
        return PaymentStatus.ABANDONED
    elif status_str in ["reversed", "cancelled"]:
        return PaymentStatus.CANCELLED
    return PaymentStatus.PENDING


def _normalize_currency(value: str | None) -> str:
    """Normalize a currency code to canonical ISO-4217 form for comparison.

    Handles Paystack ('NGN'), Stripe ('ngn'), stray whitespace (' NGN '),
    and None — so future gateway quirks never break verification.
    """
    return (value or "").strip().upper()


async def initiate_payment(
    db: AsyncSession,
    user: User,
    course_ids: List[int],
    total_amount: Decimal | None = None,
    currency: PaymentCurrency = PaymentCurrency.NGN,
    coupon_code: str | None = None,
) -> str:
    coupon_code = coupon_code.strip() if coupon_code else None

    result = await db.execute(select(Course).where(Course.id.in_(course_ids)))
    courses = result.scalars().all()

    if len(courses) != len(course_ids):
        raise NotFoundException("One or more courses not found.")

    if total_amount is None or total_amount <= Decimal("0.00"):
        total_amount = sum((c.price or Decimal("0.00")) for c in courses)

    tx_ref = generate_payment_reference()
    amount_in_minor_units = int(total_amount * 100)

    payload = {
        "email": user.email,
        "amount": str(amount_in_minor_units),
        "reference": tx_ref,
        "callback_url": settings.PAYSTACK_REDIRECT_URL,
        "currency": currency.value,
        "channels": ["card", "bank", "ussd", "transfer", "opay", "apple_pay", "google_pay", "bank_transfer", "payattitude"],
        "metadata": {
            "user_id": str(user.id),
            "user_email": user.email,
            "course_ids": ",".join(map(str, course_ids)),
            "coupon_code": coupon_code or "",
            "type": "course_purchase",
        },
    }

    headers = {
        "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(
                settings.PAYSTACK_INITIALIZE_URL, json=payload, headers=headers
            )

            if response.status_code != 200:
                logger.error(
                    f"❌ Paystack initialize API returned status {response.status_code}: {response.text}"
                )
                raise PaymentException("Paystack API error during payment setup.")

            res_data = response.json()
        except Exception as e:
            logger.error(f"❌ HTTP error during Paystack initialization: {str(e)}")
            raise PaymentException(
                "An unexpected error occurred during payment initialization."
            )

    if response.status_code == 200 and res_data.get("status"):
        paystack_data = res_data["data"]

        # 1. Create Transaction record (Assign course_id if single purchase)
        transaction = Transaction(
            user_id=user.id,
            course_id=courses[0].id if len(courses) == 1 else None,
            tx_ref=tx_ref,
            amount=total_amount,
            status=PaymentStatus.PENDING,
            currency=currency,
            payment_gateway=PaymentGateway.PAYSTACK,
            coupon_code=coupon_code,
        )
        db.add(transaction)
        await db.flush()  # Flush to populate transaction.id

        # 2. Create pending Enrollments linked to the transaction
        for course in courses:
            # Pro-rate course amount if cart has multiple items
            item_amount = (
                (total_amount / Decimal(len(courses))).quantize(Decimal("0.01"))
                if len(courses) > 1
                else total_amount
            )

            enrollment = Enrollment(
                student_id=user.id,
                course_id=course.id,
                transaction_id=transaction.id,
                amount=item_amount,
                currency=currency,
                enrollment_status=EnrollmentStatus.PENDING,
                completion_status=CompletionStatus.NOT_STARTED,
                progress=0,
                completed_lectures=[],
            )
            db.add(enrollment)

        await db.commit()
        return paystack_data["authorization_url"]

    error_msg = res_data.get("message") if res_data else "Unknown error from Paystack"
    logger.error(f"❌ Failed to initialize Paystack transaction: {error_msg}")
    raise PaymentException(f"Failed to initialize payment: {error_msg}")


async def verify_payment(db: AsyncSession, tx_ref: str) -> bool:
    """Verifies a transaction reference against Paystack and updates statuses.

    Concurrency-safe: Uses SELECT ... FOR UPDATE to prevent race conditions
    between webhooks and browser callbacks processing at the exact same time.
    """
    # 🔒 Acquire a row-level lock on the transaction row
    result = await db.execute(
        select(Transaction).where(Transaction.tx_ref == tx_ref).with_for_update()
    )
    transaction = result.scalar_one_or_none()

    if not transaction:
        logger.error(f"❌ Transaction reference {tx_ref} not found.")
        return False

    # 🟢 IDEMPOTENCY CHECK:
    # If Webhook already completed this while Callback was waiting, short-circuit immediately.
    if transaction.status == PaymentStatus.SUCCESS:
        logger.info(
            f"⚡ Transaction {tx_ref} already processed successfully. Skipping."
        )
        return True

    # If it failed already, no need to re-verify
    if transaction.status in [PaymentStatus.FAILED, PaymentStatus.CANCELLED]:
        return False

    headers = {"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}"}
    verify_endpoint = f"{settings.PAYSTACK_VERIFY_URL}/{tx_ref}"

    async with httpx.AsyncClient() as client:
        try:
            response = await client.get(verify_endpoint, headers=headers)

            if response.status_code != 200:
                logger.error(
                    f"Paystack API error {response.status_code}: {response.text}"
                )
                if transaction.status == PaymentStatus.PENDING:
                    await _update_transaction_and_enrollments(
                        db, tx_ref, PaymentStatus.FAILED, "api_error", None
                    )
                return False

            res_data = response.json()

        except Exception as e:
            logger.error(
                f"HTTP error during Paystack verification for {tx_ref}: {str(e)}"
            )
            if transaction.status == PaymentStatus.PENDING:
                await _update_transaction_and_enrollments(
                    db, tx_ref, PaymentStatus.FAILED, "api_error", None
                )
            return False

    if not res_data.get("status"):
        logger.error(
            f"Paystack verification failed for {tx_ref}: {res_data.get('message')}"
        )
        if transaction.status == PaymentStatus.PENDING:
            await _update_transaction_and_enrollments(
                db,
                tx_ref,
                PaymentStatus.FAILED,
                "unknown",
                (
                    str(res_data.get("data", {}).get("id"))
                    if res_data.get("data")
                    else None
                ),
            )
        return False

    paystack_data = res_data.get("data") or {}

    # Amount verification logic
    raw_amount = paystack_data.get("amount")
    paystack_currency = paystack_data.get("currency")

    if raw_amount is None or paystack_currency is None:
        if transaction.status == PaymentStatus.PENDING:
            await _update_transaction_and_enrollments(
                db,
                tx_ref,
                PaymentStatus.FAILED,
                paystack_data.get("channel"),
                str(paystack_data.get("id")),
            )
        return False

    verified_amount = (Decimal(str(raw_amount)) / Decimal("100")).quantize(
        Decimal("0.01")
    )
    currency_matches = _normalize_currency(
        str(transaction.currency)
    ) == _normalize_currency(paystack_currency)
    amount_matches = transaction.amount == verified_amount

    if not (amount_matches and currency_matches):
        logger.error(f"Amount/currency mismatch for {tx_ref}.")
        await _update_transaction_and_enrollments(
            db,
            tx_ref,
            PaymentStatus.FAILED,
            paystack_data.get("channel"),
            str(paystack_data.get("id")),
        )
        return False

    # Persist status and unlock row on DB commit inside update function
    new_status = _map_paystack_status(paystack_data.get("status"))
    await _update_transaction_and_enrollments(
        db,
        tx_ref,
        new_status,
        paystack_data.get("channel"),
        str(paystack_data.get("id")),
    )

    return new_status == PaymentStatus.SUCCESS


async def _update_transaction_and_enrollments(
    db: AsyncSession,
    tx_ref: str,
    paystack_status: PaymentStatus,
    payment_method: str | None,
    paystack_tx_id: str | None,
) -> None:
    """Updates transaction status, course enrollments, OR lifetime membership status."""
    result = await db.execute(
        select(Transaction)
        .options(
            selectinload(Transaction.user),
            selectinload(Transaction.enrollments).selectinload(Enrollment.course),
            selectinload(Transaction.enrollments).selectinload(Enrollment.student),
        )
        .where(Transaction.tx_ref == tx_ref)
    )
    transaction = result.scalar_one_or_none()

    if not transaction or transaction.status == PaymentStatus.SUCCESS:
        return

    transaction.status = paystack_status
    transaction.payment_method = payment_method
    transaction.transaction_id = paystack_tx_id

    enrollments = transaction.enrollments
    user = transaction.user

    # 🟢 SUCCESSFUL PAYMENT
    if paystack_status == PaymentStatus.SUCCESS:
        # CASE 1: Lifetime Membership Payment (No associated course enrollments)
        if not enrollments and user:
            user.is_lifetime_member = True
            await db.commit()

            try:
                await _send_lifetime_membership_success_email(user, transaction)
            except Exception as e:
                logger.error(f"Failed to send lifetime email for tx {tx_ref}: {str(e)}")

        # CASE 2: Course Purchase Flow
        else:
            for enrollment in enrollments:
                enrollment.enrollment_status = EnrollmentStatus.ACTIVE
                enrollment.enrollment_type = EnrollmentType.PURCHASED

                if enrollment.course:
                    enrollment.course.total_enrollments = (
                        enrollment.course.total_enrollments or 0
                    ) + 1

            # 💰 Record Instructor 70/30 Revenue Split
            await _process_instructor_earnings(db, transaction, enrollments)
            
            await db.commit()

            # Dispatch course purchase emails
            try:
                num_enrollments = len(enrollments)
                await _send_payment_success_email(
                    transaction, enrollments, num_enrollments
                )
                for enrollment in enrollments:
                    if enrollment.student and enrollment.course:
                        await _send_enrollment_success_email(
                            enrollment.student, enrollment.course
                        )
            except Exception as e:
                logger.error(f"Failed to send success emails for {tx_ref}: {str(e)}")

    # 🔴 FAILED / ABANDONED / CANCELLED PAYMENT
    elif paystack_status in [
        PaymentStatus.FAILED,
        PaymentStatus.ABANDONED,
        PaymentStatus.CANCELLED,
    ]:
        if enrollments:
            for enrollment in enrollments:
                if enrollment.enrollment_type != EnrollmentType.LIFETIME:
                    enrollment.enrollment_status = EnrollmentStatus.CANCELLED

        await db.commit()

        if enrollments:
            await _send_payment_failed_email(transaction, enrollments, len(enrollments))


# Notification Helpers
async def _send_payment_success_email(
    transaction: Transaction, enrollments: List[Enrollment], num_enrollments: int
) -> None:
    currency_symbols = {"NGN": "₦", "USD": "$", "EUR": "€"}
    symbol = currency_symbols.get(transaction.currency.value, "")

    courses_data = [
        {"title": e.course.title, "price": str(e.amount)} for e in enrollments
    ]

    template_vars = {
        "studentName": transaction.user.first_name,
        "transactionId": transaction.tx_ref,
        "totalAmount": str(transaction.amount),
        "currencySymbol": symbol,
        "courses": courses_data,
    }

    await send_email(
        recipient=transaction.user.email,
        subject=f"Payment Successful - Receipt #{transaction.tx_ref}",
        template_name="email/payment-success",
        template_variables=template_vars,
    )


async def _send_payment_failed_email(
    transaction: Transaction, enrollments: List[Enrollment], num_enrollments: int
) -> None:
    currency_symbols = {"NGN": "₦", "USD": "$", "EUR": "€"}
    symbol = currency_symbols.get(transaction.currency.value, "")

    courses_data = [
        {"title": e.course.title, "amountExpected": str(transaction.amount)}
        for e in enrollments
    ]

    template_vars = {
        "studentName": transaction.user.first_name,
        "transactionId": transaction.tx_ref,
        "currencySymbol": symbol,
        "courses": courses_data,
        "retryUrl": f"{settings.FRONTEND_URL}/cart",
    }

    await send_email(
        recipient=transaction.user.email,
        subject="Payment Failed for Your Course Enrollment",
        template_name="email/payment-failed",
        template_variables=template_vars,
    )


async def _send_enrollment_success_email(student: User, course: Course) -> None:
    template_vars = {
        "studentName": student.first_name,
        "courseTitle": course.title,
        "courseUrl": f"{settings.FRONTEND_URL}/courses/{course.slug}",
    }

    await send_email(
        recipient=student.email,
        subject=f"You're enrolled in {course.title}",
        template_name="email/enrollment-success",
        template_variables=template_vars,
    )


async def _send_lifetime_membership_success_email(
    user: User, transaction: Transaction
) -> None:
    currency_symbols = {"NGN": "₦", "USD": "$", "EUR": "€"}
    symbol = currency_symbols.get(transaction.currency.value, "₦")

    template_vars = {
        "studentName": user.first_name or "Valued Member",
        "transactionId": transaction.tx_ref,
        "amount": str(transaction.amount),
        "currencySymbol": symbol,
        "dashboardUrl": f"{settings.FRONTEND_URL}/dashboard",
    }

    await send_email(
        recipient=user.email,
        subject="Welcome to Lifetime Access! 🎉",
        template_name="email/lifetime-membership-success",
        template_variables=template_vars,
    )


LIFETIME_MEMBERSHIP_PRICE = Decimal("100000.00")


async def initiate_lifetime_membership_payment(
    db: AsyncSession,
    user: User,
    currency: PaymentCurrency = PaymentCurrency.NGN,
) -> str:
    """Initialize a ₦100,000 lifetime membership payment via Paystack."""
    if user.is_lifetime_member:
        raise BadRequestException("You are already a lifetime member.")

    tx_ref = generate_payment_reference()
    amount_in_minor_units = int(LIFETIME_MEMBERSHIP_PRICE * 100)

    payload = {
        "email": user.email,
        "amount": str(amount_in_minor_units),
        "reference": tx_ref,
        "callback_url": settings.PAYSTACK_REDIRECT_URL,
        "currency": currency.value,
        "metadata": {
            "user_id": str(user.id),
            "user_email": user.email,
            "type": "lifetime_membership",  # Flag to differentiate from course purchases
        },
    }

    headers = {
        "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(
                settings.PAYSTACK_INITIALIZE_URL, json=payload, headers=headers
            )
            if response.status_code != 200:
                logger.error(
                    f"❌ Paystack lifetime initialize failed: {response.status_code} - {response.text}"
                )
                raise PaymentException("Paystack API error during setup.")

            res_data = response.json()
        except Exception as e:
            logger.error(f"❌ Error during lifetime payment init: {str(e)}")
            raise PaymentException(
                "An unexpected error occurred during payment initialization."
            )

    if response.status_code == 200 and res_data.get("status"):
        paystack_data = res_data["data"]

        # Create Transaction record with course_id set to None
        transaction = Transaction(
            user_id=user.id,
            course_id=None,
            tx_ref=tx_ref,
            amount=LIFETIME_MEMBERSHIP_PRICE,
            status=PaymentStatus.PENDING,
            currency=currency,
            is_lifetime_purchase=True,
            payment_gateway=PaymentGateway.PAYSTACK,
        )
        db.add(transaction)
        await db.commit()

        return paystack_data["authorization_url"]

    error_msg = res_data.get("message") if res_data else "Unknown error from Paystack"
    raise PaymentException(f"Failed to initialize payment: {error_msg}")





async def _process_instructor_earnings(
    db: AsyncSession, transaction: Transaction, enrollments: List[Enrollment]
) -> None:
    """Calculates 70% instructor share and 30% platform fee for each purchased course."""
    for enrollment in enrollments:
        if not enrollment.course or not enrollment.course.instructor_id:
            continue

        gross = enrollment.amount
        # Guard against zero-price or free edge cases
        if gross <= Decimal("0.00"):
            continue

        instructor_share = (gross * Decimal("0.70")).quantize(Decimal("0.01"))
        platform_share = gross - instructor_share

        # Check if earning record already exists for idempotency
        existing_earning = await db.scalar(
            select(InstructorEarning).where(
                InstructorEarning.transaction_id == transaction.id,
                InstructorEarning.course_id == enrollment.course.id,
            )
        )

        if not existing_earning:
            earning = InstructorEarning(
                instructor_id=enrollment.course.instructor_id,
                course_id=enrollment.course.id,
                transaction_id=transaction.id,
                gross_amount=gross,
                instructor_share=instructor_share,
                platform_share=platform_share,
                currency=transaction.currency,
                status="AVAILABLE",
            )
            db.add(earning)
            logger.info(
                f"💸 Credited ₦{instructor_share} (70%) to Instructor ID {enrollment.course.instructor_id}"
            )