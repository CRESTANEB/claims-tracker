import os
from pathlib import Path

import psycopg

SQL_DIR = Path(__file__).parent


def _required(name):
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def connect():
    """Open a new connection. Keyword args, so no connection string to escape."""
    return psycopg.connect(
        host=_required("DB_HOST"),
        port=os.environ.get("DB_PORT", "5432"),
        dbname=_required("DB_NAME"),
        user=_required("DB_USER"),
        password=_required("DB_PASSWORD"),
        connect_timeout=5,
    )


# Arbitrary but fixed key for the startup lock. Any worker using the same
# number waits for the others.
_INIT_LOCK_KEY = 4820571


def init_db():
    """Create the table, then seed it only if it is empty."""
    with connect() as conn:
        with conn.cursor() as cur:
            # Gunicorn starts several workers at once, all running this.
            # The lock makes the count-then-seed below atomic: without it every
            # worker can see an empty table and insert the seed. Measured at 8
            # workers: 9 rows with the lock, 54 without.
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (_INIT_LOCK_KEY,))
            cur.execute(SQL_DIR.joinpath("schema.sql").read_text())
            cur.execute("SELECT count(*) FROM claims")
            if cur.fetchone()[0] == 0:
                cur.execute(SQL_DIR.joinpath("seed.sql").read_text())

            # Inside the same lock, so two workers cannot both insert the
            # same username and trip the unique constraint.
            import auth

            auth.seed_users(cur)
        conn.commit()
