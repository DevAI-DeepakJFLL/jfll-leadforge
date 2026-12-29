"""Aurora DSQL Relational DDL & Schema Management.

Defines PostgreSQL- and SQLite-compatible DDL schemas, constraints, and indexes
for Amazon Aurora DSQL and offline local environments.
Provides schema initialization helpers compatible with PostgreSQL and SQLite.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

# --- Table Names ---
TABLE_LEAD_TRACKER_ITEMS = "lead_tracker_items"
TABLE_LEAD_TRACKER_ACTIVITIES = "lead_tracker_activities"
TABLE_PROSPECT_APPROACH_LOGS = "prospect_approach_logs"
TABLE_HOT_LEAD_CONTACTS = "hot_lead_contacts"

TABLES: list[str] = [
    TABLE_LEAD_TRACKER_ITEMS,
    TABLE_LEAD_TRACKER_ACTIVITIES,
    TABLE_PROSPECT_APPROACH_LOGS,
    TABLE_HOT_LEAD_CONTACTS,
]
DSQL_TABLE_NAMES = TABLES
DSQL_TABLES = TABLES

# --- Table DDL Statements ---
LEAD_TRACKER_ITEMS_DDL = """
CREATE TABLE IF NOT EXISTS lead_tracker_items (
    id VARCHAR(64) PRIMARY KEY,
    company_name VARCHAR(255) NOT NULL,
    contact_person VARCHAR(255),
    contact_phone VARCHAR(64),
    contact_email VARCHAR(255),
    branch VARCHAR(100) NOT NULL,
    assigned_to VARCHAR(150) NOT NULL,
    assigned_to_email VARCHAR(255),
    assigned_by VARCHAR(150) DEFAULT 'Tyra Theknath',
    assigned_date DATE NOT NULL DEFAULT CURRENT_DATE,
    status VARCHAR(64) NOT NULL,
    transport_mode VARCHAR(64) NOT NULL,
    routing_type VARCHAR(64) NOT NULL,
    feedback_notes TEXT,
    next_followup_date DATE,
    next_action VARCHAR(255),
    quote_date DATE,
    rate_validity_date DATE,
    rate_validity_days INT DEFAULT 14,
    target_shipment_date DATE,
    linked_entity_type VARCHAR(64) DEFAULT 'custom',
    linked_entity_id VARCHAR(128),
    lead_source VARCHAR(100),
    country VARCHAR(100),
    report_sent_to VARCHAR(255),
    report_sent_branch VARCHAR(100),
    pipeline_status VARCHAR(64),
    pipeline_remarks VARCHAR(255),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by VARCHAR(150) DEFAULT 'Tyra Theknath',
    created_by_email VARCHAR(255),
    is_archived BOOLEAN NOT NULL DEFAULT FALSE
);
""".strip()

LEAD_TRACKER_ACTIVITIES_DDL = """
CREATE TABLE IF NOT EXISTS lead_tracker_activities (
    id VARCHAR(64) PRIMARY KEY,
    lead_id VARCHAR(64) NOT NULL REFERENCES lead_tracker_items(id) ON DELETE CASCADE,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    author_name VARCHAR(150) NOT NULL,
    author_email VARCHAR(255) NOT NULL,
    action VARCHAR(100) NOT NULL,
    old_status VARCHAR(64),
    new_status VARCHAR(64),
    notes TEXT
);
""".strip()

PROSPECT_APPROACH_LOGS_DDL = """
CREATE TABLE IF NOT EXISTS prospect_approach_logs (
    id VARCHAR(64) PRIMARY KEY,
    entity_type VARCHAR(32) NOT NULL,
    entity_id VARCHAR(128) NOT NULL,
    company_name VARCHAR(255),
    action VARCHAR(64) NOT NULL,
    status VARCHAR(64) NOT NULL,
    note TEXT,
    report_sent_to VARCHAR(255),
    report_sent_branch VARCHAR(100),
    logged_by VARCHAR(150) NOT NULL,
    logged_by_email VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
""".strip()

HOT_LEAD_CONTACTS_DDL = """
CREATE TABLE IF NOT EXISTS hot_lead_contacts (
    sr_no INT PRIMARY KEY,
    customer_name VARCHAR(255),
    gstin VARCHAR(32),
    phone VARCHAR(64),
    contact_person VARCHAR(255),
    email VARCHAR(255),
    notes TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_by VARCHAR(150)
);
""".strip()

# Named aliases matching table names
lead_tracker_items = LEAD_TRACKER_ITEMS_DDL
lead_tracker_activities = LEAD_TRACKER_ACTIVITIES_DDL
prospect_approach_logs = PROSPECT_APPROACH_LOGS_DDL
hot_lead_contacts = HOT_LEAD_CONTACTS_DDL


# --- Index DDL Statements ---
IDX_LEAD_TRACKER_BRANCH_STATUS = (
    "CREATE INDEX IF NOT EXISTS idx_lead_tracker_branch_status ON lead_tracker_items(branch, status);"
)
IDX_LEAD_TRACKER_REP = (
    "CREATE INDEX IF NOT EXISTS idx_lead_tracker_rep ON lead_tracker_items(assigned_to_email);"
)
IDX_LEAD_TRACKER_FOLLOWUP = (
    "CREATE INDEX IF NOT EXISTS idx_lead_tracker_followup ON lead_tracker_items(next_followup_date);"
)
IDX_LEAD_ACTIVITIES_LEAD_ID = (
    "CREATE INDEX IF NOT EXISTS idx_lead_activities_lead_id ON lead_tracker_activities(lead_id);"
)
IDX_APPROACH_ENTITY = (
    "CREATE INDEX IF NOT EXISTS idx_approach_entity ON prospect_approach_logs(entity_type, entity_id);"
)

# Named aliases matching index names
idx_lead_tracker_branch_status = IDX_LEAD_TRACKER_BRANCH_STATUS
idx_lead_tracker_rep = IDX_LEAD_TRACKER_REP
idx_lead_tracker_followup = IDX_LEAD_TRACKER_FOLLOWUP
idx_lead_activities_lead_id = IDX_LEAD_ACTIVITIES_LEAD_ID
idx_approach_entity = IDX_APPROACH_ENTITY

DSQL_INDEXES_DDL: list[str] = [
    IDX_LEAD_TRACKER_BRANCH_STATUS,
    IDX_LEAD_TRACKER_REP,
    IDX_LEAD_TRACKER_FOLLOWUP,
    IDX_LEAD_ACTIVITIES_LEAD_ID,
    IDX_APPROACH_ENTITY,
]
DSQL_INDEX_DDLS = DSQL_INDEXES_DDL


class _DDLCollection(list):
    """List collection subclass supporting table name containment and dict-like get."""

    def __contains__(self, item: object) -> bool:
        if super().__contains__(item):
            return True
        if isinstance(item, str):
            for ddl in self:
                if item.lower() in ddl.lower():
                    return True
        return False

    def get(self, key: str, default: Any = None) -> Any:
        for ddl in self:
            if key.lower() in ddl.lower():
                return ddl
        return default


DSQL_TABLES_DDL: list[str] = _DDLCollection([
    LEAD_TRACKER_ITEMS_DDL,
    LEAD_TRACKER_ACTIVITIES_DDL,
    PROSPECT_APPROACH_LOGS_DDL,
    HOT_LEAD_CONTACTS_DDL,
])

ALL_DDL_STATEMENTS: list[str] = [
    LEAD_TRACKER_ITEMS_DDL,
    LEAD_TRACKER_ACTIVITIES_DDL,
    PROSPECT_APPROACH_LOGS_DDL,
    HOT_LEAD_CONTACTS_DDL,
    IDX_LEAD_TRACKER_BRANCH_STATUS,
    IDX_LEAD_TRACKER_REP,
    IDX_LEAD_TRACKER_FOLLOWUP,
    IDX_LEAD_ACTIVITIES_LEAD_ID,
    IDX_APPROACH_ENTITY,
]


def _ensure_sqlite_tracker_columns(conn: Any) -> None:
    """Safely adds newer lead_tracker_items columns when upgrading existing SQLite DBs."""
    try:
        import sqlite3

        target_conn = conn.connection if isinstance(conn, sqlite3.Cursor) else conn
        if not isinstance(target_conn, sqlite3.Connection):
            return
        cur = target_conn.execute("PRAGMA table_info(lead_tracker_items)")
        existing = {row[1] for row in cur.fetchall()}
        if "lead_source" not in existing:
            target_conn.execute("ALTER TABLE lead_tracker_items ADD COLUMN lead_source TEXT;")
        if "created_by_email" not in existing:
            target_conn.execute("ALTER TABLE lead_tracker_items ADD COLUMN created_by_email TEXT;")
        if "country" not in existing:
            target_conn.execute("ALTER TABLE lead_tracker_items ADD COLUMN country TEXT;")
        if "report_sent_to" not in existing:
            target_conn.execute("ALTER TABLE lead_tracker_items ADD COLUMN report_sent_to TEXT;")
        if "report_sent_branch" not in existing:
            target_conn.execute("ALTER TABLE lead_tracker_items ADD COLUMN report_sent_branch TEXT;")
        if "pipeline_status" not in existing:
            target_conn.execute("ALTER TABLE lead_tracker_items ADD COLUMN pipeline_status TEXT;")
        if "pipeline_remarks" not in existing:
            target_conn.execute("ALTER TABLE lead_tracker_items ADD COLUMN pipeline_remarks TEXT;")

        log_cols = {
            str(row[1]).lower()
            for row in target_conn.execute("PRAGMA table_info(prospect_approach_logs);").fetchall()
        }
        if log_cols:
            if "report_sent_to" not in log_cols:
                target_conn.execute("ALTER TABLE prospect_approach_logs ADD COLUMN report_sent_to TEXT;")
            if "report_sent_branch" not in log_cols:
                target_conn.execute("ALTER TABLE prospect_approach_logs ADD COLUMN report_sent_branch TEXT;")
    except Exception as err:
        logger.debug("Non-critical SQLite column upgrade skipped: %s", err)


def _ensure_pg_tracker_columns(
    execute_fn: Any,
    commit_fn: Any | None = None,
    rollback_fn: Any | None = None,
) -> None:
    """Adds newer lead_tracker_items columns idempotently on PostgreSQL / Aurora DSQL."""
    alter_statements = (
        "ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS lead_source VARCHAR(100);",
        "ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS created_by_email VARCHAR(255);",
        "ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS country VARCHAR(100);",
        "ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS report_sent_to VARCHAR(255);",
        "ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS report_sent_branch VARCHAR(100);",
        "ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS pipeline_status VARCHAR(64);",
        "ALTER TABLE lead_tracker_items ADD COLUMN IF NOT EXISTS pipeline_remarks VARCHAR(255);",
        "ALTER TABLE prospect_approach_logs ADD COLUMN IF NOT EXISTS report_sent_to VARCHAR(255);",
        "ALTER TABLE prospect_approach_logs ADD COLUMN IF NOT EXISTS report_sent_branch VARCHAR(100);",
    )
    for stmt in alter_statements:
        try:
            execute_fn(stmt)
            if commit_fn is not None:
                commit_fn()
        except Exception as err:
            if rollback_fn is not None:
                try:
                    rollback_fn()
                except Exception as rb_err:
                    logger.debug("Non-critical DSQL rollback notice: %s", rb_err)
            logger.debug("Non-critical DSQL column upgrade skipped (%s): %s", stmt, err)


def init_dsql_tables(conn: Any) -> None:
    """Initializes tables and indexes on Aurora DSQL (PostgreSQL) or SQLite.

    Accepts connection objects (sqlite3.Connection, psycopg/psycopg2 Connection)
    or cursor objects, committing after each individual DDL statement and using
    CREATE INDEX ASYNC IF NOT EXISTS on non-SQLite connections.
    """
    import sqlite3

    is_sqlite = isinstance(conn, (sqlite3.Connection, sqlite3.Cursor)) or (
        "sqlite" in type(conn).__module__.lower()
    )
    commit_fn = conn.commit if hasattr(conn, "commit") and callable(conn.commit) else None
    rollback_fn = conn.rollback if hasattr(conn, "rollback") and callable(conn.rollback) else None
    if commit_fn is None and isinstance(conn, sqlite3.Cursor):
        commit_fn = conn.connection.commit
        rollback_fn = conn.connection.rollback

    def _run_ddl_statements(exec_fn: Any, sqlite_mode: bool) -> None:
        for stmt in ALL_DDL_STATEMENTS:
            exec_stmt = (
                stmt.replace("CREATE INDEX IF NOT EXISTS ", "CREATE INDEX ASYNC IF NOT EXISTS ")
                if not sqlite_mode
                else stmt
            )
            exec_fn(exec_stmt)
            if commit_fn is not None:
                commit_fn()
        if not sqlite_mode:
            _ensure_pg_tracker_columns(exec_fn, commit_fn=commit_fn, rollback_fn=rollback_fn)

    sqlite_target: Any = conn
    if hasattr(conn, "cursor") and callable(conn.cursor):
        cursor_obj = conn.cursor()
        if isinstance(cursor_obj, sqlite3.Cursor) or (
            "sqlite" in type(cursor_obj).__module__.lower()
        ):
            is_sqlite = True
            sqlite_target = cursor_obj
        if hasattr(cursor_obj, "__enter__") and hasattr(cursor_obj, "__exit__"):
            with cursor_obj as cur:
                _run_ddl_statements(cur.execute, is_sqlite)
        else:
            try:
                _run_ddl_statements(cursor_obj.execute, is_sqlite)
            finally:
                if hasattr(cursor_obj, "close") and callable(cursor_obj.close):
                    cursor_obj.close()
    elif hasattr(conn, "execute") and callable(conn.execute):
        _run_ddl_statements(conn.execute, is_sqlite)
    else:
        raise TypeError(f"Unsupported connection/cursor object: {type(conn)}")

    if is_sqlite:
        _ensure_sqlite_tracker_columns(sqlite_target)
        if commit_fn is not None:
            commit_fn()
