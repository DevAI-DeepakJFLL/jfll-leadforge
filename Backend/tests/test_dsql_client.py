import time
from unittest.mock import MagicMock, patch

import pytest

from src.api.config import settings
from src.api.dsql_client import (
    DSQLConnectionManager,
    DSQLTokenManager,
    execute_dsql_query,
    get_connection,
    get_db_connection,
    is_dsql_enabled,
    reset_connection_manager,
)


@pytest.fixture(autouse=True)
def cleanup_dsql_state(monkeypatch):
    """Ensure clean state before and after each test."""
    reset_connection_manager()
    yield
    reset_connection_manager()


def test_dsql_disabled_by_default_in_local_env(monkeypatch):
    """When DSQL_ENDPOINT is not set, is_dsql_enabled() must return False."""
    monkeypatch.delenv("DSQL_ENDPOINT", raising=False)
    # Also patch settings if it was loaded with something
    monkeypatch.setattr(settings, "dsql_endpoint", None)
    assert is_dsql_enabled() is False


def test_dsql_enabled_when_endpoint_provided(monkeypatch):
    """When DSQL_ENDPOINT is provided, is_dsql_enabled() must return True."""
    endpoint = "test-cluster.dsql.ap-southeast-2.on.aws"
    monkeypatch.setenv("DSQL_ENDPOINT", endpoint)
    monkeypatch.setattr(settings, "dsql_endpoint", endpoint)
    assert is_dsql_enabled() is True


def test_sqlite_fallback_connection_when_dsql_disabled(monkeypatch):
    """When DSQL is disabled, get_connection() returns a valid SQLite connection."""
    monkeypatch.delenv("DSQL_ENDPOINT", raising=False)
    monkeypatch.setattr(settings, "dsql_endpoint", None)
    
    conn = get_connection()
    assert conn is not None
    # Verify it can execute standard SQLite queries
    cursor = conn.execute("SELECT 1 AS status")
    row = cursor.fetchone()
    assert row["status"] == 1
    conn.close()


def test_get_db_connection_alias_matches_get_connection(monkeypatch):
    """get_db_connection() should be an alias/interface compatible with existing callers."""
    monkeypatch.delenv("DSQL_ENDPOINT", raising=False)
    monkeypatch.setattr(settings, "dsql_endpoint", None)
    
    conn = get_db_connection()
    assert conn is not None
    cursor = conn.execute("SELECT 'ok' AS val")
    assert cursor.fetchone()["val"] == "ok"
    conn.close()


def test_token_manager_generates_and_caches_token():
    """DSQLTokenManager generates a token and reuses it until near expiry."""
    token_mgr = DSQLTokenManager(ttl_seconds=900, refresh_margin_seconds=60)
    
    with patch.object(token_mgr, "_generate_token", return_value="mock-token-abc-123") as mock_gen:
        token1 = token_mgr.get_token(endpoint="test.dsql.on.aws", region="ap-southeast-2")
        assert token1 == "mock-token-abc-123"
        assert mock_gen.call_count == 1
        
        # Second call within TTL should return cached token without calling generator
        token2 = token_mgr.get_token(endpoint="test.dsql.on.aws", region="ap-southeast-2")
        assert token2 == "mock-token-abc-123"
        assert mock_gen.call_count == 1


def test_token_manager_renews_token_after_expiry():
    """DSQLTokenManager generates a new token once token expires past TTL buffer."""
    token_mgr = DSQLTokenManager(ttl_seconds=900, refresh_margin_seconds=60)
    
    with patch.object(token_mgr, "_generate_token", side_effect=["initial-token", "renewed-token"]) as mock_gen:
        token1 = token_mgr.get_token(endpoint="test.dsql.on.aws", region="ap-southeast-2")
        assert token1 == "initial-token"
        assert mock_gen.call_count == 1
        
        # Fast forward time past expiry (now + 850 seconds >= 900 - 60)
        with patch("time.time", return_value=time.time() + 850):
            token2 = token_mgr.get_token(endpoint="test.dsql.on.aws", region="ap-southeast-2")
            assert token2 == "renewed-token"
            assert mock_gen.call_count == 2


def test_token_manager_force_refresh():
    """force_refresh=True generates a new token immediately even if cached."""
    token_mgr = DSQLTokenManager(ttl_seconds=900, refresh_margin_seconds=60)
    
    with patch.object(token_mgr, "_generate_token", side_effect=["token-1", "token-2"]) as mock_gen:
        t1 = token_mgr.get_token(endpoint="test.dsql.on.aws", region="ap-southeast-2")
        assert t1 == "token-1"
        
        t2 = token_mgr.get_token(endpoint="test.dsql.on.aws", region="ap-southeast-2", force_refresh=True)
        assert t2 == "token-2"
        assert mock_gen.call_count == 2


def test_dsql_connection_caching_and_expiry(monkeypatch):
    """Connection manager caches connection and closes/reconnects when expired."""
    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")
    
    mgr = DSQLConnectionManager()
    mock_conn_1 = MagicMock()
    mock_conn_1.closed = False
    mock_conn_2 = MagicMock()
    mock_conn_2.closed = False
    
    with patch.object(mgr, "_create_dsql_connection", side_effect=[mock_conn_1, mock_conn_2]):
        c1 = mgr.get_connection()
        assert c1 == mock_conn_1
        
        # Immediate next call returns cached connection
        c2 = mgr.get_connection()
        assert c2 == mock_conn_1
        
        # Simulate time advancing 15 minutes (900 seconds)
        mgr._conn_created_at = time.time() - 950
        c3 = mgr.get_connection()
        assert c3 == mock_conn_2
        mock_conn_1.close.assert_called_once()


def test_dsql_fallback_when_postgres_driver_missing_in_local_dev(monkeypatch):
    """When DSQL_ENDPOINT is set but postgres drivers are not installed locally, fallback to SQLite."""
    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")
    
    mgr = DSQLConnectionManager()
    with patch("src.api.dsql_client._has_postgres_driver", return_value=False):
        conn = mgr.get_connection()
        assert conn is not None
        # Should be SQLite fallback connection
        cur = conn.execute("SELECT 'fallback_ok' AS res")
        assert cur.fetchone()["res"] == "fallback_ok"
        conn.close()


def test_execute_dsql_query_helper(monkeypatch):
    """execute_dsql_query correctly runs queries and returns dict results."""
    monkeypatch.delenv("DSQL_ENDPOINT", raising=False)
    monkeypatch.setattr(settings, "dsql_endpoint", None)
    
    results = execute_dsql_query("SELECT 42 AS num, 'hello' AS text")
    assert len(results) == 1
    assert results[0]["num"] == 42
    assert results[0]["text"] == "hello"


def test_execute_dsql_query_psycopg_with_row_factory_not_misclassified(monkeypatch):
    """Postgres connections exposing row_factory must use Postgres cursor path and commit SELECTs."""
    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")

    fake_cur = MagicMock()
    fake_cur.description = [("id",), ("name",)]
    fake_cur.fetchall.return_value = [(7, "Acme Corp")]

    fake_cur_ctx = MagicMock()
    fake_cur_ctx.__enter__.return_value = fake_cur
    fake_cur_ctx.__exit__.return_value = False

    fake_pg_conn = MagicMock()
    fake_pg_conn.row_factory = None
    fake_pg_conn.cursor.return_value = fake_cur_ctx

    with patch("src.api.dsql_client.get_connection", return_value=fake_pg_conn):
        rows = execute_dsql_query("SELECT id, name FROM leads WHERE id = ?", (7,))

    assert rows == [{"id": 7, "name": "Acme Corp"}]
    fake_cur.execute.assert_called_once_with("SELECT id, name FROM leads WHERE id = %s", (7,))
    fake_pg_conn.commit.assert_called_once()


def test_execute_dsql_query_retries_once_on_transient_closed_connection(monkeypatch):
    """Stale warm-Lambda DSQL connections should trigger a single token reset and reconnect retry."""
    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")

    stale_cur = MagicMock()
    stale_cur.execute.side_effect = RuntimeError("SSL connection has been closed unexpectedly")
    stale_ctx = MagicMock()
    stale_ctx.__enter__.return_value = stale_cur
    stale_ctx.__exit__.return_value = False
    stale_conn = MagicMock()
    stale_conn.cursor.return_value = stale_ctx

    fresh_cur = MagicMock()
    fresh_cur.description = [("ok",)]
    fresh_cur.fetchall.return_value = [(1,)]
    fresh_ctx = MagicMock()
    fresh_ctx.__enter__.return_value = fresh_cur
    fresh_ctx.__exit__.return_value = False
    fresh_conn = MagicMock()
    fresh_conn.cursor.return_value = fresh_ctx

    with patch("src.api.dsql_client.get_connection", side_effect=[stale_conn, fresh_conn]):
        rows = execute_dsql_query("SELECT 1 AS ok")

    assert rows == [{"ok": 1}]
    fresh_cur.execute.assert_called_once_with("SELECT 1 AS ok", ())


def test_token_manager_raises_instead_of_caching_fake_token_on_boto3_error_in_prod(monkeypatch):
    """In production or when DSQL is enabled, boto3 failures must raise RuntimeError and never cache dummy tokens."""
    token_mgr = DSQLTokenManager(ttl_seconds=900, refresh_margin_seconds=60)

    # 1. Production mode with boto3 error -> raises and leaves cache empty
    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.delenv("DSQL_ENDPOINT", raising=False)
    monkeypatch.setattr(settings, "dsql_endpoint", None)

    with (
        patch("boto3.client", side_effect=RuntimeError("NoCredentialsError")),
        pytest.raises(RuntimeError),
    ):
        token_mgr.get_token(endpoint="prod.dsql.ap-southeast-2.on.aws", region="ap-southeast-2")

    assert token_mgr._token is None
    assert token_mgr._expires_at == 0.0

    # 2. Non-prod with DSQL_ENDPOINT configured -> still raises instead of returning dsql-token-...
    monkeypatch.setattr(settings, "env", "local")
    monkeypatch.setenv("DSQL_ENDPOINT", "staging.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "staging.dsql.ap-southeast-2.on.aws")

    with (
        patch("boto3.client", side_effect=RuntimeError("STS unavailable")),
        pytest.raises(RuntimeError),
    ):
        token_mgr.get_token(endpoint="staging.dsql.ap-southeast-2.on.aws", region="ap-southeast-2")

    assert token_mgr._token is None

    # 3. Subsequent working boto3 call recovers cleanly because nothing fake was cached
    fake_client = MagicMock()
    fake_client.generate_db_connect_admin_auth_token.return_value = "real-iam-token-xyz"
    with patch("boto3.client", return_value=fake_client):
        tok = token_mgr.get_token(endpoint="staging.dsql.ap-southeast-2.on.aws", region="ap-southeast-2")
    assert tok == "real-iam-token-xyz"


def test_connection_manager_refreshes_connection_at_840s_margin(monkeypatch):
    """Cached DSQL connections must expire at 840s (60s margin under 900s IAM token TTL)."""
    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")

    mgr = DSQLConnectionManager()
    assert mgr.conn_ttl_seconds == 840

    mock_conn_1 = MagicMock()
    mock_conn_1.closed = False
    mock_conn_2 = MagicMock()
    mock_conn_2.closed = False

    with patch.object(mgr, "_create_dsql_connection", side_effect=[mock_conn_1, mock_conn_2]):
        c1 = mgr.get_connection()
        assert c1 is mock_conn_1
        # At 850s (<900s, >=840s), connection must be rotated proactively
        mgr._conn_created_at = time.time() - 850
        c2 = mgr.get_connection()
        assert c2 is mock_conn_2
        mock_conn_1.close.assert_called_once()


def test_execute_dsql_query_does_not_close_pool_on_sql_syntax_or_constraint_error(monkeypatch):
    """SQL syntax or constraint errors must rollback and raise without closing/resetting the healthy pool."""
    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")

    class UniqueViolation(Exception):
        sqlstate = "23505"

    fake_cur = MagicMock()
    fake_cur.execute.side_effect = UniqueViolation("duplicate key value violates unique constraint")
    fake_ctx = MagicMock()
    fake_ctx.__enter__.return_value = fake_cur
    fake_ctx.__exit__.return_value = False
    fake_pg_conn = MagicMock()
    fake_pg_conn.cursor.return_value = fake_ctx

    mgr = MagicMock()
    import threading
    mgr._query_lock = threading.RLock()
    mgr._conn = fake_pg_conn

    with (
        patch("src.api.dsql_client.get_connection_manager", return_value=mgr),
        patch("src.api.dsql_client.get_connection", return_value=fake_pg_conn) as mock_get_conn,
        pytest.raises(UniqueViolation),
    ):
        execute_dsql_query("INSERT INTO lead_tracker_items (id) VALUES (?)", ("dup_1",))

    assert mock_get_conn.call_count == 1
    fake_pg_conn.rollback.assert_called_once()
    mgr.close.assert_not_called()
    mgr.reset.assert_not_called()


def test_execute_dsql_query_acquires_connection_inside_query_lock(monkeypatch):
    """get_connection() must be invoked while holding mgr._query_lock so concurrent callers see recovered connections."""
    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")

    fake_cur = MagicMock()
    fake_cur.description = [("ok",)]
    fake_cur.fetchall.return_value = [(1,)]
    fake_ctx = MagicMock()
    fake_ctx.__enter__.return_value = fake_cur
    fake_ctx.__exit__.return_value = False
    fake_conn = MagicMock()
    fake_conn.cursor.return_value = fake_ctx

    from src.api.dsql_client import get_connection_manager

    mgr = get_connection_manager()
    lock_held_during_get_conn = []

    def tracking_get_conn():
        import threading

        acquired_by_other: list[bool] = []

        def try_acquire():
            ok = mgr._query_lock.acquire(blocking=False)
            if ok:
                mgr._query_lock.release()
            acquired_by_other.append(ok)

        t = threading.Thread(target=try_acquire)
        t.start()
        t.join()
        lock_held_during_get_conn.append(acquired_by_other == [False])
        return fake_conn

    with patch("src.api.dsql_client.get_connection", side_effect=tracking_get_conn):
        rows = execute_dsql_query("SELECT 1 AS ok")

    assert rows == [{"ok": 1}]
    assert lock_held_during_get_conn == [True]


def test_execute_and_run_dsql_transaction_retries_on_occ_40001(monkeypatch):
    """Both execute_dsql_query and run_dsql_transaction must rollback, backoff, and replay on OCC 40001/OC000/OC001."""
    from src.api.dsql_client import run_dsql_transaction

    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")

    class SerializationFailure(Exception):
        def __init__(self, msg: str, sqlstate: str = "40001"):
            super().__init__(msg)
            self.sqlstate = sqlstate

    # 1. execute_dsql_query fails twice with SQLSTATE 40001 and succeeds on 3rd attempt
    exec_attempts = {"count": 0}

    def exec_side_effect(sql, params=()):
        exec_attempts["count"] += 1
        if exec_attempts["count"] <= 2:
            raise SerializationFailure("could not serialize access due to concurrent update", "40001")

    cur1 = MagicMock()
    cur1.description = [("ok",)]
    cur1.fetchall.return_value = [(1,)]
    cur1.execute.side_effect = exec_side_effect
    ctx1 = MagicMock()
    ctx1.__enter__.return_value = cur1
    ctx1.__exit__.return_value = False
    conn1 = MagicMock()
    conn1.cursor.return_value = ctx1

    with (
        patch("src.api.dsql_client.get_connection", return_value=conn1),
        patch("src.api.dsql_client.time.sleep") as mock_sleep,
    ):
        rows = execute_dsql_query("SELECT 1 AS ok")

    assert rows == [{"ok": 1}]
    assert exec_attempts["count"] == 3
    assert conn1.rollback.call_count == 2
    assert conn1.commit.call_count == 1
    assert mock_sleep.call_count == 2

    # 2. run_dsql_transaction replays entire multi-statement callback when COMMIT raises OC000 / OC001
    tx_runs = {"count": 0}
    executed_sqls: list[str] = []

    tx_cur = MagicMock()
    tx_cur.description = [("val",)]
    tx_cur.fetchall.return_value = [("existing",)]
    tx_cur.fetchone.return_value = ("existing",)

    def tx_execute(sql, params=()):
        executed_sqls.append(sql)

    tx_cur.execute.side_effect = tx_execute
    tx_ctx = MagicMock()
    tx_ctx.__enter__.return_value = tx_cur
    tx_ctx.__exit__.return_value = False

    commit_calls = {"count": 0}

    def commit_side_effect():
        commit_calls["count"] += 1
        if commit_calls["count"] == 1:
            raise SerializationFailure("OCC conflict on commit", "OC000")
        if commit_calls["count"] == 2:
            raise SerializationFailure("Schema/OCC conflict on commit", "OC001")

    tx_conn = MagicMock()
    tx_conn.cursor.return_value = tx_ctx
    tx_conn.commit.side_effect = commit_side_effect

    def multi_stmt_work(tx):
        tx_runs["count"] += 1
        existing = tx.execute("SELECT val FROM items WHERE id = ?", ("a",), fetch_all=False)
        tx.execute("UPDATE items SET val = ? WHERE id = ?", ("new", "a"))
        return existing

    with (
        patch("src.api.dsql_client.get_connection", return_value=tx_conn),
        patch("src.api.dsql_client.time.sleep") as mock_tx_sleep,
    ):
        out = run_dsql_transaction(multi_stmt_work, max_retries=3)

    assert out == [{"val": "existing"}]
    assert tx_runs["count"] == 3
    assert commit_calls["count"] == 3
    assert tx_conn.rollback.call_count == 2
    assert mock_tx_sleep.call_count == 2
    assert executed_sqls == [
        "SELECT val FROM items WHERE id = %s",
        "UPDATE items SET val = %s WHERE id = %s",
        "SELECT val FROM items WHERE id = %s",
        "UPDATE items SET val = %s WHERE id = %s",
        "SELECT val FROM items WHERE id = %s",
        "UPDATE items SET val = %s WHERE id = %s",
    ]

    # 3. Exhausting max_retries=2 performs 3 total attempts (1 initial + 2 retries) and re-raises
    always_fail_conn = MagicMock()
    always_fail_conn.cursor.return_value = tx_ctx
    always_fail_conn.commit.side_effect = SerializationFailure("persistent 40001", "40001")
    exhaust_runs = {"count": 0}

    def failing_work(tx):
        exhaust_runs["count"] += 1
        tx.execute("UPDATE items SET val = ? WHERE id = ?", ("x", "a"))

    with (
        patch("src.api.dsql_client.get_connection", return_value=always_fail_conn),
        patch("src.api.dsql_client.time.sleep"),
        pytest.raises(SerializationFailure),
    ):
        run_dsql_transaction(failing_work, max_retries=2)

    assert exhaust_runs["count"] == 3
    assert always_fail_conn.rollback.call_count == 3


def test_run_dsql_transaction_sqlite_rolls_back_atomically_on_error(tmp_path, monkeypatch):
    """SQLite fallback transaction rolls back earlier writes if a later step inside fn raises."""
    import sqlite3

    from src.api.dsql_client import run_dsql_transaction

    monkeypatch.delenv("DSQL_ENDPOINT", raising=False)
    monkeypatch.setattr(settings, "dsql_endpoint", None)

    db_file = tmp_path / "tx_rollback.db"
    setup_conn = sqlite3.connect(str(db_file))
    setup_conn.execute("CREATE TABLE items (id TEXT PRIMARY KEY, val TEXT)")
    setup_conn.commit()
    setup_conn.close()

    monkeypatch.setenv("LEAD_TRACKER_DB_PATH", str(db_file))

    def partial_failure(tx):
        tx.execute("INSERT INTO items (id, val) VALUES (?, ?)", ("k1", "v1"))
        raise ValueError("mid-transaction failure")

    with pytest.raises(ValueError, match="mid-transaction failure"):
        run_dsql_transaction(partial_failure)

    verify_conn = sqlite3.connect(str(db_file))
    rows = verify_conn.execute("SELECT * FROM items").fetchall()
    verify_conn.close()
    assert rows == []


def test_init_dsql_schema_runs_pg_column_upgrades_and_async_indexes(monkeypatch):
    """init_dsql_schema must run CREATE INDEX ASYNC and _ensure_pg_tracker_columns for Postgres."""
    from src.api.dsql_client import init_dsql_schema

    monkeypatch.setenv("DSQL_ENDPOINT", "test.dsql.ap-southeast-2.on.aws")
    monkeypatch.setattr(settings, "dsql_endpoint", "test.dsql.ap-southeast-2.on.aws")

    fake_pg_conn = MagicMock()
    executed_stmts: list[str] = []

    def record_exec(sql, params=None, fetch_all=True):
        executed_stmts.append(sql)
        return []

    with (
        patch("src.api.dsql_client.get_connection", return_value=fake_pg_conn),
        patch("src.api.dsql_client.execute_dsql_query", side_effect=record_exec),
    ):
        init_dsql_schema()

    assert any("ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS lead_source" in s for s in executed_stmts)
    assert any("ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS created_by_email" in s for s in executed_stmts)
    idx_stmts = [s for s in executed_stmts if "CREATE INDEX" in s]
    assert len(idx_stmts) == 5
    assert all("CREATE INDEX ASYNC IF NOT EXISTS " in s for s in idx_stmts)


