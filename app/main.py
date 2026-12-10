
from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends
from sqlalchemy import text

from app.database import init_db, engine
from app.dependencies import redis_client
from app.routers import auth, items
from app.middleware.rate_limit import rate_limit


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()

    yield

    await redis_client.aclose()
    await engine.dispose()


app = FastAPI(
    title="Serving API",
    description="FastAPI + PostgreSQL + Redis",
    version="1.0.0",
    lifespan=lifespan,
)


app.include_router(auth.router)
app.include_router(items.router)


@app.get("/health")
async def health():
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))

    await redis_client.ping()

    return {
        "status": "healthy",
        "database": "connected",
        "redis": "connected",
    }
