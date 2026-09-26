# app/api/cart.py

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.database import get_db
from app.models.user import User
from app.schemas.base import ApiResponse
from app.schemas.cart import CartResponse
from app.services import cart_service

router = APIRouter(prefix="/cart", tags=["Cart Management"])


@router.post("/add/{course_id}", status_code=status.HTTP_200_OK)
async def add_course_to_cart(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    """
    Adds a course to the current user's shopping cart.
    """
    await cart_service.add_course_to_cart(db, current_user, course_id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Course added to cart successfully",
        data=None,
    )


@router.delete("/remove/{course_id}", status_code=status.HTTP_200_OK)
async def remove_course_from_cart(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    """
    Removes a course from the current user's shopping cart.
    """
    await cart_service.remove_course_from_cart(db, current_user, course_id)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Course removed from cart successfully",
        data=None,
    )


@router.get("", status_code=status.HTTP_200_OK)
async def get_shopping_cart(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[CartResponse]:
    """
    Retrieves the current user's shopping cart with itemized courses and total price.
    """
    cart_data = await cart_service.get_shopping_cart(db, current_user)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Shopping cart retrieved successfully",
        data=cart_data,
    )


@router.delete("/clear", status_code=status.HTTP_200_OK)
async def clear_shopping_cart(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[None]:
    """
    Clears all courses from the current user's shopping cart.
    """
    await cart_service.clear_shopping_cart(db, current_user)
    return ApiResponse(
        status=status.HTTP_200_OK,
        message="Shopping cart cleared successfully",
        data=None,
    )
