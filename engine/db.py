import os

import psycopg

MIGRATIONS = os.path.join(os.path.dirname(__file__), "..", "db", "migrations")
GRANTS = os.path.join(os.path.dirname(__file__), "..", "db", "grants.sql")


def connect(url=None):
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is not set")
    # autocommit: every write goes through an explicit `with conn.transaction()` block
    return psycopg.connect(url, connect_timeout=30, autocommit=True)


def migrate(conn):
    """Apply db/migrations/*.sql that haven't run yet, each in its own transaction."""
    with conn.transaction():
        conn.execute("""create table if not exists schema_migrations (
            version text primary key, applied_at timestamptz not null default now())""")
    done = {r[0] for r in conn.execute("select version from schema_migrations")}
    for name in sorted(f for f in os.listdir(MIGRATIONS) if f.endswith(".sql")):
        if name in done:
            continue
        with open(os.path.join(MIGRATIONS, name), encoding="utf-8") as f:
            sql = f.read()
        with conn.transaction():
            conn.execute(sql)
            conn.execute("insert into schema_migrations (version) values (%s)", (name,))
        print(f"[migrate] applied {name}")
    with open(GRANTS, encoding="utf-8") as f, conn.transaction():
        conn.execute(f.read())


def main():
    with connect() as conn:
        migrate(conn)
    print("[migrate] up to date")


if __name__ == "__main__":
    main()
