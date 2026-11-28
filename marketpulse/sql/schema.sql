-- MarketPulse en Tiger Data / TimescaleDB.
-- Hypertable de ticks, velas de 1 minuto (agregado continuo) y compresión columnar.
-- Volver a ejecutar este archivo borra los precios y las alertas.

-- Activa la extensión TimescaleDB si aún no está activa
CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;

DROP MATERIALIZED VIEW IF EXISTS market_candles_1m CASCADE;
DROP TABLE IF EXISTS market_prices CASCADE;
DROP TABLE IF EXISTS market_alerts CASCADE;
DROP TABLE IF EXISTS assets CASCADE;

CREATE TABLE assets (
    symbol TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    coingecko_id TEXT
);

INSERT INTO assets (symbol, name, kind, coingecko_id) VALUES
    ('BTC', 'Bitcoin', 'crypto', 'bitcoin'),
    ('ETH', 'Ethereum', 'crypto', 'ethereum'),
    ('SOL', 'Solana', 'crypto', 'solana');

-- Ticks. chunk_interval de 1 día deja varios chunks dentro de una semana,
-- que es lo que hace visible la compresión en la demo.
CREATE TABLE market_prices (
    time TIMESTAMPTZ NOT NULL,
    symbol TEXT NOT NULL,
    price DOUBLE PRECISION NOT NULL,
    volume DOUBLE PRECISION,
    volume_24h DOUBLE PRECISION
);

-- Convierte en hypertable con TimescaleDB
SELECT create_hypertable('market_prices', 'time');
--
-- Las particiones por símbolo y orderby se establecen automáticamente
-- con create_hypertable. Si es necesario, configúralos después:
-- SELECT set_segment_by('market_prices', 'symbol');
-- SELECT set_order_by('market_prices', 'time DESC');

CREATE INDEX market_prices_symbol_time_idx
    ON market_prices (symbol, time DESC);

CREATE TABLE market_alerts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    symbol TEXT NOT NULL,
    alert_type TEXT NOT NULL,
    description TEXT NOT NULL,
    severity TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX market_alerts_symbol_time_idx
    ON market_alerts (symbol, created_at DESC);

-- Velas ya calculadas. La pantalla lee esto, no los ticks.
CREATE MATERIALIZED VIEW market_candles_1m
WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
SELECT
    time_bucket(INTERVAL '1 minute', time) AS bucket,
    symbol,
    first(price, time) AS open,
    max(price) AS high,
    min(price) AS low,
    last(price, time) AS close,
    sum(volume) AS volume
FROM market_prices
GROUP BY 1, 2
WITH NO DATA;

-- Política de continuous aggregate: refrescar cada 1 minuto, cubrir últimos 14 días
SELECT add_continuous_aggregate_policy(
    'market_candles_1m',
    start_offset => INTERVAL '14 days',
    end_offset => INTERVAL '1 minute',
    schedule_interval => INTERVAL '1 minute'
);
