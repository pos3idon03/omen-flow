"""Execute a SQL migration against Supabase.

Usage:
    python run_migration.py <path-to-sql-file>

Requires CHECKPOINT_DB_URI environment variable to be set.
"""

import os
import sys


_MIGRATIONS_DIR = os.path.realpath(os.path.dirname(__file__))


def _validate_sql_path(raw_path: str) -> str:
    """Resolve the SQL file path and ensure it lives under the migrations directory."""
    resolved = os.path.realpath(raw_path)
    if not resolved.startswith(_MIGRATIONS_DIR + os.sep) and resolved != _MIGRATIONS_DIR:
        print(f"ERROR: SQL file must reside under {_MIGRATIONS_DIR}")
        sys.exit(1)
    if not resolved.endswith(".sql"):
        print("ERROR: Only .sql files are allowed")
        sys.exit(1)
    return resolved


def main() -> None:
    try:
        import psycopg2
    except ImportError:
        print("ERROR: psycopg2 not installed. Run: pip install psycopg2-binary")
        sys.exit(1)

    conn_str = os.getenv("CHECKPOINT_DB_URI", "")
    if not conn_str:
        print("ERROR: CHECKPOINT_DB_URI not set")
        sys.exit(1)

    if len(sys.argv) < 2:
        print("Usage: python run_migration.py <path-to-sql-file>")
        sys.exit(1)

    sql_path = _validate_sql_path(sys.argv[1])

    print(f"Reading SQL file: {sql_path}")
    with open(sql_path, "r") as f:
        sql = f.read()

    print("Connecting to Supabase PostgreSQL...")
    conn = psycopg2.connect(conn_str)
    conn.autocommit = True
    cur = conn.cursor()

    print("Executing migration...")
    cur.execute(sql)

    print("Verifying public tables...")
    cur.execute("""
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public'
        ORDER BY table_name;
    """)
    tables = [row[0] for row in cur.fetchall()]
    print(f"Tables found: {tables}")

    cur.close()
    conn.close()
    print("Migration completed successfully!")


if __name__ == "__main__":
    main()
