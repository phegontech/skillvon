# app/services/review_service.py
from typing import List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from app.exceptions.base import BadRequestException, NotFoundException
from app.models.user import User
from app.models.course import Course
from app.models.enrollment import Enrollment
from app.models.review import Review
from app.schemas.review import RatingSummaryResponse, ReviewCreateRequest, ReviewDTO


async def get_course_rating_summary(
    db: AsyncSession, course_id: int
) -> RatingSummaryResponse:
    """Calculates average rating and review count for a course."""
    # Verify course exists
    course_exists = await db.scalar(
        select(func.count()).select_from(Course).where(Course.id == course_id)
    )
    if not course_exists:
        raise NotFoundException(f"Course not found with id: {course_id}")

    # Aggregate average rating and total review count
    stmt = select(
        func.avg(Review.rating).label("avg_rating"),
        func.count(Review.id).label("total_reviews"),
    ).where(Review.course_id == course_id)

    result = await db.execute(stmt)
    row = result.one()

    raw_avg = row.avg_rating or 0.0
    total_reviews = row.total_reviews or 0

    # Round to 1 decimal place (e.g., 4.5)
    rounded_avg = round(float(raw_avg), 1)

    return RatingSummaryResponse(
        average_rating=rounded_avg,
        total_reviews=total_reviews,
        course_id=course_id,
    )


async def create_or_update_review(
    db: AsyncSession, current_user: User, payload: ReviewCreateRequest
) -> ReviewDTO:
    """Creates a new review or updates an existing review for a course."""
    # 1. Fetch course
    course = await db.get(Course, payload.course_id)
    if not course:
        raise NotFoundException(f"Course not found with id: {payload.course_id}")

    # 2. Fetch enrollment
    enrollment = await db.get(Enrollment, payload.enrollment_id)
    if not enrollment:
        raise NotFoundException(
            f"Enrollment not found with id: {payload.enrollment_id}"
        )

    # 3. Validate ownership & alignment
    if enrollment.student_id != current_user.id:
        raise BadRequestException("Enrollment does not belong to the current user.")

    if enrollment.course_id != course.id:
        raise BadRequestException("Enrollment is not for the specified course.")

    # 4. Check for existing review (user_id + course_id)
    stmt = (
        select(Review)
        .options(selectinload(Review.user))
        .where(Review.user_id == current_user.id, Review.course_id == course.id)
    )
    res = await db.execute(stmt)
    review = res.scalar_one_or_none()

    if review:
        # Update existing review
        review.rating = payload.rating
        review.comment = payload.comment
    else:
        # Create new review
        review = Review(
            user_id=current_user.id,
            course_id=course.id,
            rating=payload.rating,
            comment=payload.comment,
        )
        db.add(review)

    await db.flush()  # Flush to assign review.id

    # 5. Recalculate course ratings and update Course entity
    summary = await get_course_rating_summary(db, course.id)
    course.total_reviews = summary.total_reviews
    course.average_rating = summary.average_rating

    await db.commit()

    # 6. Re-fetch review with eager-loaded user to avoid post-commit expiration crashes
    res = await db.execute(
        select(Review).options(selectinload(Review.user)).where(Review.id == review.id)
    )
    review = res.scalar_one()

    author_name = (
        f"{review.user.first_name or ''} {review.user.last_name or ''}".strip()
        or "Anonymous"
    )

    return ReviewDTO(
        id=review.id,
        user_id=review.user_id,
        course_id=review.course_id,
        rating=review.rating,
        comment=review.comment,
        author=author_name,
        created_at=review.created_at,
        updated_at=review.updated_at,
    )


async def get_reviews_for_course(db: AsyncSession, course_id: int) -> List[ReviewDTO]:
    """Retrieves all reviews for a course, ordered by latest first."""
    stmt = (
        select(Review)
        .options(selectinload(Review.user))
        .where(Review.course_id == course_id)
        .order_by(Review.id.desc())
    )
    res = await db.execute(stmt)
    reviews = res.scalars().all()

    review_dtos = []
    for r in reviews:
        author_name = (
            f"{r.user.first_name or ''} {r.user.last_name or ''}".strip() or "Anonymous"
        )
        review_dtos.append(
            ReviewDTO(
                id=r.id,
                user_id=r.user_id,
                course_id=r.course_id,
                rating=r.rating,
                comment=r.comment,
                author=author_name,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
        )

    return review_dtos


async def get_average_rating_for_course(db: AsyncSession, course_id: int) -> float:
    """Returns just the average rating for a course."""
    summary = await get_course_rating_summary(db, course_id)
    return summary.average_rating


async def check_if_user_reviewed_course(
    db: AsyncSession, current_user: User, course_id: int
) -> bool:
    """Checks if the logged-in user has already submitted a review for a course."""
    # Verify course exists
    course = await db.get(Course, course_id)
    if not course:
        raise NotFoundException(f"Course not found with ID: {course_id}")

    stmt = (
        select(func.count())
        .select_from(Review)
        .where(
            Review.user_id == current_user.id,
            Review.course_id == course_id,
        )
    )

    count = await db.scalar(stmt)
    return (count or 0) > 0
