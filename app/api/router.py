# app/api/router.py
from fastapi import APIRouter
from app.api.auth import router as auth_router
from app.api.users import router as users_router
from app.api.category import router as category_router
from app.api.course import router as course_router
from app.api.coupon import router as coupon_router
from app.api.coupon_sales import router as coupon_sales_router
from app.api.section import router as section_router
from app.api.lecture import router as lecture_router
from app.api.links import router as links_router
from app.api.resources import router as resource_router
from app.api.content import router as content_router
from app.api.cart import router as cart_router
from app.api.enrollment import router as enrollment_router
from app.api.payment import router as payment_router
from app.api.review import router as review_router
from app.api.certificate import router as certificate_router
from app.api.location import router as location_router
from app.api.newsletter import router as newsletter_router
from app.api.statistics import router as statistics_router
from app.api.earnings import router as earnings_router
from app.api.contact import router as contact_router
from app.api.payouts import router as payouts_router
from app.api.instructor_onboarding import router as instructor_onboarding_router
from app.api.promo import router as promo_router

api_router = APIRouter()


@api_router.get("/health")
async def health_check():
    return {"message": "API is working"}


@api_router.get("/new")
async def health_check():
    return {"message": "Added to test ci/cd auto deployment"}


api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(category_router)
api_router.include_router(course_router)
api_router.include_router(coupon_router)
api_router.include_router(coupon_sales_router)
api_router.include_router(section_router)
api_router.include_router(lecture_router)
api_router.include_router(links_router)
api_router.include_router(resource_router)
api_router.include_router(content_router)
api_router.include_router(cart_router)
api_router.include_router(enrollment_router)
api_router.include_router(payment_router)
api_router.include_router(review_router)
api_router.include_router(certificate_router)
api_router.include_router(location_router)
api_router.include_router(newsletter_router)
api_router.include_router(statistics_router)
api_router.include_router(earnings_router)
api_router.include_router(contact_router)
api_router.include_router(payouts_router)
api_router.include_router(instructor_onboarding_router)
api_router.include_router(promo_router)
