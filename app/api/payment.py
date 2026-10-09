# app/api/payment.py

import hmac
import hashlib
from sqlalchemy.ext.asyncio import AsyncSession

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Request,
    status,
)
from app.api.deps import get_current_user
from app.core.logging import my_logger
from app.db.database import get_db
from app.exceptions.base import BadRequestException, UnauthorizedException
from app.models.user import User
from app.schemas.base import ApiResponse
from app.services.payment_service import (
    verify_payment,
    initiate_lifetime_membership_payment,
)
from app.core.config import settings

router = APIRouter(prefix="/payments", tags=["Payments"])
logger = my_logger(__name__)


@router.post("/lifetime", status_code=status.HTTP_200_OK)
async def checkout_lifetime_membership(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[str]:
    redirect_url = await initiate_lifetime_membership_payment(db=db, user=current_user)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Lifetime membership checkout initialized successfully.",
        data=redirect_url,
    )


@router.get("/callback", status_code=status.HTTP_200_OK)
async def handle_paystack_callback(
    reference: str | None = Query(None),
    trxref: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[bool]:

    logger.info(f"inside payments/callback")
    tx_ref = reference or trxref
    if not tx_ref:
        raise BadRequestException("Missing transaction reference.")

    # Safely delegates to locked verification execution
    is_valid = await verify_payment(db, tx_ref)

    return ApiResponse(
        status=status.HTTP_200_OK,
        message=(
            "Payment verified successfully"
            if is_valid
            else "Payment verification failed"
        ),
        data=is_valid,
    )


@router.post("/webhook", status_code=status.HTTP_200_OK)
async def handle_paystack_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[bool]:
    
    logger.info(f"inside payments/webhook")
    # 1. Read raw body bytes
    body_bytes = await request.body()
    paystack_signature = request.headers.get("x-paystack-signature")

    if not paystack_signature:
        logger.warning("⚠️ Webhook request missing signature header")
        raise UnauthorizedException("Missing signature")

    # 2. Compute HMAC SHA512 signature using raw bytes
    computed_signature = hmac.new(
        settings.PAYSTACK_SECRET_KEY.encode("utf-8"), body_bytes, hashlib.sha512
    ).hexdigest()

    # 3. Verify signature securely
    if not hmac.compare_digest(paystack_signature, computed_signature):
        logger.warning("⚠️ Invalid Paystack webhook signature!")
        raise UnauthorizedException("Invalid signature")

    # 4. Parse JSON payload
    try:
        payload = await request.json()
    except Exception:
        raise BadRequestException("Invalid JSON payload")

    event = payload.get("event")

    # 5. Process charge.success synchronously in request cycle
    if event == "charge.success":
        data = payload.get("data", {})
        tx_ref = data.get("reference")

        if tx_ref:
            logger.info(f"🔔 Webhook received 'charge.success' for ref: {tx_ref}")
            # Executes verification with SELECT ... FOR UPDATE within the open DB transaction
            await verify_payment(db, tx_ref)

    return ApiResponse(
        status=status.HTTP_200_OK, message="Webhook processed successfully", data=True
    )
