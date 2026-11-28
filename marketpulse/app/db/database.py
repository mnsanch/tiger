
import os
import asyncpg
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

pool = None


async def connect_db():
    global pool

    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL no está configurada en .env")

    pool = await asyncpg.create_pool(
        dsn=DATABASE_URL,
        min_size=2,
        max_size=10,
        command_timeout=30
    )

    print("Conectado a Tiger Cloud")


async def close_db():
    global pool

    if pool:
        await pool.close()
        pool = None
        print("Conexión con Tiger Cloud cerrada")


def get_pool():
    if pool is None:
        raise RuntimeError("La base de datos no está conectada")

    return pool
