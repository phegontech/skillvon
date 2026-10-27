# app/services/cart_service.py

from decimal import Decimal
from app.core.logging import my_logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.exceptions.base import BadRequestException, NotFoundException
from app.models.user import User
from app.enums.enum import EnrollmentStatus
from app.models.cart import Cart
from app.models.course import Course
from app.schemas.cart import CartItemResponse, CartResponse
from app.models.enrollment import Enrollment
from app.services.promo_service import calculate_effective_price, is_global_promo_active

logger = my_logger(__name__)


async def _get_or_create_user_cart(db: AsyncSession, user_id: int) -> Cart:
    """Helper to fetch or instantiate a user's cart."""
    result = await db.execute(select(Cart).where(Cart.user_id == user_id))
    cart = result.scalar_one_or_none()

    if not cart:
        cart = Cart(user_id=user_id)
        db.add(cart)
        await db.commit()
        await db.refresh(cart)

    return cart


async def add_course_to_cart(
    db: AsyncSession, current_user: User, course_id: int
) -> None:
    # 1. Verify course exists
    result = await db.execute(select(Course).where(Course.id == course_id))
    course = result.scalar_one_or_none()
    if not course:
        raise NotFoundException(f"Course not found with ID: {course_id}")

    # 2. Check if user is already enrolled
    enrollment_check = await db.execute(
        select(Enrollment).where(
            Enrollment.student_id == current_user.id,
            Enrollment.course_id == course_id,
            Enrollment.enrollment_status == EnrollmentStatus.ACTIVE,
        )
    )
    if enrollment_check.scalar_one_or_none():
        raise BadRequestException("You are already enrolled in this course.")

    # 3. Retrieve cart and append if not present
    cart = await _get_or_create_user_cart(db, current_user.id)

    if course not in cart.courses:
        cart.courses.append(course)
        await db.commit()


async def remove_course_from_cart(
    db: AsyncSession, current_user: User, course_id: int
) -> None:
    # Verify course exists
    result = await db.execute(select(Course).where(Course.id == course_id))
    course = result.scalar_one_or_none()
    if not course:
        raise NotFoundException(f"Course not found with ID: {course_id}")

    cart = await _get_or_create_user_cart(db, current_user.id)

    if course in cart.courses:
        cart.courses.remove(course)
        await db.commit()


# async def get_shopping_cart(db: AsyncSession, current_user: User) -> CartResponse:
#     cart = await _get_or_create_user_cart(db, current_user.id)

#     # Map items and calculate total amount
#     cart_items = [
#         CartItemResponse(
#             id=course.id,
#             title=course.title,
#             slug=course.slug,
#             price=course.price,
#             cover_image_url=course.cover_image_url,
#             is_free=course.is_free
#         )
#         for course in cart.courses
#     ]


#     total_amount = (
#         sum(item.price for item in cart_items) if cart_items else Decimal("0.00")
#     )

#     return CartResponse(
#         id=cart.id,
#         user_id=cart.user_id,
#         courses=cart_items,
#         total_amount=total_amount,
#         updated_at=cart.updated_at
#     )


async def get_shopping_cart(db: AsyncSession, current_user: User) -> CartResponse:
    cart = await _get_or_create_user_cart(db, current_user.id)

    # 🟢 Fetch global promo status
    promo_active = await is_global_promo_active(db)

    cart_items = []
    total_amount = Decimal("0.00")

    for course in cart.courses:
        base_price = course.price or Decimal("0.00")
        promo_price = calculate_effective_price(base_price, promo_active)

        # Use promo price if active, otherwise base price
        effective_item_price = promo_price if promo_active else base_price
        if course.is_free:
            effective_item_price = Decimal("0.00")

        total_amount += effective_item_price

        cart_items.append(
            CartItemResponse(
                id=course.id,
                title=course.title,
                slug=course.slug,
                price=base_price,  # Original price
                promo_price=promo_price,  # Slashed promo price
                is_promo_active=promo_active,  # Promo flag
                cover_image_url=course.cover_image_url,
                is_free=course.is_free,
            )
        )

    return CartResponse(
        id=cart.id,
        user_id=cart.user_id,
        courses=cart_items,
        total_amount=total_amount.quantize(Decimal("0.01")),
        updated_at=cart.updated_at,
    )


async def clear_shopping_cart(db: AsyncSession, current_user: User) -> None:
    result = await db.execute(select(Cart).where(Cart.user_id == current_user.id))
    cart = result.scalar_one_or_none()

    if cart and cart.courses:
        cart.courses.clear()
        await db.commit()
