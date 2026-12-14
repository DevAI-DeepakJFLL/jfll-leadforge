"""Relational persistence seam abstracting Aurora DSQL and local SQLite read paths."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any


def is_dsql_authoritative(
    db_path: Path | str | None = None,
    *,
    sqlite_env_vars: Sequence[str] = ("LEAD_TRACKER_DB_PATH", "LEAD_TRACKER_PATH"),
) -> bool:
    """Returns True when runtime queries should route to Aurora DSQL instead of local SQLite."""
    if db_path is not None:
        return False
    if any(os.getenv(var) for var in sqlite_env_vars):
        return False
    from src.api import dsql_client

    return bool(dsql_client.is_dsql_enabled())


def bool_literal(value: bool, *, use_dsql: bool) -> str:
    """Returns dialect-appropriate SQL boolean literal ('TRUE'/'FALSE' vs '1'/'0')."""
    if use_dsql:
        return "TRUE" if value else "FALSE"
    return "1" if value else "0"


def fetch_all(
    sql: str,
    params: Sequence[Any] = (),
    *,
    use_dsql: bool,
    sqlite_connect: Callable[[], sqlite3.Connection],
    conn: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """Executes a SELECT query across Aurora DSQL or SQLite and returns normalized dicts."""
    if use_dsql:
        from src.api import dsql_client

        rows = dsql_client.execute_dsql_query(sql, tuple(params), fetch_all=True)
        return [dict(r) for r in (rows or [])]

    should_close = conn is None
    active_conn = conn if conn is not None else sqlite_connect()
    try:
        rows = active_conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]
    finally:
        if should_close:
            active_conn.close()


def fetch_one(
    sql: str,
    params: Sequence[Any] = (),
    *,
    use_dsql: bool,
    sqlite_connect: Callable[[], sqlite3.Connection],
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any] | None:
    """Executes a single-row SELECT query across Aurora DSQL or SQLite."""
    if use_dsql:
        from src.api import dsql_client

        rows = dsql_client.execute_dsql_query(sql, tuple(params), fetch_all=False)
        return dict(rows[0]) if rows else None

    should_close = conn is None
    active_conn = conn if conn is not None else sqlite_connect()
    try:
        row = active_conn.execute(sql, tuple(params)).fetchone()
        return dict(row) if row is not None else None
    finally:
        if should_close:
            active_conn.close()
