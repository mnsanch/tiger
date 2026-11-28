
import asyncio
import logging

from contextlib import asynccontextmanager
from fastapi import FastAPI

from app.db.database import connect_db, close_db
from app.api.routes import router
from app.services.market_data import market_data_loop

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_db()

    task = asyncio.create_task(
        market_data_loop(interval=60)
    )

    print("MarketPulse iniciado correctamente")

    yield

    task.cancel()

    try:
        await task
    except asyncio.CancelledError:
        pass

    await close_db()


app = FastAPI(
    title="MarketPulse",
    description="Real-Time Financial Intelligence Platform",
    version="1.0.0",
    lifespan=lifespan
)

app.include_router(router)


@app.get("/")
async def home():
    return {
        "project": "MarketPulse",
        "status": "online",
        "database": "Tiger Cloud",
        "assets": ["BTC", "ETH", "SOL"]
    }


@app.get("/health")
async def health():
    return {
        "status": "healthy"
    }
