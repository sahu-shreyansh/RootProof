"""PostgreSQL access. Each ``transaction()`` commits on success and rolls back on error.

A database error message can quote the statement and its values, so a customer's name. It is
replaced here, before anything can log it.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from shoplab.common import settings


class DatabaseError(RuntimeError):
    """A failed database call. The message holds the kind of error, no SQL and no values."""


@cache
def _pool() -> ConnectionPool:
    return ConnectionPool(
        settings.DATABASE_URL, min_size=1, max_size=10, kwargs={"row_factory": dict_row}, open=True
    )


@contextmanager
def transaction() -> Iterator[Connection]:
    try:
        with _pool().connection() as conn:
            yield conn
    except psycopg.Error as error:
        message = f"{type(error).__name__} (SQLSTATE {error.sqlstate})"
        # The traceback still leads to the call that failed. The original error is not chained.
        raise DatabaseError(message).with_traceback(error.__traceback__) from None
