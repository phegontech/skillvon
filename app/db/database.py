# app/db/database.py
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.config import settings

# Create the engine with strict resource controls for a multi-app server
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_size=3,  # Safe baseline for heavy traffic
    max_overflow=5,  # Room for traffic spikes (Total max: 8 per worker)
    pool_timeout=30,
    pool_recycle=1800,  # Balanced recycling interval
    pool_pre_ping=True,  # Safety check handles stale links instantly
)


# Explicitly pass the AsyncSession class for strict typing
AsyncSessionLocal = async_sessionmaker(
    bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)


# The dependency you inject into your FastAPI endpoints
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
