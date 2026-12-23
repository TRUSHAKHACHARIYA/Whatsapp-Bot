"""
Bring the database schema up to date. Run: python scripts/migrate.py

Same as `alembic upgrade head`, except that it also adopts databases created by
older versions, where the API built the tables itself on startup and Alembic
has no record of them.
"""
import asyncio
import os
import sys

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app.core.config import settings  # noqa: E402


async def existing_tables() -> set[str]:
    engine = create_async_engine(settings.DATABASE_URL)
    try:
        async with engine.connect() as conn:
            return set(await conn.run_sync(lambda c: inspect(c).get_table_names()))
    finally:
        await engine.dispose()


def main() -> None:
    config = Config(os.path.join(ROOT, "alembic.ini"))
    config.set_main_option("script_location", os.path.join(ROOT, "migrations"))
    tables = asyncio.run(existing_tables())
    if "tenants" in tables and "alembic_version" not in tables:
        print("Adopting a database created without Alembic.")
        command.stamp(config, "001_initial")
    command.upgrade(config, "head")
    print("Database is up to date.")


if __name__ == "__main__":
    main()
