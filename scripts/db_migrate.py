"""
Numbered SQL migrations with up/down sections, tracked in schema_migrations.

    python -m scripts.db_migrate status
    python -m scripts.db_migrate up              # apply all pending
    python -m scripts.db_migrate down --steps 1  # roll back the latest
    python -m scripts.db_migrate up --dry-run

Connection comes from the same PG* variables as the app (.env). Each migration runs in
its own transaction. Every migration in db/migrations is add-only; take a pg_dump first
in production (the deploy script does this automatically).
"""
import argparse
import asyncio
import hashlib
import os
import re
import sys
from pathlib import Path

import asyncpg
from dotenv import load_dotenv

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "db" / "migrations"
NAME_RE = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")


def load_migrations():
    out = []
    for f in sorted(MIGRATIONS_DIR.iterdir()):
        m = NAME_RE.match(f.name)
        if not m:
            continue
        text = f.read_text(encoding="utf-8")
        if "-- migrate:up" not in text or "-- migrate:down" not in text:
            raise SystemExit(f"{f.name}: needs '-- migrate:up' and '-- migrate:down' sections")
        up = text.split("-- migrate:up", 1)[1].split("-- migrate:down", 1)[0].strip()
        down = text.split("-- migrate:down", 1)[1].strip()
        out.append({"version": m.group(1), "name": f.stem, "up": up, "down": down,
                    "checksum": hashlib.sha256(up.encode()).hexdigest()})
    return out


async def connect():
    load_dotenv()
    return await asyncpg.connect(
        host=os.getenv("PGHOST", "localhost"), port=int(os.getenv("PGPORT", "5432")),
        database=os.getenv("PGDATABASE", "everest_limo"), user=os.getenv("PGUSER", "postgres"),
        password=os.getenv("PGPASSWORD", ""),
    )


async def ensure_table(conn):
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
          version    varchar(10) PRIMARY KEY,
          name       varchar(200) NOT NULL,
          checksum   varchar(64)  NOT NULL,
          applied_at timestamptz  NOT NULL DEFAULT now()
        );""")


async def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["status", "up", "down"])
    ap.add_argument("--steps", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    migs = load_migrations()
    conn = await connect()
    try:
        await ensure_table(conn)
        applied = {r["version"]: r for r in await conn.fetch("SELECT version, name, checksum FROM schema_migrations")}

        for m in migs:
            r = applied.get(m["version"])
            if r and r["checksum"] != m["checksum"]:
                print(f"WARNING {m['name']}: file changed after it was applied")

        if a.command == "status":
            for m in migs:
                print(f"{'applied' if m['version'] in applied else 'pending':8} {m['name']}")
            return 0

        if a.command == "up":
            pending = [m for m in migs if m["version"] not in applied]
            if not pending:
                print("Nothing to apply.")
            for m in pending:
                print(f"{'would apply' if a.dry_run else 'applying'} {m['name']}")
                if a.dry_run:
                    continue
                async with conn.transaction():
                    await conn.execute(m["up"])
                    await conn.execute("INSERT INTO schema_migrations (version, name, checksum) VALUES ($1,$2,$3)",
                                       m["version"], m["name"], m["checksum"])
            return 0

        done = [m for m in migs if m["version"] in applied][::-1][: a.steps]
        for m in done:
            print(f"{'would roll back' if a.dry_run else 'rolling back'} {m['name']}")
            if a.dry_run:
                continue
            async with conn.transaction():
                await conn.execute(m["down"])
                await conn.execute("DELETE FROM schema_migrations WHERE version = $1", m["version"])
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
