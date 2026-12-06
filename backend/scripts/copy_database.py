"""Copy every SignGuard row from one PostgreSQL database to another (e.g. Render -> Neon).

Usage (from backend/):  .venv\\Scripts\\python scripts/copy_database.py
It asks for both connection strings without showing them. The source is only read. The target must
be empty: it is brought to the newest schema with the app's own migrations, then filled in one
transaction, so a failure leaves it empty. Row counts are compared at the end.
"""
import getpass
import os
import sys
from pathlib import Path

from sqlalchemy import func, select, text


def ask(prompt: str) -> str:
    value = getpass.getpass(prompt).strip()
    if not value.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        sys.exit("That doesn't look like a postgresql:// connection string. Nothing was changed.")
    return value


def main() -> int:
    source_url = ask("Source (Render) connection string: ")
    target_url = ask("Target (Neon) connection string: ")
    os.environ["DATABASE_URL"] = target_url  # the app's engine and migrations then use the target
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from app import migrate, models  # noqa: F401  (models registers every table)
    from app.config import normalize_database_url
    from app.db import Base, engine as target, make_engine

    source = make_engine(normalize_database_url(source_url))
    head = migrate.head_revision()
    at = migrate.current_revision(source)
    if at != head:
        print(f"The source database is at {at}, but this code needs {head}. Nothing was changed.")
        return 1

    tables = Base.metadata.sorted_tables  # parents before children
    with target.connect() as c:
        existing = set(c.dialect.get_table_names(c))
        busy = [t.name for t in tables if t.name in existing and c.execute(select(func.count()).select_from(t)).scalar()]
    if busy:
        print(f"The target already has rows in: {', '.join(busy)}. Use an empty database. Nothing was changed.")
        return 1

    print(f"Creating the schema on the target ({head})...")
    migrate.upgrade(target)

    counts = {}
    with source.connect() as src, target.begin() as dst:
        for t in tables:
            rows = [dict(r._mapping) for r in src.execute(select(t))]
            for i in range(0, len(rows), 500):
                dst.execute(t.insert(), rows[i:i + 500])
            counts[t.name] = len(rows)
            print(f"  {t.name}: {len(rows)}")
        # New rows must get ids after the copied ones.
        for t in tables:
            for col in t.primary_key.columns:
                if col.autoincrement is True or (col.autoincrement == "auto" and col.type.python_type is int):
                    dst.execute(text(
                        f"SELECT setval(pg_get_serial_sequence('\"{t.name}\"', '{col.name}'), "
                        f"COALESCE((SELECT MAX(\"{col.name}\") FROM \"{t.name}\"), 1), "
                        f"(SELECT MAX(\"{col.name}\") FROM \"{t.name}\") IS NOT NULL) "
                        f"WHERE pg_get_serial_sequence('\"{t.name}\"', '{col.name}') IS NOT NULL"
                    ))

    with target.connect() as c:
        wrong = {t.name: (counts[t.name], n) for t in tables
                 if (n := c.execute(select(func.count()).select_from(t)).scalar()) != counts[t.name]}
    if wrong:
        print(f"ROW COUNTS DIFFER (source, target): {wrong}")
        return 1
    print(f"Done: {sum(counts.values())} rows in {len(tables)} tables copied; counts match. Schema {migrate.current_revision(target)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
