# app/db/database.py
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from app.core.config import settings

# Create the engine optimized for a 2-worker setup with max_connections=200
engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_size=10,         # 10 baseline connections per worker
    max_overflow=15,      # Allows burst up to 25 per worker during high traffic spikes
    pool_timeout=30,      # Wait up to 30s before timing out if pool is exhausted
    pool_recycle=1800,    # Recycle connections every 30 mins to prevent stale states
    pool_pre_ping=True,   # Verify connection health instantly before executing queries
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session