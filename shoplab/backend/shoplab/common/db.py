"""PostgreSQL access. Each ``transaction()`` commits on success and rolls back on error."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from shoplab.common import settings


@cache
def _pool() -> ConnectionPool:
    return ConnectionPool(
        settings.DATABASE_URL, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=True
    )


@contextmanager
def transaction() -> Iterator[Connection]:
    with _pool().connection() as conn:
        yield conn
