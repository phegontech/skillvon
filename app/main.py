# app/main.py
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from contextlib import asynccontextmanager
from fastapi.responses import JSONResponse
from sqlalchemy import text
from app.core.logging import my_logger
from app.core.config import settings
from app.cron.scheduler import init_scheduler, scheduler
from app.db.database import engine
from app.api.router import api_router
from app.exceptions.base import ApiException
from app.exceptions.handlers import api_exception_handler
from app.services import location_service

# Get a logger for this file
logger = my_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # --- STARTUP ---

    try:
        # 1. Ping DB to fail fast if unreachable
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info(" ✅ Database connection verified successfully.")

    except Exception as e:
        logger.error(f"❌ Application failed to initialize: {e}")
        raise e

    # 2. 🟢 Start the background promo & cron scheduler
    try:
        init_scheduler()
    except Exception as e:
        logger.error(f"❌ Failed to start background scheduler: {e}")

    yield

    # --- SHUTDOWN ---
    # 1. 🟢 Gracefully shut down the scheduler
    try:
        if scheduler.running:
            scheduler.shutdown(wait=False)
            logger.info(" ✅ Background scheduler shut down safely.")
    except Exception as e:
        logger.error(f"❌ Error shutting down scheduler: {e}")

    # 2. Close GeoIP Reader
    try:
        location_service.close_geoip_reader()
        logger.info(" ✅ GeoIP reader closed safely.")
    except Exception as e:
        logger.error(f"❌ Error closing GeoIP reader: {e}")

    # 3. Close Database Connection Pool (ALWAYS runs last)
    logger.warning(" ⚠️ Closing database connection pool...")
    try:
        await engine.dispose()
        logger.info(" ✅ Database connection pool safely cleared.")
    except Exception as e:
        logger.error(f"❌ Error during database pool disposal: {e}")


app = FastAPI(title=settings.PROJECT_NAME, version=settings.VERSION, lifespan=lifespan)

# 1. Protect against Host Header Injection
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.ALLOWED_HOSTS)

# 2. Control browser access from your frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Register the global exception handler
app.add_exception_handler(ApiException, api_exception_handler)


@app.exception_handler(Exception)
async def general_exception_handler(_request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={
            "status": 500,
            "message": "An unexpected eror occured",
            "details": str(exc),
        },
    )


# Include API router
app.include_router(api_router, prefix="/api")


@app.get("/")
async def root():
    return {
        "message": "Welcome to Skillvon",
        "version": settings.VERSION,
        "docs": "/docs",
    }


@app.get("/health")
async def health_check():
    return {"status": "Api is healthy"}
