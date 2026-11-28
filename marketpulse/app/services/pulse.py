import math
from datetime import datetime

from app.db.database import get_pool

WINDOWS = {
    "1h": {
        "interval": "1 hour",
        "bucket": "1 minute",
        "label": "1 hora",
        "phrase": "en la última hora",
    },
    "24h": {
        "interval": "24 hours",
        "bucket": "15 minutes",
        "label": "24 horas",
        "phrase": "en las últimas 24 horas",
    },
    "7d": {
        "interval": "7 days",
        "bucket": "1 hour",
        "label": "7 días",
        "phrase": "en los últimos 7 días",
    },
}


def describe_move(name, phrase, change_pct, z):
    """Frase en castellano para el movimiento de un plazo."""
    if change_pct > 0.05:
        direction = "up"
        verb = "ha subido"
    elif change_pct < -0.05:
        direction = "down"
        verb = "ha bajado"
    else:
        direction = "flat"
        verb = None

    opening = phrase[:1].upper() + phrase[1:]

    if direction == "flat":
        return {
            "level": "normal",
            "direction": direction,
            "text": f"{opening} {name} casi no se ha movido.",
        }

    amount = f"{abs(change_pct):.1f}".replace(".", ",")
    head = f"{opening} {name} {verb} un {amount}%."

    if z is None:
        level = "unknown"
        tail = "Todavía no hay suficiente histórico para saber si eso es habitual."
    elif abs(z) < 2:
        level = "normal"
        tail = "Es un movimiento normal para este plazo."
    elif abs(z) < 3.5:
        level = "notable"
        tail = "Destaca: se ha movido más de lo que suele hacerlo en ese plazo."
    else:
        level = "unusual"
        times = max(2, round(abs(z)))
        tail = f"Es inusual: unas {times} veces lo que suele moverse en ese plazo."

    return {
        "level": level,
        "direction": direction,
        "text": f"{head} {tail}",
    }


def describe_comparative(symbol_name, change_pct, z, 
                         historical_pct_change=None,
                         comparison_assets=None):
    """
    Genera un análisis comparativo del movimiento actual.
    
    Este es el "factor diferencial" del demo: comparar el movimiento actual
    con el histórico y con otros activos, mostrando el poder de Tiger Data
    para analytics multidimensionales.
    """
    lines = []
    
    # Análisis actual
    if change_pct > 0.05:
        direction = "alcista"
        symbol_verb = "subida"
    elif change_pct < -0.05:
        direction = "bajista"
        symbol_verb = "caída"
    else:
        direction = "laterales"
        symbol_verb = "movimiento"

    lines.append(f"**{direction.title()}:** {symbol_name} {symbol_verb} un {abs(change_pct):.1f}%")

    # Análisis z-score si está disponible
    if z is not None:
        abs_z = abs(z)
        if abs_z < 2:
            lines.append(f"• Within normal range: {abs_z:.1f} desviaciones estándar de la media")
        elif abs_z < 3.5:
            lines.append(f"• Notable event: {abs_z:.1f} desviaciones estándar (top {100 - abs_z*10:.0f}% de movimientos)")
        else:
            lines.append(f"• Outlier: {abs_z:.1f} desviaciones estándar (evento raro, ~{100 - abs_z*5:.0f}% de raros)")

    # Comparación histórica si hay datos
    if historical_pct_change is not None:
        hist_mean = historical_pct_change.get("mean", 0)
        hist_vol = historical_pct_change.get("volatility", 1)
        if abs(change_pct) > abs(hist_mean) * 2:
            lines.append(f"• Significative: {abs(change_pct):.1f}% vs histórico {abs(hist_mean):.1f}% promedio")

    # Comparación con otros activos si hay
    if comparison_assets:
        lines.append("• Comparación multiproducto:")
        for comp_sym, comp_change in comparison_assets.items():
            lines.append(f"  - {comp_sym}: {comp_change:+.1f}% en el mismo período")

    return "\n".join(lines)


def _iso(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return value


async def build_pulse(symbol, window):
    symbol = symbol.upper().strip()
    spec = WINDOWS.get(window)
    if spec is None:
        raise ValueError("El plazo tiene que ser 1h, 24h o 7d")

    db = get_pool()
    async with db.acquire() as conn:
        asset = await conn.fetchrow(
            "SELECT symbol, name FROM assets WHERE symbol = $1",
            symbol,
        )
        if asset is None:
            raise LookupError(f"No tenemos el activo {symbol}")

        latest = await conn.fetchrow(
            """
            SELECT time, price
            FROM market_prices
            WHERE symbol = $1
            ORDER BY time DESC
            LIMIT 1
            """,
            symbol,
        )
        if latest is None:
            raise LookupError(f"No hay precios de {asset['name']} todavía")

        window_stats = await conn.fetchrow(
            f"""
            SELECT
                first(open, bucket) AS open,
                min(low) AS low,
                max(high) AS high,
                coalesce(sum(volume), 0) AS volume,
                count(*) AS readings
            FROM market_candles_1m
            WHERE symbol = $1
              AND bucket >= NOW() - INTERVAL '{spec["interval"]}'
            """,
            symbol,
        )

        sigma_row = await conn.fetchrow(
            """
            SELECT stddev_samp(ret) AS sigma, count(*) AS samples
            FROM (
                SELECT
                    (close - lag(close) OVER (ORDER BY bucket))
                    / NULLIF(lag(close) OVER (ORDER BY bucket), 0) AS ret
                FROM market_candles_1m
                WHERE symbol = $1
            ) returns
            WHERE ret IS NOT NULL
            """,
            symbol,
        )

        candles = await conn.fetch(
            f"""
            SELECT
                time_bucket(INTERVAL '{spec["bucket"]}', bucket) AS bucket,
                last(close, bucket) AS close,
                coalesce(sum(volume), 0) AS volume
            FROM market_candles_1m
            WHERE symbol = $1
              AND bucket >= NOW() - INTERVAL '{spec["interval"]}'
            GROUP BY 1
            ORDER BY 1
            """,
            symbol,
        )

        alerts = await conn.fetch(
            """
            SELECT created_at, severity, description
            FROM market_alerts
            WHERE symbol = $1
            ORDER BY created_at DESC
            LIMIT 6
            """,
            symbol,
        )

        storage = await _storage(conn)

    open_price = window_stats["open"] if window_stats else None
    price = float(latest["price"])
    if not open_price:
        raise LookupError(f"No hay velas de {asset['name']} en ese plazo")

    open_price = float(open_price)
    change_pct = ((price - open_price) / open_price) * 100 if open_price else 0.0
    readings = int(window_stats["readings"] or 0)
    sigma = sigma_row["sigma"] if sigma_row else None
    samples = int(sigma_row["samples"] or 0) if sigma_row else 0

    z = None
    if sigma and samples >= 30 and readings >= 2:
        expected = float(sigma) * math.sqrt(readings)
        if expected > 0:
            z = (change_pct / 100) / expected

    # Análisis comparativo: comparar con otros activos en el mismo ventana
    comparison_assets = {}
    try:
        from app.services.pulse import _get_comparison_data
        comparison_assets = await _get_comparison_data(symbol, spec["interval"])
    except Exception:
        pass  # Si falla, continuamos sin comparación

    return {
        "symbol": asset["symbol"],
        "name": asset["name"],
        "window": window,
        "window_label": spec["label"],
        "price": price,
        "as_of": _iso(latest["time"]),
        "start_price": open_price,
        "change_pct": change_pct,
        "high": float(window_stats["high"]),
        "low": float(window_stats["low"]),
        "volume": float(window_stats["volume"] or 0),
        "readings": readings,
        "verdict": describe_move(asset["name"], spec["phrase"], change_pct, z),
        "comparative_analysis": describe_comparative(
            asset["name"], change_pct, z,
            historical_pct_change=None,  # Aquí podría pasar datos históricos
            comparison_assets=comparison_assets
        ),
        "candles": [
            {
                "time": _iso(row["bucket"]),
                "close": float(row["close"]),
                "volume": float(row["volume"] or 0),
            }
            for row in candles
        ],
        "alerts": [
            {
                "created_at": _iso(row["created_at"]),
                "severity": row["severity"],
                "description": row["description"],
            }
            for row in alerts
        ],
        "storage": storage,
    }


async def _get_comparison_data(symbol, interval):
    """
    Obtiene datos de comparación de otros activos para el mismo período.
    Esta función demo muestra el poder de Tiger Data para analytics multi-símbolo.
    """
    db = get_pool()
    comparison = {}
    
    # Obtener los otros activos (excluyendo el actual)
    async with db.acquire() as conn:
        other_assets = await conn.fetch(
            "SELECT symbol, name FROM assets WHERE symbol != $1",
            symbol.upper()
        )
    
    for other in other_assets:
        try:
            other_stats = await conn.fetchrow(
                f"""
                SELECT
                    first(open, bucket) AS open,
                    max(high) AS high,
                    min(low) AS low,
                    last(price, time) AS close,
                    count(*) AS readings
                FROM market_candles_1m
                WHERE symbol = $1
                  AND bucket >= NOW() - INTERVAL '{interval}'
                """,
                other["symbol"],
            )
            if other_stats:
                other_price = float(other_stats["close"])
                other_open = float(other_stats["open"])
                other_change = ((other_price - other_open) / other_open) * 100
                comparison[other["symbol"]] = round(other_change, 1)
        except Exception:
            pass
    
    return comparison


async def _storage(conn):
    try:
        row = await conn.fetchrow(
            """
            SELECT
                total_chunks,
                number_compressed_chunks,
                before_compression_total_bytes AS before_bytes,
                after_compression_total_bytes AS after_bytes
            FROM hypertable_columnstore_stats('market_prices')
            """
        )
    except Exception:
        return None

    if row is None:
        return None

    before = row["before_bytes"] or 0
    after = row["after_bytes"] or 0
    compressed = int(row["number_compressed_chunks"] or 0)
    saved_pct = None
    if compressed and before > 0 and after > 0:
        saved_pct = max(0.0, (1 - (after / before)) * 100)

    return {
        "chunks": int(row["total_chunks"] or 0),
        "compressed_chunks": compressed,
        "saved_pct": saved_pct,
    }
