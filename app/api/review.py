# app/api/review.py
from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.database import get_db
from app.models.user import User
from app.schemas.base import ApiResponse
from app.schemas.review import ReviewCreateRequest, ReviewDTO
from app.services import review_service

router = APIRouter(prefix="/reviews", tags=["Reviews"])


@router.post("", status_code=status.HTTP_200_OK)
async def create_review(
    payload: ReviewCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[ReviewDTO]:
    review_dto = await review_service.create_or_update_review(db, current_user, payload)
    return ApiResponse[ReviewDTO](
        status=status.HTTP_200_OK,
        message="Review processed successfully",
        data=review_dto,
    )


@router.get("/course/{course_id}", status_code=status.HTTP_200_OK)
async def get_reviews_for_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[List[ReviewDTO]]:
    reviews = await review_service.get_reviews_for_course(db, course_id)
    return ApiResponse[List[ReviewDTO]](
        status=status.HTTP_200_OK,
        message="Reviews retrieved successfully",
        data=reviews,
    )


@router.get("/course/average-rating/{course_id}", status_code=status.HTTP_200_OK)
async def get_average_rating_for_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[float]:
    avg_rating = await review_service.get_average_rating_for_course(db, course_id)
    return ApiResponse[float](
        status=status.HTTP_200_OK,
        message="Average rating retrieved successfully",
        data=avg_rating,
    )


@router.get("/course/check/{course_id}", status_code=status.HTTP_200_OK)
async def check_if_i_have_reviewed_this_course(
    course_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ApiResponse[bool]:
    has_reviewed = await review_service.check_if_user_reviewed_course(
        db, current_user, course_id
    )
    return ApiResponse[bool](
        status=status.HTTP_200_OK,
        message=(
            "User has reviewed this course."
            if has_reviewed
            else "User has not reviewed this course."
        ),
        data=has_reviewed,
    )
