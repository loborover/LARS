from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import create_engine
from core.config import get_settings

settings = get_settings()

# Async Engine (for FastAPI)
async_engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
engine = async_engine # 지시서 호환성을 위한 alias
async_session = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)

# Sync Engine (for Alembic and synchronous scripts)
sync_db_url = settings.DATABASE_URL.replace("postgresql+asyncpg", "postgresql+psycopg2")  # SQLAlchemy 2.1부터 기본 드라이버가 psycopg(v3)로 바뀌어 명시
sync_engine = create_engine(sync_db_url, pool_pre_ping=True)

from contextlib import asynccontextmanager

async def get_session() -> AsyncSession:
    """
    FastAPI dependency for database session.
    """
    async with async_session() as session:
        yield session

@asynccontextmanager
async def get_session_context():
    """APScheduler 등 FastAPI 의존성 주입 외부에서 사용할 세션 컨텍스트"""
    async with async_session() as session:
        yield session

def get_sync_engine():
    """
    Returns synchronous engine for Alembic.
    """
    return sync_engine
