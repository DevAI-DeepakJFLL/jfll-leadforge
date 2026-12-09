"""Aurora DSQL Client & Database Abstraction Layer.

Provides high-concurrency distributed SQL connectivity to Amazon Aurora DSQL
with automatic 15-minute IAM auth token generation/caching, connection pooling,
and graceful fallback to local SQLite for offline/testing environments.
"""

from __future__ import annotations

import logging
import os
import random
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from src.api.config import settings

logger = logging.getLogger(__name__)
T = TypeVar("T")


def _has_postgres_driver() -> bool:
    """Checks whether a PostgreSQL driver is installed in the current environment."""
    try:
        import aurora_dsql_psycopg  # noqa: F401
        return True
    except ImportError:
        pass
    try:
        import psycopg  # noqa: F401
        return True
    except ImportError:
        pass
    try:
        import psycopg2  # noqa: F401
        return True
    except ImportError:
        pass
    try:
        import aurora_dsql  # noqa: F401
        return True
    except ImportError:
        pass
    return False


def get_dsql_endpoint() -> str | None:
    """Returns configured DSQL endpoint from environment or settings if set."""
    env_val = os.getenv("DSQL_ENDPOINT")
    if env_val is not None:
        val = env_val.strip()
        return val if val else None
    ep = getattr(settings, "dsql_endpoint", None)
    if ep and str(ep).strip():
        return str(ep).strip()
    return None


def is_dsql_enabled() -> bool:
    """Returns True if Aurora DSQL endpoint is configured, False otherwise."""
    return get_dsql_endpoint() is not None


class DSQLTokenManager:
    """Manages IAM auth tokens for Aurora DSQL with 15-minute token expiry awareness."""

    def __init__(self, ttl_seconds: int = 900, refresh_margin_seconds: int = 60):
        self.ttl_seconds = ttl_seconds
        self.refresh_margin_seconds = refresh_margin_seconds
        self._token: str | None = None
        self._expires_at: float = 0.0
        self._lock = threading.Lock()

    def get_token(
        self,
        endpoint: str | None = None,
        region: str | None = None,
        force_refresh: bool = False,
    ) -> str:
        """Retrieves a cached token or generates a fresh one if expired."""
        with self._lock:
            now = time.time()
            if (
                not force_refresh
                and self._token is not None
                and now < (self._expires_at - self.refresh_margin_seconds)
            ):
                return self._token

            target_endpoint = endpoint or get_dsql_endpoint() or "localhost"
            target_region = region or getattr(settings, "aws_region", "ap-southeast-2")

            self._token = self._generate_token(target_endpoint, target_region)
            self._expires_at = now + self.ttl_seconds
            return self._token

    def _generate_token(self, endpoint: str, region: str) -> str:
        """Calls AWS SDK boto3 to generate Aurora DSQL admin auth token."""
        try:
            import boto3

            client = boto3.client("dsql", region_name=region)
            if hasattr(client, "generate_db_connect_admin_auth_token"):
                token = client.generate_db_connect_admin_auth_token(
                    Hostname=endpoint, Region=region
                )
            elif hasattr(client, "generate_db_connect_auth_token"):
                token = client.generate_db_connect_auth_token(
                    Hostname=endpoint, Region=region
                )
            else:
                raise RuntimeError("boto3 dsql client missing auth token generator method")

            if not isinstance(token, str) or not token.strip():
                raise RuntimeError("boto3 returned an empty Aurora DSQL auth token")
            return token
        except Exception as exc:
            if getattr(settings, "env", "local") == "production" or is_dsql_enabled():
                raise RuntimeError(f"Failed to generate Aurora DSQL IAM auth token: {exc}") from exc
            logger.warning(
                "Could not generate DSQL token via boto3: %s. Using local token.", exc
            )
            return f"dsql-token-{endpoint}-{int(time.time())}"

    def reset(self) -> None:
        """Resets cached token and expiration timestamp."""
        with self._lock:
            self._token = None
            self._expires_at = 0.0


class DSQLConnectionManager:
    """Manages Aurora DSQL database connections and local SQLite fallback."""

    def __init__(
        self,
        token_manager: DSQLTokenManager | None = None,
        conn_ttl_seconds: int = 840,
    ):
        self.token_manager = token_manager or DSQLTokenManager()
        self.conn_ttl_seconds = conn_ttl_seconds
        self._conn: Any = None
        self._conn_created_at: float = 0.0
        self._lock = threading.Lock()
        self._query_lock = threading.RLock()

    def get_connection(self) -> Any:
        """Returns an active DSQL connection or SQLite fallback connection."""
        if not is_dsql_enabled():
            return get_sqlite_connection()

        with self._lock:
            now = time.time()
            # Reuse cached connection if still open and within 15m lifetime
            if self._conn is not None:
                is_closed = getattr(self._conn, "closed", False)
                if callable(is_closed):
                    is_closed = is_closed()
                if not is_closed and (now - self._conn_created_at) < self.conn_ttl_seconds:
                    return self._conn
                self._close_conn_unsafe()

            endpoint = get_dsql_endpoint()
            region = getattr(settings, "aws_region", "ap-southeast-2")
            self._conn = self._create_dsql_connection(endpoint, region)
            self._conn_created_at = now
            return self._conn

    def _create_dsql_connection(self, endpoint: str | None, region: str) -> Any:
        """Attempts connection to Aurora DSQL or falls back to local SQLite outside production."""
        fail_closed = getattr(settings, "env", "local") == "production"
        if not _has_postgres_driver():
            if fail_closed:
                raise RuntimeError("PostgreSQL driver unavailable for Aurora DSQL in production.")
            logger.warning(
                "PostgreSQL driver (psycopg/psycopg2) not available; "
                "falling back to local SQLite connection manager."
            )
            return get_sqlite_connection()

        # 1. Try official aurora_dsql_psycopg if available
        try:
            import aurora_dsql_psycopg as dsql_psycopg

            return dsql_psycopg.connect(f"postgresql://{endpoint}/postgres?user=admin")
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("Failed connecting via aurora_dsql_psycopg: %s; trying psycopg.", exc)

        # 2. Try psycopg with IAM auth token
        try:
            token = self.token_manager.get_token(endpoint, region)
        except Exception as exc:
            if fail_closed:
                raise
            logger.warning("Failed generating DSQL IAM token: %s; falling back to SQLite.", exc)
            return get_sqlite_connection()

        try:
            import psycopg

            return psycopg.connect(
                host=endpoint,
                port=5432,
                dbname="postgres",
                user="admin",
                password=token,
                sslmode="require",
            )
        except ImportError:
            pass
        except Exception as exc:
            if fail_closed:
                raise RuntimeError(f"Aurora DSQL connection failed via psycopg: {exc}") from exc
            logger.warning("Failed connecting via psycopg: %s; falling back to SQLite.", exc)
            return get_sqlite_connection()

        # Try psycopg2
        try:
            import psycopg2

            return psycopg2.connect(
                host=endpoint,
                port=5432,
                dbname="postgres",
                user="admin",
                password=token,
                sslmode="require",
            )
        except ImportError:
            pass
        except Exception as exc:
            if fail_closed:
                raise RuntimeError(f"Aurora DSQL connection failed via psycopg2: {exc}") from exc
            logger.warning("Failed connecting via psycopg2: %s; falling back to SQLite.", exc)
            return get_sqlite_connection()

        # Try aurora_dsql connector
        try:
            import aurora_dsql

            return aurora_dsql.connect(
                host=endpoint,
                region=region,
                user="admin",
            )
        except ImportError:
            pass
        except Exception as exc:
            if fail_closed:
                raise RuntimeError(f"Aurora DSQL connection failed via aurora_dsql: {exc}") from exc
            logger.warning("Failed connecting via aurora_dsql: %s; falling back to SQLite.", exc)
            return get_sqlite_connection()

        if fail_closed:
            raise RuntimeError("No usable Aurora DSQL driver succeeded in production.")
        return get_sqlite_connection()

    def _close_conn_unsafe(self) -> None:
        """Closes cached connection without acquiring lock."""
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception as err:
                logger.debug("Non-critical error closing DSQL connection: %s", err)
            self._conn = None
            self._conn_created_at = 0.0

    def close(self) -> None:
        """Closes any cached connection safely."""
        with self._lock:
            self._close_conn_unsafe()

    def reset(self) -> None:
        """Resets cached connection and token manager."""
        with self._lock:
            self._close_conn_unsafe()
            self.token_manager.reset()


def get_sqlite_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Delegates to existing local SQLite connection manager."""
    from src.api.lead_tracker_db import get_db_connection as get_sqlite_conn

    return get_sqlite_conn(db_path)


_default_manager = DSQLConnectionManager()
_RESET_EPOCH = 0


def get_connection_manager() -> DSQLConnectionManager:
    """Returns the singleton DSQLConnectionManager."""
    return _default_manager


def reset_connection_manager() -> None:
    """Resets the singleton connection manager state."""
    global _RESET_EPOCH
    _RESET_EPOCH += 1
    if _default_manager:
        _default_manager.reset()


def get_connection() -> Any:
    """Returns a database connection: Aurora DSQL if enabled, else SQLite."""
    return get_connection_manager().get_connection()


_ORIGINAL_GET_CONNECTION = get_connection


def get_db_connection() -> Any:
    """Drop-in compatible alias for get_connection()."""
    return get_connection()


_OCC_SQLSTATES = frozenset({"40001", "OC000", "OC001"})
_TRANSPORT_EXC_TYPES = frozenset(
    {
        "operationalerror",
        "interfaceerror",
        "timeouterror",
        "brokenpipeerror",
        "connectionreseterror",
    }
)
_TRANSPORT_MSG_TOKENS = (
    "connection is closed",
    "closed unexpectedly",
    "ssl connection",
    "server closed",
    "broken pipe",
    "connection reset",
    "timed out",
    "timeout",
    "expired",
    "iam token",
    "auth token",
    "token expired",
    "eof",
)


def _extract_sqlstate(exc: Exception) -> str | None:
    """Extracts SQLSTATE / pgcode from DB driver exceptions or their direct cause."""
    for candidate in (exc, getattr(exc, "__cause__", None)):
        if candidate is None:
            continue
        code = getattr(candidate, "sqlstate", None) or getattr(candidate, "pgcode", None)
        if isinstance(code, str) and code.strip():
            return code.strip().upper()
    return None


def _is_occ_conflict_error(exc: Exception) -> bool:
    """Detects Aurora DSQL Optimistic Concurrency Control (OCC) / serialization conflicts."""
    code = _extract_sqlstate(exc)
    if code in _OCC_SQLSTATES:
        return True
    if "serializationfailure" in type(exc).__name__.lower():
        return True
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in (
            "40001",
            "oc000",
            "oc001",
            "serializationfailure",
            "serialization failure",
            "could not serialize access",
            "schema has changed",
        )
    )


def _is_connection_or_transport_error(exc: Exception) -> bool:
    """Detects closed/expired DSQL sockets or auth errors (excluding OCC and SQL errors)."""
    if _is_occ_conflict_error(exc):
        return False
    code = _extract_sqlstate(exc)
    if code and code.startswith(("08", "57P")):
        return True
    if type(exc).__name__.lower() in _TRANSPORT_EXC_TYPES:
        return True
    msg = str(exc).lower()
    return any(token in msg for token in _TRANSPORT_MSG_TOKENS)


def _is_transient_dsql_error(exc: Exception) -> bool:
    """Detects transient Aurora DSQL errors eligible for retry (OCC conflicts and transport loss)."""
    return _is_occ_conflict_error(exc) or _is_connection_or_transport_error(exc)


def _fetch_pg_cursor(
    cur: Any,
    pg_sql: str,
    params: tuple | list | dict | None,
    fetch_all: bool,
) -> list[dict[str, Any]]:
    cur.execute(pg_sql, params or ())
    if cur.description is None:
        return []
    colnames = [desc[0] for desc in cur.description]
    if fetch_all:
        rows = cur.fetchall()
    else:
        one = cur.fetchone()
        rows = [one] if one is not None else []
    result: list[dict[str, Any]] = []
    for r in rows:
        if r is None:
            continue
        if isinstance(r, dict):
            result.append(r)
        else:
            result.append(dict(zip(colnames, r)))
    return result


def _execute_on_connection(
    conn: Any,
    sql: str,
    params: tuple | list | dict | None = None,
    fetch_all: bool = True,
) -> list[dict[str, Any]]:
    """Executes a SQL statement on SQLite or Postgres without managing transaction boundaries."""
    if isinstance(conn, sqlite3.Connection):
        cur = conn.execute(sql, params or ())
        if cur.description is not None:
            if fetch_all:
                rows = cur.fetchall()
            else:
                one = cur.fetchone()
                rows = [one] if one is not None else []
            return [dict(r) for r in rows if r is not None]
        return []

    pg_sql = sql.replace("?", "%s") if "?" in sql else sql
    cursor_obj = conn.cursor()
    if hasattr(cursor_obj, "__enter__") and hasattr(cursor_obj, "__exit__"):
        with cursor_obj as cur:
            return _fetch_pg_cursor(cur, pg_sql, params, fetch_all)
    try:
        return _fetch_pg_cursor(cursor_obj, pg_sql, params, fetch_all)
    finally:
        if hasattr(cursor_obj, "close") and callable(cursor_obj.close):
            cursor_obj.close()


def _exec_pg_control(conn: Any, stmt: str) -> None:
    """Executes a transaction control statement (BEGIN/COMMIT/ROLLBACK) on autocommit Postgres conns."""
    cursor_obj = conn.cursor()
    if hasattr(cursor_obj, "__enter__") and hasattr(cursor_obj, "__exit__"):
        with cursor_obj as cur:
            cur.execute(stmt)
    else:
        try:
            cursor_obj.execute(stmt)
        finally:
            if hasattr(cursor_obj, "close") and callable(cursor_obj.close):
                cursor_obj.close()


class DSQLTransaction:
    """Single-transaction executor passed to callbacks in run_dsql_transaction()."""

    def __init__(self, conn: Any, *, is_sqlite: bool) -> None:
        self.connection = conn
        self.is_sqlite = is_sqlite

    def execute(
        self,
        sql: str,
        params: tuple | list | dict | None = None,
        fetch_all: bool = True,
    ) -> list[dict[str, Any]]:
        """Executes a SQL statement inside the active transaction without auto-committing."""
        return _execute_on_connection(self.connection, sql, params=params, fetch_all=fetch_all)

    def __call__(
        self,
        sql: str,
        params: tuple | list | dict | None = None,
        fetch_all: bool = True,
    ) -> list[dict[str, Any]]:
        return self.execute(sql, params=params, fetch_all=fetch_all)


def _run_with_dsql_retries(
    callback: Callable[[Any, bool], T],
    *,
    max_retries: int = 3,
    explicit_tx: bool = False,
) -> T:
    """Acquires connection inside _query_lock and retries OCC / transport failures."""
    retries = max(0, int(max_retries))
    was_direct_sqlite = (not is_dsql_enabled()) and (get_connection is _ORIGINAL_GET_CONNECTION)
    mgr = get_connection_manager()

    with mgr._query_lock:
        for attempt in range(retries + 1):
            active_conn = get_connection()
            is_sqlite = isinstance(active_conn, sqlite3.Connection)
            should_close_sqlite = (
                is_sqlite
                and was_direct_sqlite
                and (active_conn is not getattr(mgr, "_conn", None))
            )
            use_explicit_pg_tx = (
                (not is_sqlite)
                and explicit_tx
                and (getattr(active_conn, "autocommit", False) is True)
            )
            try:
                if is_sqlite:
                    if explicit_tx and not active_conn.in_transaction:
                        active_conn.execute("BEGIN")
                    result = callback(active_conn, True)
                    if explicit_tx or active_conn.in_transaction:
                        active_conn.commit()
                    return result

                if use_explicit_pg_tx:
                    _exec_pg_control(active_conn, "BEGIN")
                result = callback(active_conn, False)
                if use_explicit_pg_tx:
                    _exec_pg_control(active_conn, "COMMIT")
                elif hasattr(active_conn, "commit"):
                    active_conn.commit()
                return result
            except Exception as exc:
                try:
                    if use_explicit_pg_tx:
                        _exec_pg_control(active_conn, "ROLLBACK")
                    elif hasattr(active_conn, "rollback"):
                        active_conn.rollback()
                except Exception as rb_err:
                    logger.debug("Non-critical DSQL rollback notice: %s", rb_err)

                is_occ = _is_occ_conflict_error(exc)
                is_transport = _is_connection_or_transport_error(exc)
                if is_sqlite:
                    is_sqlite_lock = (
                        type(exc).__name__.lower() == "operationalerror"
                        and "locked" in str(exc).lower()
                    )
                    should_retry = is_occ or is_sqlite_lock
                    should_reset_mgr = False
                    should_close_mgr = False
                else:
                    should_retry = is_occ or is_transport
                    should_reset_mgr = is_transport
                    should_close_mgr = is_transport

                if should_retry and attempt < retries:
                    if should_reset_mgr:
                        logger.warning(
                            "Transient Aurora DSQL transport error (%s); refreshing token and retrying (%d/%d).",
                            exc,
                            attempt + 1,
                            retries,
                        )
                        mgr.reset()
                    else:
                        logger.warning(
                            "Aurora DSQL OCC/transient conflict (%s); rolling back and retrying (%d/%d).",
                            exc,
                            attempt + 1,
                            retries,
                        )
                    delay = min(0.5, 0.05 * (2**attempt)) + random.uniform(0.0, 0.02)
                    time.sleep(delay)
                    continue

                if should_close_mgr:
                    mgr.close()
                raise
            finally:
                if should_close_sqlite:
                    try:
                        active_conn.close()
                    except Exception as close_err:
                        logger.debug("Non-critical error closing SQLite connection: %s", close_err)

    raise RuntimeError("Unreachable retry loop termination")


def run_dsql_transaction(
    fn: Callable[[DSQLTransaction], T],
    max_retries: int = 3,
) -> T:
    """Executes a multi-statement callback inside a single DSQL/SQLite transaction with OCC retry."""
    return _run_with_dsql_retries(
        lambda conn, is_sqlite: fn(DSQLTransaction(conn, is_sqlite=is_sqlite)),
        max_retries=max_retries,
        explicit_tx=True,
    )


def execute_dsql_query(
    sql: str,
    params: tuple | list | dict | None = None,
    fetch_all: bool = True,
    max_retries: int = 3,
) -> list[dict[str, Any]]:
    """Executes a SQL query on Aurora DSQL or fallback SQLite, returning row dicts."""
    return _run_with_dsql_retries(
        lambda conn, _is_sqlite: _execute_on_connection(conn, sql, params=params, fetch_all=fetch_all),
        max_retries=max_retries,
        explicit_tx=False,
    )


def init_dsql_schema() -> None:
    """Initializes tables and indexes in DSQL if enabled, or SQLite if fallback."""
    if is_dsql_enabled():
        try:
            from src.api.dsql_schema import (
                DSQL_INDEXES_DDL,
                DSQL_TABLES_DDL,
                _ensure_pg_tracker_columns,
                _ensure_sqlite_tracker_columns,
            )

            for ddl in DSQL_TABLES_DDL:
                execute_dsql_query(ddl)
            conn = get_connection()
            is_sqlite = isinstance(conn, sqlite3.Connection)
            if is_sqlite:
                _ensure_sqlite_tracker_columns(conn)
                if conn.in_transaction:
                    conn.commit()
            else:
                _ensure_pg_tracker_columns(execute_dsql_query)
            use_async_index = not is_sqlite
            for idx_ddl in DSQL_INDEXES_DDL:
                stmt = (
                    idx_ddl.replace("CREATE INDEX IF NOT EXISTS ", "CREATE INDEX ASYNC IF NOT EXISTS ")
                    if use_async_index
                    else idx_ddl
                )
                execute_dsql_query(stmt)
            logger.info("Aurora DSQL schema initialized successfully.")
        except ImportError:
            logger.warning(
                "dsql_schema module not yet available; skipping DSQL DDL initialization."
            )
    else:
        from src.api.lead_tracker_db import init_db

        init_db()
        logger.info("Local SQLite schema initialized successfully.")
