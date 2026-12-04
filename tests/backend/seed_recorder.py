"""Recording doubles that let ``app.seed.seed_defaults`` run without Postgres, MinIO or Neo4j.

Used by ``test_seed_data.py`` (permanent unit tests) and by the one-off before/after comparison that proved the
seed refactor did not change a single seeded row.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any
from unittest import mock

_TABLE = re.compile(
    r"^\s*(?:(INSERT)\s+INTO\s+(\w+)|(UPDATE)\s+(\w+)|(SELECT)\b.*?\bFROM\s+(\w+))",
    re.I | re.S,
)


def plain(value: Any) -> Any:
    """Turn psycopg ``Jsonb`` wrappers / tuples into plain JSON-able Python for comparisons."""
    if type(value).__name__ in {"Jsonb", "Json"}:
        return plain(value.obj)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


class RecordingCursor:
    """Minimal psycopg-cursor stand-in that remembers every statement."""

    def __init__(self, existing_users: set[str] | None = None) -> None:
        self.calls: list[tuple[str, str, str, Any]] = []  # (verb, table, normalised-sql, params)
        self.existing_users = existing_users or set()
        self._found = False

    def __enter__(self) -> RecordingCursor:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def execute(self, sql: str, params: Any = None) -> RecordingCursor:
        match = _TABLE.match(sql)
        verb, table = "OTHER", ""
        if match:
            verb, table = next((v.upper(), t) for v, t in zip(match.groups()[::2], match.groups()[1::2]) if v)
        self.calls.append((verb, table, " ".join(sql.split()), plain(params)))
        self._found = verb == "SELECT" and table == "users" and bool(params) and params[0] in self.existing_users
        return self

    def executemany(self, sql: str, seq: Any) -> None:
        for params in seq:
            self.execute(sql, params)

    def fetchone(self) -> tuple[int] | None:
        return (1,) if self._found else None

    def rows(self, verb: str, table: str) -> list[Any]:
        return [p for v, t, _sql, p in self.calls if v == verb and t == table]

    def statements(self, verb: str, table: str) -> list[str]:
        return [s for v, t, s, _p in self.calls if v == verb and t == table]


class _Conn:
    def __init__(self, cur: RecordingCursor) -> None:
        self.cur = cur
        self.commits = 0

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def cursor(self) -> RecordingCursor:
        return self.cur

    def commit(self) -> None:
        self.commits += 1


class FakeNeo4j:
    """Driver double: ``with driver, driver.session() as s: s.run(cypher).consume()``."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def __enter__(self) -> FakeNeo4j:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def session(self) -> FakeNeo4j:
        return self

    def run(self, cypher: str) -> SimpleNamespace:
        self.queries.append(cypher)
        return SimpleNamespace(consume=lambda: None)


DEMO_PASSWORDS = SimpleNamespace(
    DEMO_ADMIN_PASSWORD="", DEMO_USER_PASSWORD="", DEMO_VIEWER_PASSWORD="", DEMO_REVIEWER_PASSWORD=""
)


@contextmanager
def seed_doubles(
    *,
    existing_users: set[str] | None = None,
    neo4j: FakeNeo4j | None = None,
    settings: Any = DEMO_PASSWORDS,
):
    """Patch ``app.seed`` I/O. Yields ``(cursor, conn, put_json_calls, neo4j_driver)``."""
    from app import seed

    cur = RecordingCursor(existing_users)
    conn = _Conn(cur)
    puts: list[tuple[str, str, Any]] = []
    driver = neo4j or FakeNeo4j()
    with (
        mock.patch.object(seed, "get_conn", return_value=conn),
        mock.patch.object(seed, "get_settings", return_value=settings),
        mock.patch.object(seed, "put_json", lambda bucket, key, obj: puts.append((bucket, key, plain(obj)))),
        mock.patch.object(seed, "get_neo4j_driver", return_value=driver),
        mock.patch.object(seed, "hash_password", lambda pw: f"pw-hash::{pw}"),
        mock.patch.object(seed, "hash_api_key", lambda key: f"key-hash::{key}"),
    ):
        yield cur, conn, puts, driver


def run_seed(**kwargs: Any) -> SimpleNamespace:
    """Run ``seed_defaults()`` against the doubles and return everything it did."""
    from app import seed

    with seed_doubles(**kwargs) as (cur, conn, puts, driver):
        seed.seed_defaults()
    return SimpleNamespace(cur=cur, conn=conn, puts=puts, neo4j=driver)
