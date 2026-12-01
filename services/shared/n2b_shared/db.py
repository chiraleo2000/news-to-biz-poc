from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from importlib import resources
from typing import Any, LiteralString, cast

import psycopg
from psycopg.cursor import Cursor
from psycopg.rows import dict_row

from .config import get_settings

# Runtime uses dict_row; annotate Connection so fetchone/fetchall are dict rows for type checkers.
DbConn = psycopg.Connection[dict[str, Any]]
DbRow = dict[str, Any]
DbCursor = Cursor[DbRow]


@contextmanager
def get_conn(autocommit: bool = False) -> Generator[DbConn, None, None]:
    settings = get_settings()
    conn = cast(
        DbConn,
        psycopg.connect(
            settings.POSTGRES_URL,
            autocommit=autocommit,
            row_factory=dict_row,
        ),
    )
    try:
        yield conn
    finally:
        conn.close()


def require_row(row: DbRow | None, *, what: str = "row") -> DbRow:
    """Narrow fetchone() results that are expected to always exist (e.g. RETURNING / COUNT)."""
    if row is None:
        raise RuntimeError(f"expected database {what}")
    return row


def fetch_count(cur: DbCursor) -> int:
    """Read `COUNT(*) AS cnt` (or similar) from the current result set."""
    return int(require_row(cur.fetchone(), what="count")["cnt"])


def run_migrations() -> list[str]:
    applied: list[str] = []
    mig_pkg = resources.files("n2b_shared").joinpath("migrations")
    sql_files = sorted(
        [p for p in mig_pkg.iterdir() if p.name.endswith(".sql")],
        key=lambda p: p.name,
    )
    with get_conn(autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    filename TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
        )
        for sql_file in sql_files:
            cur.execute(
                "SELECT 1 FROM schema_migrations WHERE filename = %s",
                (sql_file.name,),
            )
            if cur.fetchone():
                continue
            sql_text = sql_file.read_text(encoding="utf-8")
            cur.execute(cast(LiteralString, sql_text))
            cur.execute(
                "INSERT INTO schema_migrations (filename) VALUES (%s) ON CONFLICT DO NOTHING",
                (sql_file.name,),
            )
            applied.append(sql_file.name)
    return applied
