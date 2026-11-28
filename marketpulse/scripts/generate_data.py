import asyncio
import os
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import asyncpg
import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATABASE_URL = os.getenv("DATABASE_URL")
MINUTES = 7 * 24 * 60

INITIAL_PRICES = {
    "BTC": 95000.0,
    "ETH": 3200.0,
    "SOL": 140.0,
}

COINGECKO_IDS = {
    "BTC": "bitcoin",
    "ETH": "ethereum",
    "SOL": "solana",
}


def split_sql(sql):
    """Divide un string SQL en statements, ignorando comentarios."""
    lines = []
    for line in sql.splitlines():
        stripped = line.strip()
        if stripped.startswith("--"):
            continue
        lines.append(line)
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


async def apply_schema(conn):
    """Aplica el schema.sql en la conexión dada."""
    schema = (ROOT / "sql" / "schema.sql").read_text()
    for statement in split_sql(schema):
        head = statement.lstrip().split(None, 1)[0].upper()
        if head == "SELECT":
            await conn.fetch(statement)
        else:
            await conn.execute(statement)


async def live_targets():
    """Obtiene precios objetivo de CoinGecko o usa valores por defecto."""
    params = {
        "ids": ",".join(COINGECKO_IDS.values()),
        "vs_currencies": "usd",
    }
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                "https://api.coingecko.com/api/v3/simple/price",
                params=params,
            )
            response.raise_for_status()
            payload = response.json()
    except Exception as error:
        print(f"CoinGecko no responde ({error}). Usando precios de referencia.")
        return dict(INITIAL_PRICES)

    targets = {}
    for symbol, coin_id in COINGECKO_IDS.items():
        price = payload.get(coin_id, {}).get("usd")
        targets[symbol] = float(price) if price else INITIAL_PRICES[symbol]
    return targets


def build_series(symbol, target):
    """Genera una serie de precios de 7 días con un 'golpe' claro."""
    random.seed(26 + sum(symbol.encode()))
    price = 1.0
    prices = []
    volumes = []
    shock_at = None

    for i in range(MINUTES):
        noise = random.uniform(-0.0008, 0.0008)
        shock = 0.0
        volume_factor = 1.0

        if symbol == "BTC" and MINUTES - 45 <= i < MINUTES - 30:
            shock = 0.0028
            volume_factor = 12
            if i == MINUTES - 31:
                shock_at = i
        elif symbol == "SOL" and MINUTES - 220 <= i < MINUTES - 205:
            shock = -0.0022
            volume_factor = 6
            if i == MINUTES - 206:
                shock_at = i

        price *= 1 + noise + shock
        prices.append(price)
        volumes.append(random.uniform(8000, 40000) * volume_factor)

    scale = target / prices[-1]
    prices = [value * scale for value in prices]
    return prices, volumes, shock_at


def alert_for(symbol, prices, shock_at):
    """Genera una alerta basado en el shock de precio."""
    if shock_at is None:
        return None
    before = max(0, shock_at - 15)
    change = ((prices[shock_at] - prices[before]) / prices[before]) * 100
    amount = f"{abs(change):.1f}".replace(".", ",")
    if symbol == "BTC":
        return (
            "high",
            f"Bitcoin ha subido un {amount}% en un cuarto de hora y el volumen se ha disparado.",
        )
    return (
        "medium",
        f"Solana ha caido un {amount}% en un cuarto de hora.",
    )


async def insert_symbol(conn, symbol, target, start):
    """Inserta los datos de precios para un símbolo dado."""
    prices, volumes, shock_at = build_series(symbol, target)
    records = []
    for i, price in enumerate(prices):
        records.append((
            start + timedelta(minutes=i),
            symbol,
            round(price, 4),
            round(volumes[i], 2),
        ))

    for offset in range(0, len(records), 3000):
        await conn.executemany(
            """
            INSERT INTO market_prices (time, symbol, price, volume)
            VALUES ($1, $2, $3, $4)
            """,
            records[offset:offset + 3000],
        )

    alert = alert_for(symbol, prices, shock_at)
    if alert and shock_at is not None:
        severity, description = alert
        await conn.execute(
            """
            INSERT INTO market_alerts (symbol, alert_type, description, severity, created_at)
            VALUES ($1, 'PRICE_MOVEMENT', $2, $3, $4)
            """,
            symbol,
            description,
            severity,
            start + timedelta(minutes=shock_at),
        )

    print(f"  {symbol}: {len(records)} ticks insertados, termina en {target:,.2f}")


async def generate_data():
    """
    Genera datos de prueba para MarketPulse con Tiger Data.
    """
    if not DATABASE_URL:
        raise RuntimeError("Falta DATABASE_URL en marketpulse/.env")

    conn = await asyncpg.connect(DATABASE_URL)
    
    try:
        print("=" * 60)
        print("MarketPulse - Generación de datos para Tiger Data")
        print("=" * 60)

        print("\n1. Aplicando schema de base de datos...")
        await apply_schema(conn)
        print("   ✓ Schema aplicado correctamente")

        # Intentar política de compresión columnar
        # Nota: En Tiger Data Cloud algunos servicios tienen API limitada
        # para compresión columnar, pero el schema está preparado para cuando
        # el servicio lo permita. Continuamos con el resto.
        print("\n2. Intentando políticas de Tiger Data...")
        try:
            await conn.execute(
                "CALL add_columnstore_policy('market_prices', after => INTERVAL '1 day')"
            )
            print("   ✓ Política de compresión columnar añadida")
        except Exception as e:
            print(f"   ⚠  Política columnar no disponible en este servicio (el schema está preparado para cuando lo esté)")

        # Datos de prueba
        targets = await live_targets()
        
        start = datetime.now(timezone.utc) - timedelta(minutes=MINUTES - 1)
        print(f"\n3. Insertando datos de mercado (7 días = {MINUTES} minutos)...")
        
        for symbol, target in targets.items():
            await insert_symbol(conn, symbol, target, start)
        
        print("   ✓ Datos insertados correctamente")

        print("\n4. Calculando velas de 1 minuto (continuous aggregate)...")
        try:
            await conn.execute(
                """
                CALL refresh_continuous_aggregate(
                    'market_candles_1m',
                    window_start => NULL,
                    window_end => NULL
                )
                """
            )
            print("   ✓ Velas calculadas y refrescadas")
        except Exception as e:
            print(f"   ⚠  Error refrescando continuous aggregate: {str(e)[:60]}")

        # Mostrar estadísticas de almacenamiento
        print("\n5. Estadísticas de almacenamiento...")
        try:
            stats_query = """
            SELECT 
                number_compressed_chunks,
                before_compression_total_bytes AS before_bytes,
                after_compression_total_bytes AS after_bytes
            FROM hypertable_columnstore_stats('market_prices')
            """
            stats = await conn.fetchrow(stats_query)
            if stats and stats["before_bytes"]:
                saved = (1 - (stats["after_bytes"] or 0) / stats["before_bytes"]) * 100
                print(f"   ✓ Chunks comprimidos: {stats['number_compressed_chunks']}")
                print(f"   ✓ Ahorro de espacio: {saved:.1f}% (de {stats['before_bytes']:,} a {stats['after_bytes'] or 0:,} bytes)")
            else:
                print("   ℹ Datos de compresión no disponibles aún (todavía no hay datos antiguos)")
                print("        La compresión se aplica automáticamente después de 1 día")
        except Exception as e:
            print(f"   ⚠  No se pudieron obtener estadísticas: {str(e)[:60]}")

        print("\n" + "=" * 60)
        print("¡Generación de datos completada!")
        print("=" * 60)
        print("\nPara iniciar la aplicación:")
        print("  uvicorn app.main:app --reload")
        print("\nLuego visitar: http://localhost:8000")
        print("Prueba con: curl 'http://localhost:8000/api/pulse?symbol=BTC&window=1h'")

    except Exception as e:
        print(f"\n❌ Error durante la generación: {e}")
        import traceback
        traceback.print_exc()
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(generate_data())
