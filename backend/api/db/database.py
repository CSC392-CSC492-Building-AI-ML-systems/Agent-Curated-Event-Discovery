import os

from sqlalchemy.ext.asyncio import (AsyncSession,
                                    async_sessionmaker,
                                    create_async_engine)
from sqlalchemy.pool import NullPool
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

if os.getenv("VERCEL") == "1":
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
else:
    engine = create_async_engine(
        DATABASE_URL, pool_size=10, max_overflow=20, pool_pre_ping=True
    )

SessionLocal = async_sessionmaker(engine,
                                  class_=AsyncSession,
                                  expire_on_commit=False)


async def get_db():
    async with SessionLocal() as session:
        yield session
