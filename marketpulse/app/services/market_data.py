
import os
import logging
import httpx

from app.db.database import get_pool

logger = logging.getLogger(__name__)

COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"

ASSETS = {
    "bitcoin": "BTC",
    "ethereum": "ETH",
    "solana": "SOL"
}


async def fetch_market_prices():
    params = {
        "ids": ",".join(ASSETS.keys()),
        "vs_currencies": "usd",
        "include_24hr_vol": "true",
        "include_24hr_change": "true",
        "include_last_updated_at": "true"
    }

    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            COINGECKO_URL,
            params=params
        )
        response.raise_for_status()
        return response.json()


async def save_market_prices(data):
    db = get_pool()
    saved = 0
    alerts = 0

    for coin_id, symbol in ASSETS.items():
        coin = data.get(coin_id)

        if not coin or "usd" not in coin:
            continue

        price = float(coin["usd"])
        volume_24h = float(coin.get("usd_24h_vol") or 0)

        if price <= 0:
            continue

        async with db.acquire() as conn:
            previous = await conn.fetchrow(
                """
                SELECT price
                FROM market_prices
                WHERE symbol = $1
                ORDER BY time DESC
                LIMIT 1
                """,
                symbol
            )

            await conn.execute(
                """
                INSERT INTO market_prices
                    (time, symbol, price, volume_24h)
                VALUES (NOW(), $1, $2, $3)
                """,
                symbol,
                price,
                volume_24h
            )

            saved += 1

            if previous:
                old_price = float(previous["price"])
                change = ((price - old_price) / old_price) * 100

                # Un salto enorme es un hueco de datos, no un movimiento de mercado.
                if 2 <= abs(change) < 15:
                    severity = (
                        "high" if abs(change) >= 5 else "medium"
                    )

                    await conn.execute(
                        """
                        INSERT INTO market_alerts
                            (symbol, alert_type, description, severity)
                        VALUES ($1, $2, $3, $4)
                        """,
                        symbol,
                        "PRICE_MOVEMENT",
                        f"{symbol} ha cambiado un {change:.2f}% desde la última medición",
                        severity
                    )

                    alerts += 1

    return {
        "saved": saved,
        "alerts": alerts
    }


async def update_market():
    data = await fetch_market_prices()
    return await save_market_prices(data)


async def market_data_loop(interval=60):
    import asyncio

    while True:
        try:
            result = await update_market()

            logger.info(
                "Market update: %s",
                result
            )

        except Exception:
            logger.exception("Error actualizando datos del mercado")

        await asyncio.sleep(interval)
