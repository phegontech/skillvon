# app/cron/scheduler.py
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from datetime import datetime, timezone
from app.db.database import AsyncSessionLocal
from app.services.promo_service import (
    set_global_promo_status,
    is_manual_override_active,
)
from app.core.logging import my_logger

logger = my_logger(__name__)
scheduler = AsyncIOScheduler()


async def check_and_apply_automatic_promos():
    """
    Cron job running daily at midnight UTC:
    - Steps back if an active manual override is currently persisting.
    - Otherwise, applies regular scheduled calendar promotions.
    """
    async with AsyncSessionLocal() as db:
        # Check if an admin has manually overridden the promo state
        if await is_manual_override_active(db):
            logger.info("⏳ Cron skipped: Active manual promo override is persisting.")
            return

        now = datetime.now(timezone.utc)

        # Thursday (3) through Sunday (6)
        is_thursday_to_sunday = now.weekday() >= 3

        # Month-end (27th onwards) through the early days of the new month (1st to 3rd)
        is_month_transition = (now.day >= 27) or (now.day <= 3)

        should_be_active = is_thursday_to_sunday or is_month_transition
        await set_global_promo_status(db, should_be_active, manual=False)
        logger.info(
            f"🔄 Auto-cron executed: Global promo sales set to {should_be_active}"
        )


def init_scheduler():
    if not scheduler.running:
        scheduler.add_job(check_and_apply_automatic_promos, "cron", hour=0, minute=0)
        scheduler.start()
        logger.info("⏱️ Background promotional cron scheduler started successfully.")
