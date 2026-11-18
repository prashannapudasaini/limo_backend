import asyncpg
import json
from decimal import Decimal
from datetime import date, time, datetime
from uuid import UUID
from typing import Any, List, Optional, Dict
from backend.config import settings

pool: Optional[asyncpg.Pool] = None

def serialize_value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime, date, time)):
        return str(v)
    if isinstance(v, UUID):
        return str(v)
    if isinstance(v, str):
        # Check if it looks like a serialized JSON array or object
        trimmed = v.strip()
        if (trimmed.startswith('{') and trimmed.endswith('}')) or (trimmed.startswith('[') and trimmed.endswith(']')):
            try:
                return json.loads(trimmed)
            except Exception:
                return v
        return v
    if isinstance(v, list):
        return [serialize_value(item) for item in v]
    if isinstance(v, dict):
        return {k: serialize_value(val) for k, val in v.items()}
    return v

def record_to_dict(rec: asyncpg.Record) -> Dict[str, Any]:
    return {key: serialize_value(rec[key]) for key in rec.keys()}

async def init_db_pool():
    global pool
    pool = await asyncpg.create_pool(
        host=settings.PGHOST,
        port=settings.PGPORT,
        database=settings.PGDATABASE,
        user=settings.PGUSER,
        password=settings.PGPASSWORD,
        min_size=2,
        max_size=15
    )
    print(f"[FastAPI / asyncpg] Connected to PostgreSQL: {settings.PGDATABASE} on port {settings.PGPORT}")

async def close_db_pool():
    global pool
    if pool:
        await pool.close()
        print("[FastAPI / asyncpg] PostgreSQL connection pool closed.")

async def fetch_all(query: str, *args) -> List[Dict[str, Any]]:
    async with pool.acquire() as conn:
        records = await conn.fetch(query, *args)
        return [record_to_dict(r) for r in records]

async def fetch_one(query: str, *args) -> Optional[Dict[str, Any]]:
    async with pool.acquire() as conn:
        record = await conn.fetchrow(query, *args)
        return record_to_dict(record) if record else None

async def fetch_val(query: str, *args) -> Any:
    async with pool.acquire() as conn:
        val = await conn.fetchval(query, *args)
        return serialize_value(val)

async def execute(query: str, *args) -> str:
    async with pool.acquire() as conn:
        return await conn.execute(query, *args)
