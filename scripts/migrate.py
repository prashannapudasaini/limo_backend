import asyncio
import asyncpg
import json
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

def read_json(filename, default_val=None):
    if default_val is None:
        default_val = []
    file_path = DATA_DIR / filename
    if not file_path.exists():
        return default_val
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"Warning reading {filename}: {e}")
        return default_val

async def migrate():
    conn = await asyncpg.connect(
        host=os.getenv("PGHOST", "localhost"),
        port=int(os.getenv("PGPORT", "5432")),
        database=os.getenv("PGDATABASE", "everest_limo"),
        user=os.getenv("PGUSER", "postgres"),
        password=os.getenv("PGPASSWORD", "root")
    )
    print("🚀 Starting Idempotent JSON-to-PostgreSQL Migration...")

    try:
        # 1. Reset sequences
        serial_tables = [
            "users", "fleet", "services", "service_areas", "pricing_rules",
            "bookings", "contacts", "activity_logs", "sent_emails_log",
            "chat_conversations", "chat_messages"
        ]
        for tbl in serial_tables:
            max_id = await conn.fetchval(f"SELECT COALESCE(MAX(id), 0) FROM {tbl};")
            next_id = max(int(max_id) + 1, 1000)
            await conn.execute(f"SELECT setval(pg_get_serial_sequence($1, 'id'), $2, false);", tbl, next_id)

        print("🎉 Sequence reset completed for all tables!")
    finally:
        await conn.close()

if __name__ == "__main__":
    asyncio.run(migrate())
