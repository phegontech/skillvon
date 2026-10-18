# app/services/payout_service.py
from decimal import Decimal
from datetime import datetime, timezone
from dateutil.relativedelta import relativedelta
from sqlalchemy import extract, select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.enums.enum import UserRole
from app.models.earning import InstructorEarning
from app.models.payout import InstructorPayout
from app.models.user import User
from app.exceptions.base import BadRequestException, NotFoundException
from app.schemas.payout import InstructorManualPayoutRequest
from app.services.email_service import send_email

MINIMUM_PAYOUT_AMOUNT = Decimal("10000.00")


async def process_monthly_payouts_for_all_instructors(db: AsyncSession) -> dict:
    """
    Processes payouts for the previous month. If earnings are below ₦10,000,
    they automatically roll over to the next month's balance, and a notification email is sent.
    """
    now = datetime.now(timezone.utc)
    target_date = now - relativedelta(months=1)
    target_year = target_date.year
    target_month = target_date.month

    instructors_stmt = select(InstructorEarning.instructor_id).distinct()
    instructor_ids = (await db.execute(instructors_stmt)).scalars().all()

    processed_count = 0
    rolled_over_count = 0
    total_disbursed = Decimal("0.00")

    for inst_id in instructor_ids:
        # Check if already paid out for this target month
        existing_payout = await db.scalar(
            select(InstructorPayout).where(
                InstructorPayout.instructor_id == inst_id,
                InstructorPayout.year == target_year,
                InstructorPayout.month == target_month,
                InstructorPayout.status == "PAID",
            )
        )
        if existing_payout:
            continue

        # Calculate exact single-month share
        month_sum_stmt = select(
            func.coalesce(func.sum(InstructorEarning.instructor_share), Decimal("0.00"))
        ).where(
            InstructorEarning.instructor_id == inst_id,
            extract("year", InstructorEarning.created_at) == target_year,
            extract("month", InstructorEarning.created_at) == target_month,
        )
        month_share = await db.scalar(month_sum_stmt) or Decimal("0.00")

        if month_share < MINIMUM_PAYOUT_AMOUNT:
            rolled_over_count += 1

            # Notify instructor about rollover
            instructor = await db.get(User, inst_id)
            if instructor:
                await send_email(
                    recipient=instructor.email,
                    subject=f"Payout Rollover Notice - {target_month}/{target_year}",
                    body=(
                        f"Hello {instructor.first_name},\n\n"
                        f"Your earnings of ₦{month_share:,.2f} for {target_month}/{target_year} "
                        f"were below the ₦10,000 minimum threshold. "
                        f"They have been successfully rolled over to your next month's cumulative balance.\n\n"
                        f"Best regards,\nSkillvon Team"
                    ),
                    db=db,
                    user_id=instructor.id,
                )
            continue

        # Execute payout if threshold is met
        if existing_payout:
            existing_payout.amount = month_share
            existing_payout.status = "PAID"
            existing_payout.paid_at = now
            payout_record = existing_payout
        else:
            payout_record = InstructorPayout(
                instructor_id=inst_id,
                year=target_year,
                month=target_month,
                amount=month_share,
                status="PAID",
                paid_at=now,
            )
            db.add(payout_record)

        total_disbursed += month_share
        processed_count += 1

    await db.commit()
    return {
        "targetYear": target_year,
        "targetMonth": target_month,
        "instructorsPaid": processed_count,
        "instructorsRolledOver": rolled_over_count,
        "totalDisbursed": float(total_disbursed),
    }


async def get_instructor_monthly_payout_tracker(
    db: AsyncSession, instructor: User
) -> list[dict]:
    """
    Returns monthly breakdown with dynamic status handling rollovers.
    """
    earnings_query = (
        select(
            extract("year", InstructorEarning.created_at).label("year"),
            extract("month", InstructorEarning.created_at).label("month"),
            func.sum(InstructorEarning.instructor_share).label("total_earnings"),
            func.count(InstructorEarning.id).label("sales_count"),
        )
        .where(InstructorEarning.instructor_id == instructor.id)
        .group_by("year", "month")
        .order_by(
            extract("year", InstructorEarning.created_at).desc(),
            extract("month", InstructorEarning.created_at).desc(),
        )
    )

    results = (await db.execute(earnings_query)).all()

    tracker_data = []
    for row in results:
        yr = int(row.year)
        mo = int(row.month)
        earnings_amount = Decimal(str(row.total_earnings or "0.00"))

        payout_record = await db.scalar(
            select(InstructorPayout).where(
                InstructorPayout.instructor_id == instructor.id,
                InstructorPayout.year == yr,
                InstructorPayout.month == mo,
            )
        )

        is_paid = bool(payout_record and payout_record.status == "PAID")
        meets_minimum = earnings_amount >= MINIMUM_PAYOUT_AMOUNT

        if is_paid:
            status_label = "PAID"
        elif meets_minimum:
            status_label = "PENDING_PAYOUT"
        else:
            status_label = "ROLLED_OVER"

        tracker_data.append(
            {
                "year": yr,
                "month": mo,
                "totalEarnings": float(earnings_amount),
                "salesCount": row.sales_count,
                "isPaidOut": is_paid,
                "paidAt": payout_record.paid_at if payout_record else None,
                "minimumPayoutRequired": float(MINIMUM_PAYOUT_AMOUNT),
                "meetsMinimumThreshold": meets_minimum,
                "status": status_label,
            }
        )

    return tracker_data


async def pay_specific_instructor_monthly(
    db: AsyncSession, payload: InstructorManualPayoutRequest
) -> InstructorPayout:
    """
    Admin utility: Manually pays an instructor for a specific month/year using instructor_id.
    """
    instructor = await db.get(User, payload.instructor_id)
    if not instructor:
        raise NotFoundException(
            f"Instructor with ID {payload.instructor_id} not found."
        )

    if UserRole.INSTRUCTOR not in instructor.roles:
        raise BadRequestException(
            "The specified user is not registered as an instructor."
        )

    existing_payout = await db.scalar(
        select(InstructorPayout).where(
            InstructorPayout.instructor_id == instructor.id,
            InstructorPayout.year == payload.year,
            InstructorPayout.month == payload.month,
        )
    )
    if existing_payout and existing_payout.status == "PAID":
        raise BadRequestException(
            f"Payout for {payload.month}/{payload.year} has already been marked as PAID."
        )

    sum_stmt = select(
        func.coalesce(func.sum(InstructorEarning.instructor_share), Decimal("0.00"))
    ).where(
        InstructorEarning.instructor_id == instructor.id,
        extract("year", InstructorEarning.created_at) == payload.year,
        extract("month", InstructorEarning.created_at) == payload.month,
    )
    accumulated_earnings = await db.scalar(sum_stmt) or Decimal("0.00")

    if payload.amount != accumulated_earnings:
        raise BadRequestException(
            f"Requested amount (₦{payload.amount:,.2f}) does not match accumulated earnings "
            f"for {payload.month}/{payload.year} (₦{accumulated_earnings:,.2f})."
        )

    now = datetime.now(timezone.utc)

    if existing_payout:
        existing_payout.amount = payload.amount
        existing_payout.status = "PAID"
        existing_payout.paid_at = now
        payout_record = existing_payout
    else:
        payout_record = InstructorPayout(
            instructor_id=instructor.id,
            year=payload.year,
            month=payload.month,
            amount=payload.amount,
            status="PAID",
            paid_at=now,
        )
        db.add(payout_record)

    await db.commit()
    await db.refresh(payout_record)
    return payout_record


async def get_admin_instructors_monthly_report(
    db: AsyncSession, year: int, month: int
) -> list[dict]:
    """
    Admin utility: Returns all instructors along with their accumulated earnings
    and payout status for a specific year and month.
    """
    # 1. Fetch all users who have the INSTRUCTOR role using JSON .contains()
    instructor_role_value = (
        UserRole.INSTRUCTOR.value
        if hasattr(UserRole.INSTRUCTOR, "value")
        else str(UserRole.INSTRUCTOR)
    )
    instructors_stmt = (
        select(User)
        .where(User.roles.contains([instructor_role_value]))
        .order_by(User.id.desc())
    )
    instructors = (await db.execute(instructors_stmt)).scalars().all()

    report_data = []

    for inst in instructors:
        # 2. Calculate total earnings for this specific instructor for the given year & month
        earnings_sum_stmt = select(
            func.coalesce(
                func.sum(InstructorEarning.instructor_share), Decimal("0.00")
            ),
            func.count(InstructorEarning.id),
        ).where(
            InstructorEarning.instructor_id == inst.id,
            extract("year", InstructorEarning.created_at) == year,
            extract("month", InstructorEarning.created_at) == month,
        )
        earnings_res = (await db.execute(earnings_sum_stmt)).first()
        total_earnings = earnings_sum_stmt_val = (
            earnings_res[0] if earnings_res else Decimal("0.00")
        )
        sales_count = earnings_res[1] if earnings_res else 0

        # 3. Check payout status record for this year and month
        payout_record = await db.scalar(
            select(InstructorPayout).where(
                InstructorPayout.instructor_id == inst.id,
                InstructorPayout.year == year,
                InstructorPayout.month == month,
            )
        )

        is_paid = bool(payout_record and payout_record.status == "PAID")
        meets_minimum = total_earnings >= MINIMUM_PAYOUT_AMOUNT

        if is_paid:
            status_label = "PAID"
        elif meets_minimum:
            status_label = "PENDING_PAYOUT"
        else:
            status_label = "ROLLED_OVER"

        report_data.append(
            {
                "instructorId": inst.id,
                "firstName": inst.first_name,
                "lastName": inst.last_name,
                "email": inst.email,
                "bankName": inst.bank_name,
                "accountNumber": inst.account_number,
                "accountName": inst.account_name,
                "year": year,
                "month": month,
                "totalEarnings": float(total_earnings),
                "salesCount": sales_count,
                "isPaidOut": is_paid,
                "paidAt": payout_record.paid_at if payout_record else None,
                "meetsMinimumThreshold": meets_minimum,
                "status": status_label,
            }
        )

    return report_data
