
import asyncpg
from fastapi import APIRouter, HTTPException, Query

from app.db.database import get_pool
from app.services.pulse import build_pulse

router = APIRouter(prefix="/api", tags=["MarketPulse"])


@router.get("/pulse")
async def get_pulse(
    symbol: str = Query(default="BTC"),
    window: str = Query(default="1h"),
):
    try:
        pulse_data = await build_pulse(symbol, window)
        # Añadir información de Tiger Data destacada
        if "storage" in pulse_data and pulse_data["storage"]:
            storage = pulse_data["storage"]
            if storage.get("saved_pct") is not None:
                pulse_data["tiger_highlight"] = (
                    f"🐾 Tiger Data: {storage['saved_pct']:.0f}% de compresión en datos antiguos "
                    f"({storage['compressed_chunks']} chunks columnstore)"
                )
            else:
                pulse_data["tiger_highlight"] = (
                    "🐾 Tiger Data: Almacenamiento columnar listo para cuando los datos envejecen"
                )
        else:
            pulse_data["tiger_highlight"] = (
                "🐾 Tiger Data: Conectado - lista para ingestión y compresión en caliente"
            )
        return pulse_data
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except asyncpg.UndefinedTableError as error:
        raise HTTPException(
            status_code=503,
            detail="Falta preparar la base. Ejecuta python scripts/generate_data.py",
        ) from error


@router.get("/assets")
async def get_assets():
    db = get_pool()

    rows = await db.fetch(
        "SELECT * FROM assets ORDER BY symbol"
    )

    return [dict(row) for row in rows]


@router.get("/prices/{symbol}")
async def get_prices(
    symbol: str,
    limit: int = Query(default=100, ge=1, le=1000)
):
    db = get_pool()
    symbol = symbol.upper()

    rows = await db.fetch(
        """
        SELECT time, symbol, price, volume
        FROM market_prices
        WHERE symbol = $1
        ORDER BY time DESC
        LIMIT $2
        """,
        symbol,
        limit
    )

    return [dict(row) for row in rows]


@router.get("/summary")
async def get_summary():
    db = get_pool()

    rows = await db.fetch(
        """
        SELECT DISTINCT ON (symbol)
            symbol,
            time,
            price,
            volume
        FROM market_prices
        ORDER BY symbol, time DESC
        """
    )

    return [dict(row) for row in rows]


@router.get("/alerts")
async def get_alerts(
    limit: int = Query(default=50, ge=1, le=500)
):
    db = get_pool()

    rows = await db.fetch(
        """
        SELECT id, symbol, alert_type,
               description, severity, created_at
        FROM market_alerts
        ORDER BY created_at DESC
        LIMIT $1
        """,
        limit
    )

    return [dict(row) for row in rows]


@router.get("/stats/{symbol}")
async def get_stats(symbol: str):
    db = get_pool()
    symbol = symbol.upper()

    row = await db.fetchrow(
        """
        SELECT
            symbol,
            count(*) AS total_records,
            min(low) AS minimum_price,
            max(high) AS maximum_price,
            avg(close) AS average_price,
            avg(volume) AS average_volume
        FROM market_candles_1m
        WHERE symbol = $1
          AND bucket > NOW() - INTERVAL '24 hours'
        GROUP BY symbol
        """,
        symbol
    )

    if not row:
        raise HTTPException(
            status_code=404,
            detail="No hay datos para este activo"
        )

    return dict(row)


@router.post("/market/update")
async def manual_market_update():
    from app.services.market_data import update_market

    try:
        return await update_market()
    except Exception as error:
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo actualizar el mercado: {str(error)}"
        )
