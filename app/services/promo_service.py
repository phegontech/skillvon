from decimal import Decimal
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.setting import AppSetting
from datetime import datetime, timezone, timedelta

PROMO_SETTING_KEY = "global_promo_active"
PROMO_EXPIRES_KEY = "global_promo_expires_at"
PROMO_MANUAL_FLAG_KEY = "global_promo_is_manual"


async def is_global_promo_active(db: AsyncSession) -> bool:
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == PROMO_SETTING_KEY)
    )
    setting = result.scalar_one_or_none()

    if setting and setting.value.lower() == "true":
        expires_at = await get_promo_end_time(db)
        if expires_at and datetime.now(timezone.utc) > expires_at:
            await set_global_promo_status(db, False, manual=False)
            return False
        return True
    return False


async def set_global_promo_status(
    db: AsyncSession, active: bool, manual: bool = False
) -> None:
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == PROMO_SETTING_KEY)
    )
    setting = result.scalar_one_or_none()

    if setting:
        setting.value = "true" if active else "false"
    else:
        setting = AppSetting(key=PROMO_SETTING_KEY, value="true" if active else "false")
        db.add(setting)

    manual_res = await db.execute(
        select(AppSetting).where(AppSetting.key == PROMO_MANUAL_FLAG_KEY)
    )
    manual_setting = manual_res.scalar_one_or_none()

    if manual_setting:
        manual_setting.value = "true" if manual else "false"
    else:
        db.add(
            AppSetting(key=PROMO_MANUAL_FLAG_KEY, value="true" if manual else "false")
        )

    expires_result = await db.execute(
        select(AppSetting).where(AppSetting.key == PROMO_EXPIRES_KEY)
    )
    expires_setting = expires_result.scalar_one_or_none()

    if active:
        hours_to_add = 72 if manual else get_cron_window_remaining_hours()
        expiry_time = (
            datetime.now(timezone.utc) + timedelta(hours=hours_to_add)
        ).isoformat()

        if expires_setting:
            expires_setting.value = expiry_time
        else:
            db.add(AppSetting(key=PROMO_EXPIRES_KEY, value=expiry_time))
    else:
        if expires_setting:
            expires_setting.value = ""
        if manual_setting:
            manual_setting.value = "false"

    await db.commit()


async def is_manual_override_active(db: AsyncSession) -> bool:
    manual_res = await db.execute(
        select(AppSetting).where(AppSetting.key == PROMO_MANUAL_FLAG_KEY)
    )
    manual_setting = manual_res.scalar_one_or_none()

    if manual_setting and manual_setting.value.lower() == "true":
        expires_at = await get_promo_end_time(db)
        if expires_at and datetime.now(timezone.utc) <= expires_at:
            return True
    return False


def get_cron_window_remaining_hours() -> int:
    now = datetime.now(timezone.utc)
    ends_at = get_promo_end_time_schedule()
    delta = ends_at - now
    return max(24, int(delta.total_seconds() // 3600))


def get_promo_end_time_schedule() -> datetime:
    now = datetime.now(timezone.utc)
    if now.day >= 27 or now.day <= 3:
        if now.day >= 27:
            if now.month == 12:
                return datetime(now.year + 1, 1, 3, 23, 59, 59, tzinfo=timezone.utc)
            else:
                return datetime(
                    now.year, now.month + 1, 3, 23, 59, 59, tzinfo=timezone.utc
                )
        else:
            return datetime(now.year, now.month, 3, 23, 59, 59, tzinfo=timezone.utc)
    else:
        days_until_sunday = (6 - now.weekday()) % 7
        sunday = now + timedelta(days=days_until_sunday)
        return datetime(
            sunday.year, sunday.month, sunday.day, 23, 59, 59, tzinfo=timezone.utc
        )


async def get_promo_end_time(db: AsyncSession) -> datetime | None:
    result = await db.execute(
        select(AppSetting).where(AppSetting.key == PROMO_EXPIRES_KEY)
    )
    setting = result.scalar_one_or_none()
    if setting and setting.value:
        try:
            return datetime.fromisoformat(setting.value)
        except ValueError:
            return None
    return get_promo_end_time_schedule()


def calculate_effective_price(original_price: Decimal, promo_active: bool) -> Decimal:
    """
    Fully deterministic promotional pricing algorithm:
    - If promo is inactive, or original price <= 3000, returns original price.
    - Promotional price stays strictly between 3,000 and 7,500.
    - Has no decimals and is always a multiple of 100.
    - Completely consistent across multiple calls and services for the same original price.
    """
    if not promo_active or original_price <= Decimal("3000.00"):
        return original_price.quantize(Decimal("1"))

    min_promo = Decimal("3000.00")
    max_promo = Decimal("7500.00")

    # Consistent scaling discount based on price brackets
    if original_price <= Decimal("10000.00"):
        discounted = original_price * Decimal("0.70")
    elif original_price <= Decimal("25000.00"):
        discounted = original_price * Decimal("0.55")
    else:
        discounted = original_price * Decimal("0.40")

    # Clamp between 3000 and 7500
    clamped_price = max(min_promo, min(discounted, max_promo))

    # Round cleanly to the nearest multiple of 100 with zero decimals
    multiplier = Decimal("100.00")
    rounded_price = (clamped_price / multiplier).quantize(Decimal("1")) * multiplier

    return max(min_promo, min(rounded_price, original_price)).quantize(Decimal("1"))
