
import asyncio
import os
import random

import asyncpg
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

INITIAL_PRICES = {
    "BTC": 95000.0,
    "ETH": 3200.0,
    "SOL": 140.0
}


async def generate_data(records_per_asset=1440):
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL no configurada")

    conn = await asyncpg.connect(DATABASE_URL)

    try:
        for symbol, initial_price in INITIAL_PRICES.items():
            price = initial_price
            records = []

            for minute in range(records_per_asset):
                variation = random.uniform(-0.003, 0.003)
                price *= (1 + variation)

                volume = random.uniform(10000, 500000)

                records.append((
                    symbol,
                    round(price, 4),
                    round(volume, 2),
                    minute
                ))

            await conn.executemany(
                """
                INSERT INTO market_prices
                    (time, symbol, price, volume)
                VALUES (
                    NOW() - ($4 * INTERVAL '1 minute'),
                    $1, $2, $3
                )
                """,
                records
            )

            print(
                f"{symbol}: {len(records)} registros sintéticos insertados"
            )

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(generate_data())
