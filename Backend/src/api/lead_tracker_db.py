"""SQLite Persistence Layer and Database Manager for Phase 2 Lead Status Tracker.

Follows freight-forwarding domain concepts (Transport Mode, Routing Control,
Sales Feedback, Follow-up Cadence, Rate Validity Horizon) and DSA-conscious design principles:
- Zero external pip dependencies (built on Python standard library `sqlite3`).
- PRAGMA journal_mode = WAL for non-blocking concurrent reads and isolated multi-worker writes.
- PRAGMA foreign_keys = ON with CASCADE deletion.
- O(log N) indexed queries on branch, rep email, status, and follow-up deadline.
- Single SQL pass aggregation for executive KPIs.
- Atomic migrations from existing lead_tracker.json or Phase2/Lead_Tracker.xlsx.
- S3 backup & restore integration for serverless cloud durability.
"""

import json
import logging
import os
import sqlite3
import threading
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from src.api.config import settings
from src.api.lead_tracker_models import (
    RoutingType,
    TrackerStatus,
    TransportMode,
)
from src.api.lead_tracker_seeder import SALES_REP_EMAILS, seed_leads_from_excel
from src.api.relational_store import bool_literal, is_dsql_authoritative
from src.api.relational_store import fetch_all as store_fetch_all
from src.api.relational_store import fetch_one as store_fetch_one

logger = logging.getLogger(__name__)

S3_LEAD_TRACKER_DB_KEY = "data/lead_tracker.db"
_DB_LOCK = threading.RLock()


def _use_dsql_authoritative(db_path: Path | str | None = None) -> bool:
    """Returns True when runtime should read/write Aurora DSQL directly."""
    return is_dsql_authoritative(db_path)


def _serialize_temporal(val: Any) -> Any:
    if isinstance(val, datetime):
        return val.isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return val


def _normalize_activity_dict(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["timestamp"] = _serialize_temporal(d.get("timestamp"))
    return d


def _normalize_lead_dict(row: Any, activities: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Serializes SQLite or Aurora DSQL rows into LeadTrackerItem dicts."""
    d = dict(row)
    for field in (
        "assigned_date",
        "next_followup_date",
        "quote_date",
        "rate_validity_date",
        "target_shipment_date",
        "created_at",
        "updated_at",
    ):
        d[field] = _serialize_temporal(d.get(field))
    d["is_archived"] = bool(d.get("is_archived", 0))
    d["history"] = activities or []
    dm_country: str | None = None
    if not d.get("commodity_category"):
        et = str(d.get("linked_entity_type") or "").strip().lower()
        eid = str(d.get("linked_entity_id") or "").strip().lower()
        if et == "datamyne" or eid.startswith("dm-"):
            dm_meta = resolve_entity_datamyne_meta(et, eid, d.get("company_name"))
            if dm_meta.get("category"):
                d["commodity_category"] = dm_meta["category"]
            if dm_meta.get("country"):
                dm_country = dm_meta["country"]
    if d.get("report_sent_to") or d.get("report_sent_branch"):
        from src.api.lead_tracker_seeder import resolve_report_sent_routing

        norm_to, norm_br = resolve_report_sent_routing(
            d.get("report_sent_to"),
            d.get("report_sent_branch"),
            commodity_category=d.get("commodity_category"),
            entity_country=d.get("country") or dm_country,
            logged_by_name=d.get("assigned_to"),
            logged_by_email=d.get("assigned_to_email"),
        )
        d["report_sent_to"] = norm_to
        d["report_sent_branch"] = norm_br
    return d


def _append_owner_scope_clauses(
    clauses: list[str],
    params: list[Any],
    *,
    owner_email: str | None = None,
    owner_name: str | None = None,
) -> None:
    """Restricts query results to leads owned by owner_email (or legacy name match when email is blank)."""
    clean_email = (owner_email or "").strip().lower()
    clean_name = (owner_name or "").strip().lower()
    if clean_email and clean_name:
        clauses.append(
            "(LOWER(COALESCE(assigned_to_email, '')) = ? OR (COALESCE(assigned_to_email, '') = '' AND LOWER(assigned_to) = ?))"
        )
        params.extend([clean_email, clean_name])
    elif clean_email:
        clauses.append("LOWER(COALESCE(assigned_to_email, '')) = ?")
        params.append(clean_email)
    elif clean_name:
        clauses.append("LOWER(assigned_to) = ?")
        params.append(clean_name)


def _build_lead_filter_query(
    *,
    branch: str | None = None,
    report_sent_branch: str | None = None,
    assigned_to: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    is_archived: bool = False,
    overdue_only: bool = False,
    sort_by: str = "next_followup_date",
    order: str = "asc",
    use_postgres: bool = False,
    owner_email: str | None = None,
    owner_name: str | None = None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = ["is_archived = ?"]
    params: list[Any] = [bool(is_archived) if use_postgres else (1 if is_archived else 0)]
    _append_owner_scope_clauses(clauses, params, owner_email=owner_email, owner_name=owner_name)

    if branch and branch != "All":
        clauses.append("LOWER(branch) = LOWER(?)")
        params.append(branch.strip())

    if report_sent_branch and report_sent_branch.strip().lower() != "all":
        from src.api.lead_tracker_seeder import normalize_report_branch

        clean_rbr = normalize_report_branch(report_sent_branch) or report_sent_branch.strip()
        clauses.append("LOWER(TRIM(COALESCE(report_sent_branch, ''))) = LOWER(TRIM(?))")
        params.append(clean_rbr)

    if assigned_to and assigned_to != "All":
        term = f"%{assigned_to.strip().lower()}%"
        clauses.append("(LOWER(assigned_to) LIKE ? OR LOWER(COALESCE(assigned_to_email, '')) LIKE ?)")
        params.extend([term, term])

    if status_filter and status_filter != "All":
        clauses.append("LOWER(status) = LOWER(?)")
        params.append(status_filter.strip())

    if overdue_only:
        today_str = date.today().isoformat()
        clauses.append("status NOT IN ('Won', 'Closed / Lost')")
        clauses.append("next_followup_date IS NOT NULL")
        clauses.append("next_followup_date < ?")
        params.append(today_str)

    if search:
        term = f"%{search.strip().lower()}%"
        clauses.append(
            """(
                LOWER(company_name) LIKE ? OR
                LOWER(COALESCE(contact_person, '')) LIKE ? OR
                LOWER(COALESCE(assigned_to, '')) LIKE ? OR
                LOWER(COALESCE(feedback_notes, '')) LIKE ? OR
                LOWER(COALESCE(next_action, '')) LIKE ? OR
                LOWER(COALESCE(lead_source, '')) LIKE ? OR
                LOWER(COALESCE(country, '')) LIKE ? OR
                LOWER(COALESCE(report_sent_to, '')) LIKE ? OR
                LOWER(COALESCE(report_sent_branch, '')) LIKE ? OR
                LOWER(COALESCE(pipeline_status, '')) LIKE ? OR
                LOWER(COALESCE(pipeline_remarks, '')) LIKE ?
            )"""
        )
        params.extend([term] * 11)

    where_sql = " AND ".join(clauses)
    is_desc = order.strip().lower() == "desc"

    if sort_by == "company_name":
        order_sql = f"LOWER(company_name) {'DESC' if is_desc else 'ASC'}"
    elif sort_by in ("country", "report_sent_to", "report_sent_branch"):
        order_sql = f"""
            CASE WHEN COALESCE(TRIM({sort_by}), '') = '' THEN 1 ELSE 0 END,
            LOWER(COALESCE({sort_by}, '')) {'DESC' if is_desc else 'ASC'},
            LOWER(company_name) ASC
        """
    elif sort_by == "updated_at":
        order_sql = f"updated_at {'DESC' if is_desc else 'ASC'}"
    else:
        null_sort = "1" if not is_desc else "0"
        val_sort = "0" if not is_desc else "1"
        order_sql = f"""
            CASE WHEN next_followup_date IS NULL THEN {null_sort} ELSE {val_sort} END,
            next_followup_date {'DESC' if is_desc else 'ASC'},
            updated_at DESC
        """

    return f"SELECT * FROM lead_tracker_items WHERE {where_sql} ORDER BY {order_sql}", params


def get_storage_path() -> Path:
    """Resolves the persistence path for lead_tracker.db."""
    custom_path = os.getenv("LEAD_TRACKER_DB_PATH")
    if custom_path:
        return Path(custom_path)
    custom_json = os.getenv("LEAD_TRACKER_PATH")
    if custom_json:
        return Path(custom_json).with_suffix(".db")
    if os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        return Path("/tmp/data/lead_tracker.db")
    base_dir = Path(__file__).resolve().parent.parent.parent
    return base_dir / "data" / "lead_tracker.db"


def get_db_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Returns a configured SQLite connection with WAL mode and row factory."""
    if db_path is None:
        target_path = get_storage_path()
        target_path.parent.mkdir(parents=True, exist_ok=True)
        db_str = str(target_path)
    else:
        db_str = str(db_path)
        if db_str != ":memory:":
            Path(db_str).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(db_str, timeout=5.0)
    conn.row_factory = sqlite3.Row

    # Performance & Concurrency Pragmas
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    if db_str != ":memory:":
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
        except sqlite3.DatabaseError:
            pass

    return conn


def init_db(db_path: Path | str | None = None) -> None:
    """Initializes SQLite schema, tables, and indexes (and DSQL if enabled)."""
    try:
        from src.api.dsql_client import init_dsql_schema, is_dsql_enabled
        if is_dsql_enabled():
            init_dsql_schema()
    except Exception as err:
        logger.warning("Could not auto-initialize DSQL schema: %s", err)

    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            with conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS lead_tracker_items (
                        id TEXT PRIMARY KEY,
                        company_name TEXT NOT NULL,
                        contact_person TEXT,
                        contact_phone TEXT,
                        contact_email TEXT,
                        branch TEXT NOT NULL,
                        assigned_to TEXT NOT NULL,
                        assigned_to_email TEXT,
                        assigned_by TEXT DEFAULT 'Tyra Theknath',
                        assigned_date TEXT NOT NULL,
                        status TEXT NOT NULL,
                        transport_mode TEXT NOT NULL,
                        routing_type TEXT NOT NULL,
                        feedback_notes TEXT,
                        next_followup_date TEXT,
                        next_action TEXT,
                        quote_date TEXT,
                        rate_validity_date TEXT,
                        rate_validity_days INTEGER DEFAULT 14,
                        target_shipment_date TEXT,
                        linked_entity_type TEXT DEFAULT 'custom',
                        linked_entity_id TEXT,
                        lead_source TEXT,
                        country TEXT,
                        report_sent_to TEXT,
                        report_sent_branch TEXT,
                        pipeline_status TEXT,
                        pipeline_remarks TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        created_by TEXT DEFAULT 'Tyra Theknath',
                        created_by_email TEXT,
                        is_archived INTEGER DEFAULT 0
                    );
                """)

                from src.api.dsql_schema import _ensure_sqlite_tracker_columns
                _ensure_sqlite_tracker_columns(conn)

                conn.execute("""
                    CREATE TABLE IF NOT EXISTS lead_tracker_activities (
                        id TEXT PRIMARY KEY,
                        lead_id TEXT NOT NULL,
                        timestamp TEXT NOT NULL,
                        author_name TEXT NOT NULL,
                        author_email TEXT,
                        action TEXT NOT NULL,
                        old_status TEXT,
                        new_status TEXT,
                        notes TEXT,
                        FOREIGN KEY (lead_id) REFERENCES lead_tracker_items(id) ON DELETE CASCADE
                    );
                """)

                # Performance B-Tree Indexes
                conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_branch ON lead_tracker_items(branch);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_rep ON lead_tracker_items(assigned_to_email);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_status ON lead_tracker_items(status);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_leads_followup ON lead_tracker_items(next_followup_date);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_activities_lead ON lead_tracker_activities(lead_id, timestamp DESC);")
        finally:
            conn.close()


_ACTIVITY_IN_BATCH_SIZE = 500


def _fetch_activities_by_lead_ids(
    lead_ids: list[str],
    *,
    use_dsql: bool,
    conn: sqlite3.Connection | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Fetches activities for lead_ids in bounded IN-clause batches."""
    activities_by_lead: dict[str, list[dict[str, Any]]] = {lid: [] for lid in lead_ids}
    if not lead_ids:
        return activities_by_lead

    for start in range(0, len(lead_ids), _ACTIVITY_IN_BATCH_SIZE):
        batch = lead_ids[start : start + _ACTIVITY_IN_BATCH_SIZE]
        placeholders = ",".join("?" for _ in batch)
        act_sql = f"""
            SELECT id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
            FROM lead_tracker_activities
            WHERE lead_id IN ({placeholders})
            ORDER BY timestamp ASC
        """
        act_rows = store_fetch_all(
            act_sql,
            batch,
            use_dsql=use_dsql,
            sqlite_connect=get_db_connection,
            conn=conn,
        )
        for act in act_rows:
            act_dict = _normalize_activity_dict(act)
            activities_by_lead.setdefault(act_dict["lead_id"], []).append(act_dict)
    return activities_by_lead


def get_activities_for_lead(
    lead_id: str,
    db_path: Path | str | None = None,
    conn: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """Retrieves chronological activity log for a specific lead (oldest first)."""
    should_close = False
    if conn is None:
        conn = get_db_connection(db_path)
        should_close = True

    try:
        cur = conn.execute(
            """
            SELECT id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
            FROM lead_tracker_activities
            WHERE lead_id = ?
            ORDER BY timestamp ASC
            """,
            (lead_id,),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        if should_close:
            conn.close()


def get_all_leads(
    branch: str | None = None,
    report_sent_branch: str | None = None,
    assigned_to: str | None = None,
    status_filter: str | None = None,
    search: str | None = None,
    is_archived: bool = False,
    overdue_only: bool = False,
    sort_by: str = "next_followup_date",
    order: str = "asc",
    db_path: Path | str | None = None,
    limit: int | None = None,
    offset: int = 0,
    owner_email: str | None = None,
    owner_name: str | None = None,
) -> list[dict[str, Any]]:
    """Retrieves all tracked leads with optional filters, querying Aurora DSQL first in runtime."""
    use_dsql = _use_dsql_authoritative(db_path)
    sql, params = _build_lead_filter_query(
        branch=branch,
        report_sent_branch=report_sent_branch,
        assigned_to=assigned_to,
        status_filter=status_filter,
        search=search,
        is_archived=is_archived,
        overdue_only=overdue_only,
        sort_by=sort_by,
        order=order,
        use_postgres=use_dsql,
        owner_email=owner_email,
        owner_name=owner_name,
    )
    if limit is not None:
        sql = f"{sql} LIMIT ? OFFSET ?"
        params.extend([max(0, int(limit)), max(0, int(offset))])

    if use_dsql:
        rows = store_fetch_all(sql, params, use_dsql=True, sqlite_connect=get_db_connection)
        if not rows:
            return []
        lead_ids = [r["id"] for r in rows]
        activities_by_lead = _fetch_activities_by_lead_ids(lead_ids, use_dsql=True)
        return [_normalize_lead_dict(r, activities_by_lead.get(r["id"], [])) for r in rows]

    conn = get_db_connection(db_path)
    try:
        rows = store_fetch_all(sql, params, use_dsql=False, sqlite_connect=get_db_connection, conn=conn)
        if not rows:
            return []
        lead_ids = [r["id"] for r in rows]
        activities_by_lead_sqlite = _fetch_activities_by_lead_ids(lead_ids, use_dsql=False, conn=conn)
        return [_normalize_lead_dict(r, activities_by_lead_sqlite.get(r["id"], [])) for r in rows]
    finally:
        conn.close()


def get_lead_by_id(lead_id: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Fetches a single lead with full activity history (DSQL-first in runtime)."""
    use_dsql = _use_dsql_authoritative(db_path)
    if use_dsql:
        row = store_fetch_one(
            "SELECT * FROM lead_tracker_items WHERE id = ?",
            (lead_id,),
            use_dsql=True,
            sqlite_connect=get_db_connection,
        )
        if not row:
            return None
        act_rows = store_fetch_all(
            """
            SELECT id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
            FROM lead_tracker_activities
            WHERE lead_id = ?
            ORDER BY timestamp ASC
            """,
            (lead_id,),
            use_dsql=True,
            sqlite_connect=get_db_connection,
        )
        return _normalize_lead_dict(row, [_normalize_activity_dict(a) for a in act_rows])

    conn = get_db_connection(db_path)
    try:
        row = store_fetch_one(
            "SELECT * FROM lead_tracker_items WHERE id = ?",
            (lead_id,),
            use_dsql=False,
            sqlite_connect=get_db_connection,
            conn=conn,
        )
        if not row:
            return None
        activities = get_activities_for_lead(lead_id, db_path=db_path, conn=conn)
        return _normalize_lead_dict(row, activities)
    finally:
        conn.close()


def find_potential_duplicates(
    company_name: str,
    db_path: Path | str | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Finds active tracked leads matching candidate company_name to prevent duplicate outreach."""
    clean = " ".join((company_name or "").strip().lower().split())
    if len(clean) < 2:
        return []
    term = f"%{clean}%"
    use_dsql = _use_dsql_authoritative(db_path)
    archived_false = bool_literal(False, use_dsql=use_dsql)

    return store_fetch_all(
        f"""
        SELECT id, company_name, assigned_to, branch, status
        FROM lead_tracker_items
        WHERE is_archived = {archived_false}
          AND LOWER(TRIM(company_name)) LIKE ?
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (term, limit),
        use_dsql=use_dsql,
        sqlite_connect=lambda: get_db_connection(db_path),
    )


def _write_lead_to_dsql(
    lead_data: dict[str, Any],
    *,
    strict: bool = False,
    tx: Any = None,
) -> bool:
    """Writes a lead entry to Aurora DSQL when enabled (or within an active DSQLTransaction)."""
    try:
        from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

        if tx is None and not is_dsql_enabled():
            return False

        sql = """
        INSERT INTO lead_tracker_items (
            id, company_name, contact_person, contact_phone, contact_email,
            branch, assigned_to, assigned_to_email, assigned_by, assigned_date,
            status, transport_mode, routing_type, feedback_notes, next_followup_date,
            next_action, quote_date, rate_validity_date, rate_validity_days,
            target_shipment_date, linked_entity_type, linked_entity_id, lead_source,
            country, report_sent_to, report_sent_branch,
            pipeline_status, pipeline_remarks,
            created_at, updated_at, created_by, created_by_email, is_archived
        ) VALUES (
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?,
            ?, ?,
            ?, ?, ?, ?, ?
        ) ON CONFLICT (id) DO UPDATE SET
            company_name = EXCLUDED.company_name,
            contact_person = EXCLUDED.contact_person,
            contact_phone = EXCLUDED.contact_phone,
            contact_email = EXCLUDED.contact_email,
            branch = EXCLUDED.branch,
            assigned_to = EXCLUDED.assigned_to,
            assigned_to_email = EXCLUDED.assigned_to_email,
            assigned_by = EXCLUDED.assigned_by,
            assigned_date = EXCLUDED.assigned_date,
            status = EXCLUDED.status,
            transport_mode = EXCLUDED.transport_mode,
            routing_type = EXCLUDED.routing_type,
            feedback_notes = EXCLUDED.feedback_notes,
            next_followup_date = EXCLUDED.next_followup_date,
            next_action = EXCLUDED.next_action,
            quote_date = EXCLUDED.quote_date,
            rate_validity_date = EXCLUDED.rate_validity_date,
            rate_validity_days = EXCLUDED.rate_validity_days,
            target_shipment_date = EXCLUDED.target_shipment_date,
            linked_entity_type = EXCLUDED.linked_entity_type,
            linked_entity_id = EXCLUDED.linked_entity_id,
            lead_source = EXCLUDED.lead_source,
            country = EXCLUDED.country,
            report_sent_to = EXCLUDED.report_sent_to,
            report_sent_branch = EXCLUDED.report_sent_branch,
            pipeline_status = EXCLUDED.pipeline_status,
            pipeline_remarks = EXCLUDED.pipeline_remarks,
            updated_at = EXCLUDED.updated_at,
            created_by = EXCLUDED.created_by,
            created_by_email = EXCLUDED.created_by_email,
            is_archived = EXCLUDED.is_archived;
        """.strip()

        params = (
            lead_data["id"],
            lead_data.get("company_name", ""),
            lead_data.get("contact_person"),
            lead_data.get("contact_phone"),
            lead_data.get("contact_email"),
            lead_data.get("branch", "Mumbai"),
            lead_data.get("assigned_to", "Unassigned"),
            lead_data.get("assigned_to_email"),
            lead_data.get("assigned_by", "Tyra Theknath"),
            lead_data.get("assigned_date") or date.today().isoformat(),
            lead_data.get("status", "Assigned"),
            lead_data.get("transport_mode", "Air Freight"),
            lead_data.get("routing_type", "Not Specified"),
            lead_data.get("feedback_notes"),
            lead_data.get("next_followup_date"),
            lead_data.get("next_action"),
            lead_data.get("quote_date"),
            lead_data.get("rate_validity_date"),
            lead_data.get("rate_validity_days", 14),
            lead_data.get("target_shipment_date"),
            lead_data.get("linked_entity_type", "custom"),
            lead_data.get("linked_entity_id"),
            lead_data.get("lead_source"),
            lead_data.get("country"),
            lead_data.get("report_sent_to"),
            lead_data.get("report_sent_branch"),
            lead_data.get("pipeline_status"),
            lead_data.get("pipeline_remarks"),
            lead_data.get("created_at") or datetime.now(UTC).isoformat(),
            lead_data.get("updated_at") or datetime.now(UTC).isoformat(),
            lead_data.get("created_by", "Tyra Theknath"),
            lead_data.get("created_by_email"),
            bool(lead_data.get("is_archived", False)),
        )
        if tx is not None:
            tx.execute(sql, params)
        else:
            execute_dsql_query(sql, params)
        return True
    except Exception as err:
        logger.warning("Lead Tracker: Failed to sync lead to Aurora DSQL: %s", err)
        if strict:
            raise
        return False


def _write_activity_to_dsql(
    act_id: str,
    lead_id: str,
    timestamp: str,
    author_name: str,
    author_email: str | None,
    action: str,
    old_status: str | None,
    new_status: str | None,
    notes: str | None,
    *,
    strict: bool = False,
    tx: Any = None,
) -> bool:
    """Writes an activity log entry to Aurora DSQL when enabled (or within an active DSQLTransaction)."""
    try:
        from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

        if tx is None and not is_dsql_enabled():
            return False

        sql = """
        INSERT INTO lead_tracker_activities (
            id, lead_id, timestamp, author_name, author_email,
            action, old_status, new_status, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET
            lead_id = EXCLUDED.lead_id,
            timestamp = EXCLUDED.timestamp,
            author_name = EXCLUDED.author_name,
            author_email = EXCLUDED.author_email,
            action = EXCLUDED.action,
            old_status = EXCLUDED.old_status,
            new_status = EXCLUDED.new_status,
            notes = EXCLUDED.notes;
        """.strip()

        params = (
            act_id,
            lead_id,
            timestamp,
            author_name,
            author_email or "",
            action,
            old_status,
            new_status,
            notes,
        )
        if tx is not None:
            tx.execute(sql, params)
        else:
            execute_dsql_query(sql, params)
        return True
    except Exception as err:
        logger.warning("Lead Tracker: Failed to sync activity to Aurora DSQL: %s", err)
        if strict:
            raise
        return False


def _delete_lead_from_dsql(lead_id: str, hard_delete: bool = False, *, strict: bool = False) -> bool:
    """Soft-archives or deletes a lead in Aurora DSQL when enabled."""
    try:
        from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

        if not is_dsql_enabled():
            return False

        if hard_delete:
            execute_dsql_query("DELETE FROM lead_tracker_items WHERE id = ?", (lead_id,))
        else:
            execute_dsql_query(
                "UPDATE lead_tracker_items SET is_archived = TRUE, updated_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), lead_id),
            )
        return True
    except Exception as err:
        logger.warning("Lead Tracker: Failed to delete lead in Aurora DSQL: %s", err)
        if strict:
            raise
        return False


def create_lead(lead_data: dict[str, Any], db_path: Path | str | None = None) -> dict[str, Any]:
    """Inserts a new tracked lead and creates its initial audit log entry."""
    now_iso = datetime.now(UTC).isoformat()
    lead_id = lead_data.get("id") or f"trk_{uuid.uuid4().hex[:12]}"
    assigned_date = lead_data.get("assigned_date") or date.today().isoformat()
    created_at = lead_data.get("created_at") or now_iso
    updated_at = lead_data.get("updated_at") or now_iso

    assigned_to = lead_data.get("assigned_to") or "Unassigned"
    assigned_to_email = lead_data.get("assigned_to_email")
    if not assigned_to_email and assigned_to:
        assigned_to_email = SALES_REP_EMAILS.get(assigned_to.strip().lower())

    created_by = lead_data.get("created_by") or lead_data.get("assigned_by") or "Tyra Theknath"
    created_by_email = lead_data.get("created_by_email") or SALES_REP_EMAILS.get(created_by.strip().lower()) or "sales@jfll.com"
    history_entries = lead_data.get("history") or []
    lead_record: dict[str, Any] = {
        "id": lead_id,
        "company_name": lead_data["company_name"],
        "contact_person": lead_data.get("contact_person"),
        "contact_phone": lead_data.get("contact_phone"),
        "contact_email": lead_data.get("contact_email"),
        "branch": lead_data.get("branch", "Mumbai"),
        "assigned_to": assigned_to,
        "assigned_to_email": assigned_to_email,
        "assigned_by": lead_data.get("assigned_by") or created_by,
        "assigned_date": assigned_date,
        "status": lead_data.get("status", TrackerStatus.ASSIGNED.value),
        "transport_mode": lead_data.get("transport_mode", TransportMode.AIR_FREIGHT.value),
        "routing_type": lead_data.get("routing_type", RoutingType.NOT_SPECIFIED.value),
        "feedback_notes": lead_data.get("feedback_notes"),
        "next_followup_date": lead_data.get("next_followup_date"),
        "next_action": lead_data.get("next_action"),
        "quote_date": lead_data.get("quote_date"),
        "rate_validity_date": lead_data.get("rate_validity_date"),
        "rate_validity_days": lead_data.get("rate_validity_days", 14),
        "target_shipment_date": lead_data.get("target_shipment_date"),
        "linked_entity_type": lead_data.get("linked_entity_type", "custom"),
        "linked_entity_id": lead_data.get("linked_entity_id"),
        "lead_source": lead_data.get("lead_source"),
        "country": (
            lead_data.get("country")
            if "country" in lead_data
            else resolve_entity_country(
                lead_data.get("linked_entity_type", "custom"),
                lead_data.get("linked_entity_id"),
                lead_data.get("company_name"),
            )
        ),
        "report_sent_to": lead_data.get("report_sent_to"),
        "report_sent_branch": lead_data.get("report_sent_branch"),
        "pipeline_status": lead_data.get("pipeline_status"),
        "pipeline_remarks": lead_data.get("pipeline_remarks"),
        "created_at": created_at,
        "updated_at": updated_at,
        "created_by": created_by,
        "created_by_email": created_by_email,
        "is_archived": bool(lead_data.get("is_archived", False)),
    }

    if lead_data.get("report_sent_to") or lead_data.get("report_sent_branch"):
        from src.api.lead_tracker_seeder import resolve_report_sent_routing

        dm_meta = resolve_entity_datamyne_meta(
            lead_data.get("linked_entity_type", "custom"),
            lead_data.get("linked_entity_id"),
            lead_data.get("company_name"),
        )
        resolved_to, resolved_br = resolve_report_sent_routing(
            lead_data.get("report_sent_to"),
            lead_data.get("report_sent_branch"),
            commodity_category=lead_data.get("commodity_category") or dm_meta.get("category"),
            entity_country=lead_record.get("country") or dm_meta.get("country"),
            logged_by_name=assigned_to,
            logged_by_email=assigned_to_email,
        )
        lead_record["report_sent_to"] = resolved_to
        lead_record["report_sent_branch"] = resolved_br

    if _use_dsql_authoritative(db_path):
        from src.api.dsql_client import run_dsql_transaction

        prepared_activities: list[dict[str, Any]] = []
        if not history_entries:
            prepared_activities.append(
                {
                    "id": f"act_{uuid.uuid4().hex[:10]}",
                    "lead_id": lead_id,
                    "timestamp": now_iso,
                    "author_name": created_by,
                    "author_email": created_by_email,
                    "action": "Lead Created / Assigned",
                    "old_status": None,
                    "new_status": lead_record["status"],
                    "notes": lead_record.get("feedback_notes") or "Initial lead tracking started",
                }
            )
        else:
            for h in history_entries:
                prepared_activities.append(
                    {
                        "id": h.get("id") or f"act_{uuid.uuid4().hex[:10]}",
                        "lead_id": lead_id,
                        "timestamp": h.get("timestamp") or now_iso,
                        "author_name": h.get("author_name", created_by),
                        "author_email": h.get("author_email", created_by_email) or "",
                        "action": h.get("action", "Imported lead"),
                        "old_status": h.get("old_status"),
                        "new_status": h.get("new_status"),
                        "notes": h.get("notes"),
                    }
                )

        def _tx_create(tx: Any) -> dict[str, Any]:
            _write_lead_to_dsql(lead_record, strict=True, tx=tx)
            for act in prepared_activities:
                _write_activity_to_dsql(
                    act_id=act["id"],
                    lead_id=lead_id,
                    timestamp=act["timestamp"],
                    author_name=act["author_name"],
                    author_email=act["author_email"],
                    action=act["action"],
                    old_status=act["old_status"],
                    new_status=act["new_status"],
                    notes=act["notes"],
                    strict=True,
                    tx=tx,
                )
            return _normalize_lead_dict(lead_record, prepared_activities)

        return run_dsql_transaction(_tx_create)

    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO lead_tracker_items (
                        id, company_name, contact_person, contact_phone, contact_email,
                        branch, assigned_to, assigned_to_email, assigned_by, assigned_date,
                        status, transport_mode, routing_type, feedback_notes, next_followup_date,
                        next_action, quote_date, rate_validity_date, rate_validity_days,
                        target_shipment_date, linked_entity_type, linked_entity_id, lead_source,
                        country, report_sent_to, report_sent_branch,
                        pipeline_status, pipeline_remarks,
                        created_at, updated_at, created_by, created_by_email, is_archived
                    ) VALUES (
                        ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        ?, ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?,
                        ?, ?, ?, ?, ?
                    )
                    """,
                    (
                        lead_id,
                        lead_record["company_name"],
                        lead_record["contact_person"],
                        lead_record["contact_phone"],
                        lead_record["contact_email"],
                        lead_record["branch"],
                        lead_record["assigned_to"],
                        lead_record["assigned_to_email"],
                        lead_record["assigned_by"],
                        lead_record["assigned_date"],
                        lead_record["status"],
                        lead_record["transport_mode"],
                        lead_record["routing_type"],
                        lead_record["feedback_notes"],
                        lead_record["next_followup_date"],
                        lead_record["next_action"],
                        lead_record["quote_date"],
                        lead_record["rate_validity_date"],
                        lead_record["rate_validity_days"],
                        lead_record["target_shipment_date"],
                        lead_record["linked_entity_type"],
                        lead_record["linked_entity_id"],
                        lead_record["lead_source"],
                        lead_record["country"],
                        lead_record["report_sent_to"],
                        lead_record["report_sent_branch"],
                        lead_record["pipeline_status"],
                        lead_record["pipeline_remarks"],
                        lead_record["created_at"],
                        lead_record["updated_at"],
                        lead_record["created_by"],
                        lead_record["created_by_email"],
                        1 if lead_record["is_archived"] else 0,
                    ),
                )

                if not history_entries:
                    conn.execute(
                        """
                        INSERT INTO lead_tracker_activities (
                            id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"act_{uuid.uuid4().hex[:10]}",
                            lead_id,
                            now_iso,
                            created_by,
                            created_by_email,
                            "Lead Created / Assigned",
                            None,
                            lead_record["status"],
                            lead_record.get("feedback_notes") or "Initial lead tracking started",
                        ),
                    )
                else:
                    for h in history_entries:
                        conn.execute(
                            """
                            INSERT INTO lead_tracker_activities (
                                id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                h.get("id") or f"act_{uuid.uuid4().hex[:10]}",
                                lead_id,
                                h.get("timestamp") or now_iso,
                                h.get("author_name", created_by),
                                h.get("author_email", created_by_email),
                                h.get("action", "Imported lead"),
                                h.get("old_status"),
                                h.get("new_status"),
                                h.get("notes"),
                            ),
                        )
        finally:
            conn.close()

    res = get_lead_by_id(lead_id, db_path=db_path) or {}
    if db_path is None:
        _write_lead_to_dsql(res)
        for h in history_entries or []:
            _write_activity_to_dsql(
                act_id=h.get("id") or f"act_{uuid.uuid4().hex[:10]}",
                lead_id=lead_id,
                timestamp=h.get("timestamp") or now_iso,
                author_name=h.get("author_name", created_by),
                author_email=h.get("author_email", created_by_email),
                action=h.get("action", "Imported lead"),
                old_status=h.get("old_status"),
                new_status=h.get("new_status"),
                notes=h.get("notes"),
            )
    return res


def update_lead(
    lead_id: str,
    update_data: dict[str, Any],
    db_path: Path | str | None = None,
    audit_activities: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """Updates specific columns of an existing lead (optionally appending audit activities atomically)."""
    now_iso = datetime.now(UTC).isoformat()
    allowed_columns = {
        "company_name", "contact_person", "contact_phone", "contact_email",
        "branch", "assigned_to", "assigned_to_email", "assigned_by", "assigned_date",
        "status", "transport_mode", "routing_type", "feedback_notes", "next_followup_date",
        "next_action", "quote_date", "rate_validity_date", "rate_validity_days",
        "target_shipment_date", "linked_entity_type", "linked_entity_id", "lead_source",
        "country", "report_sent_to", "report_sent_branch",
        "pipeline_status", "pipeline_remarks",
        "is_archived",
    }

    set_clauses: list[str] = ["updated_at = ?"]
    params: list[Any] = [now_iso]
    is_pg = _use_dsql_authoritative(db_path)

    effective_update = dict(update_data)
    if "report_sent_to" in effective_update or "report_sent_branch" in effective_update:
        from src.api.lead_tracker_seeder import resolve_report_sent_routing

        existing_meta_src = get_lead_by_id(lead_id, db_path=db_path) if (
            "linked_entity_id" not in effective_update and "company_name" not in effective_update
        ) else None
        dm_meta = resolve_entity_datamyne_meta(
            effective_update.get("linked_entity_type") or (existing_meta_src or {}).get("linked_entity_type"),
            effective_update.get("linked_entity_id") if "linked_entity_id" in effective_update else (existing_meta_src or {}).get("linked_entity_id"),
            effective_update.get("company_name") or (existing_meta_src or {}).get("company_name"),
        )
        raw_to = effective_update.get("report_sent_to") if "report_sent_to" in effective_update else (existing_meta_src or {}).get("report_sent_to")
        raw_br = effective_update.get("report_sent_branch") if "report_sent_branch" in effective_update else (existing_meta_src or {}).get("report_sent_branch")
        resolved_to, resolved_br = resolve_report_sent_routing(
            raw_to,
            raw_br,
            commodity_category=effective_update.get("commodity_category") or dm_meta.get("category"),
            entity_country=effective_update.get("country") or (existing_meta_src or {}).get("country") or dm_meta.get("country"),
            logged_by_name=effective_update.get("assigned_to") or (existing_meta_src or {}).get("assigned_to"),
            logged_by_email=effective_update.get("assigned_to_email") or (existing_meta_src or {}).get("assigned_to_email"),
        )
        effective_update["report_sent_to"] = resolved_to
        effective_update["report_sent_branch"] = resolved_br

    for k, v in effective_update.items():
        if k in allowed_columns:
            if k == "is_archived":
                v = bool(v) if is_pg else (1 if v else 0)
            set_clauses.append(f"{k} = ?")
            params.append(v)

    if "assigned_to" in effective_update and "assigned_to_email" not in effective_update:
        rep_email = SALES_REP_EMAILS.get(str(effective_update["assigned_to"]).strip().lower())
        if rep_email:
            set_clauses.append("assigned_to_email = ?")
            params.append(rep_email)

    params.append(lead_id)

    prepared_audits = [
        {
            "id": act.get("id") or f"act_{uuid.uuid4().hex[:10]}",
            "timestamp": act.get("timestamp") or now_iso,
            "author_name": act.get("author_name") or "Sales Coordinator",
            "author_email": act.get("author_email"),
            "action": act.get("action") or "Update",
            "old_status": act.get("old_status"),
            "new_status": act.get("new_status"),
            "notes": act.get("notes"),
        }
        for act in (audit_activities or [])
    ]

    if is_pg:
        from src.api.dsql_client import run_dsql_transaction

        def _tx_update(tx: Any) -> dict[str, Any] | None:
            existing_rows = tx.execute(
                "SELECT id FROM lead_tracker_items WHERE id = ?",
                (lead_id,),
                fetch_all=False,
            )
            if not existing_rows:
                return None
            tx.execute(
                f"UPDATE lead_tracker_items SET {', '.join(set_clauses)} WHERE id = ?",
                tuple(params),
            )
            for act in prepared_audits:
                _write_activity_to_dsql(
                    act_id=act["id"],
                    lead_id=lead_id,
                    timestamp=act["timestamp"],
                    author_name=act["author_name"],
                    author_email=act["author_email"],
                    action=act["action"],
                    old_status=act["old_status"],
                    new_status=act["new_status"],
                    notes=act["notes"],
                    strict=True,
                    tx=tx,
                )
            updated_rows = tx.execute(
                "SELECT * FROM lead_tracker_items WHERE id = ?",
                (lead_id,),
                fetch_all=False,
            )
            if not updated_rows:
                return None
            act_rows = tx.execute(
                """
                SELECT id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
                FROM lead_tracker_activities
                WHERE lead_id = ?
                ORDER BY timestamp ASC
                """,
                (lead_id,),
                fetch_all=True,
            )
            return _normalize_lead_dict(
                updated_rows[0],
                [_normalize_activity_dict(a) for a in act_rows],
            )

        return run_dsql_transaction(_tx_update)

    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            with conn:
                cur = conn.execute(
                    f"UPDATE lead_tracker_items SET {', '.join(set_clauses)} WHERE id = ?",
                    params,
                )
                if cur.rowcount == 0:
                    return None
                for act in prepared_audits:
                    conn.execute(
                        """
                        INSERT INTO lead_tracker_activities (
                            id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            act["id"],
                            lead_id,
                            act["timestamp"],
                            act["author_name"],
                            act["author_email"],
                            act["action"],
                            act["old_status"],
                            act["new_status"],
                            act["notes"],
                        ),
                    )
        finally:
            conn.close()

    res = get_lead_by_id(lead_id, db_path=db_path)
    if res and db_path is None:
        _write_lead_to_dsql(res)
        for act in prepared_audits:
            _write_activity_to_dsql(
                act_id=act["id"],
                lead_id=lead_id,
                timestamp=act["timestamp"],
                author_name=act["author_name"],
                author_email=act["author_email"],
                action=act["action"],
                old_status=act["old_status"],
                new_status=act["new_status"],
                notes=act["notes"],
            )
    return res


def delete_lead(lead_id: str, hard_delete: bool = False, db_path: Path | str | None = None) -> bool:
    """Soft-archives or permanently deletes a lead."""
    if _use_dsql_authoritative(db_path):
        existing = get_lead_by_id(lead_id, db_path=None)
        if not existing:
            return False
        return _delete_lead_from_dsql(lead_id, hard_delete=hard_delete, strict=True)

    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            with conn:
                if hard_delete:
                    cur = conn.execute("DELETE FROM lead_tracker_items WHERE id = ?", (lead_id,))
                else:
                    cur = conn.execute(
                        "UPDATE lead_tracker_items SET is_archived = 1, updated_at = ? WHERE id = ?",
                        (datetime.now(UTC).isoformat(), lead_id),
                    )
                if cur.rowcount > 0 and db_path is None:
                    _delete_lead_from_dsql(lead_id, hard_delete=hard_delete)
                return cur.rowcount > 0
        finally:
            conn.close()


def add_activity(lead_id: str, activity_data: dict[str, Any], db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Appends an activity/touchpoint and conditionally updates parent lead status & followup."""
    now_iso = datetime.now(UTC).isoformat()
    act_id = activity_data.get("id") or f"act_{uuid.uuid4().hex[:10]}"
    timestamp = activity_data.get("timestamp") or now_iso
    author_name = activity_data.get("author_name") or "Sales Coordinator"
    author_email = activity_data.get("author_email")
    action = activity_data.get("action") or "Note added"
    notes = activity_data.get("notes")
    clean_feedback_notes = notes.strip() if isinstance(notes, str) and notes.strip() else None
    next_followup = activity_data.get("next_followup_date")
    update_lead_notes = activity_data.get("update_lead_notes")
    if update_lead_notes is None:
        update_lead_notes = action not in ("Reassignment", "Lead Created / Assigned")

    if activity_data.get("report_sent_to") or activity_data.get("report_sent_branch"):
        from src.api.lead_tracker_seeder import resolve_report_sent_routing

        target_row = get_lead_by_id(lead_id, db_path=db_path)
        dm_meta = resolve_entity_datamyne_meta(
            (target_row or {}).get("linked_entity_type"),
            (target_row or {}).get("linked_entity_id"),
            (target_row or {}).get("company_name"),
        )
        resolved_to, resolved_br = resolve_report_sent_routing(
            activity_data.get("report_sent_to"),
            activity_data.get("report_sent_branch"),
            commodity_category=(target_row or {}).get("commodity_category") or dm_meta.get("category"),
            entity_country=(target_row or {}).get("country") or dm_meta.get("country"),
            logged_by_name=author_name or (target_row or {}).get("assigned_to"),
            logged_by_email=author_email or (target_row or {}).get("assigned_to_email"),
        )
        activity_data = {
            **activity_data,
            "report_sent_to": resolved_to,
            "report_sent_branch": resolved_br,
        }

    if _use_dsql_authoritative(db_path):
        from src.api.dsql_client import run_dsql_transaction

        def _tx_add_activity(tx: Any) -> dict[str, Any] | None:
            rows = tx.execute(
                "SELECT status FROM lead_tracker_items WHERE id = ?",
                (lead_id,),
                fetch_all=False,
            )
            if not rows:
                return None
            old_status = rows[0].get("status")
            new_status = activity_data.get("status") or activity_data.get("new_status") or old_status

            _write_activity_to_dsql(
                act_id=act_id,
                lead_id=lead_id,
                timestamp=timestamp,
                author_name=author_name,
                author_email=author_email,
                action=action,
                old_status=old_status,
                new_status=new_status,
                notes=notes,
                strict=True,
                tx=tx,
            )

            updates = ["updated_at = ?"]
            params_pg: list[Any] = [now_iso]
            if new_status and new_status != old_status:
                updates.append("status = ?")
                params_pg.append(new_status)
            if next_followup is not None:
                updates.append("next_followup_date = ?")
                params_pg.append(next_followup)
            if clean_feedback_notes and update_lead_notes:
                updates.append("feedback_notes = ?")
                params_pg.append(clean_feedback_notes)
            for col in ("report_sent_to", "report_sent_branch", "pipeline_status", "pipeline_remarks"):
                if activity_data.get(col):
                    updates.append(f"{col} = ?")
                    params_pg.append(str(activity_data[col]).strip())
            params_pg.append(lead_id)
            tx.execute(
                f"UPDATE lead_tracker_items SET {', '.join(updates)} WHERE id = ?",
                tuple(params_pg),
            )
            return {
                "id": act_id,
                "lead_id": lead_id,
                "timestamp": timestamp,
                "author_name": author_name,
                "author_email": author_email,
                "action": action,
                "old_status": old_status,
                "new_status": new_status,
                "notes": notes,
            }

        return run_dsql_transaction(_tx_add_activity)

    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            with conn:
                cur = conn.execute("SELECT status FROM lead_tracker_items WHERE id = ?", (lead_id,))
                row = cur.fetchone()
                if not row:
                    return None
                old_status = row["status"]
                new_status = activity_data.get("status") or activity_data.get("new_status") or old_status

                conn.execute(
                    """
                    INSERT INTO lead_tracker_activities (
                        id, lead_id, timestamp, author_name, author_email, action, old_status, new_status, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        act_id,
                        lead_id,
                        timestamp,
                        author_name,
                        author_email,
                        action,
                        old_status,
                        new_status,
                        notes,
                    ),
                )

                updates = ["updated_at = ?"]
                params: list[Any] = [now_iso]

                if new_status and new_status != old_status:
                    updates.append("status = ?")
                    params.append(new_status)

                if next_followup is not None:
                    updates.append("next_followup_date = ?")
                    params.append(next_followup)

                if clean_feedback_notes and update_lead_notes:
                    updates.append("feedback_notes = ?")
                    params.append(clean_feedback_notes)

                for col in ("report_sent_to", "report_sent_branch", "pipeline_status", "pipeline_remarks"):
                    if activity_data.get(col):
                        updates.append(f"{col} = ?")
                        params.append(str(activity_data[col]).strip())

                params.append(lead_id)
                conn.execute(
                    f"UPDATE lead_tracker_items SET {', '.join(updates)} WHERE id = ?",
                    params,
                )
        finally:
            conn.close()

    act_dict = {
        "id": act_id,
        "lead_id": lead_id,
        "timestamp": timestamp,
        "author_name": author_name,
        "author_email": author_email,
        "action": action,
        "old_status": old_status,
        "new_status": new_status,
        "notes": notes,
    }
    if db_path is None:
        _write_activity_to_dsql(
            act_id=act_id,
            lead_id=lead_id,
            timestamp=timestamp,
            author_name=author_name,
            author_email=author_email,
            action=action,
            old_status=old_status,
            new_status=new_status,
            notes=notes,
        )
        parent_lead = get_lead_by_id(lead_id, db_path=db_path)
        if parent_lead:
            _write_lead_to_dsql(parent_lead)

    return act_dict


def get_kpis(
    db_path: Path | str | None = None,
    owner_email: str | None = None,
    owner_name: str | None = None,
) -> dict[str, Any]:
    """Calculates executive KPI metrics in a single O(N) SQL aggregation pass."""
    today_str = date.today().isoformat()
    use_dsql = _use_dsql_authoritative(db_path)
    clauses: list[str] = [f"is_archived = {bool_literal(False, use_dsql=use_dsql)}"]
    params: list[Any] = [today_str]
    _append_owner_scope_clauses(clauses, params, owner_email=owner_email, owner_name=owner_name)
    where_sql = " AND ".join(clauses)

    row = (
        store_fetch_one(
            f"""
            SELECT
                COUNT(*) AS total_leads,
                SUM(CASE WHEN status NOT IN ('Won', 'Closed / Lost') THEN 1 ELSE 0 END) AS active_leads,
                SUM(CASE WHEN status = 'Quoted' THEN 1 ELSE 0 END) AS quoted_leads,
                SUM(CASE WHEN status = 'Won' THEN 1 ELSE 0 END) AS won_leads,
                SUM(CASE WHEN status NOT IN ('Won', 'Closed / Lost') AND next_followup_date IS NOT NULL AND next_followup_date < ? THEN 1 ELSE 0 END) AS overdue_leads
            FROM lead_tracker_items
            WHERE {where_sql}
            """,
            params,
            use_dsql=use_dsql,
            sqlite_connect=lambda: get_db_connection(db_path),
        )
        or {}
    )
    return {
        "total_leads": int(row.get("total_leads") or 0),
        "active_leads": int(row.get("active_leads") or 0),
        "quoted_leads": int(row.get("quoted_leads") or 0),
        "won_leads": int(row.get("won_leads") or 0),
        "overdue_leads": int(row.get("overdue_leads") or 0),
    }


def migrate_from_json_if_needed(
    json_path: Path | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Migrates existing lead_tracker.json leads and activities to SQLite if table is empty."""
    init_db(db_path)
    conn = get_db_connection(db_path)
    try:
        cur = conn.execute("SELECT COUNT(*) AS cnt FROM lead_tracker_items")
        if cur.fetchone()["cnt"] > 0:
            return 0  # Already hydrated
    finally:
        conn.close()

    if json_path is None:
        base_dir = Path(__file__).resolve().parent.parent.parent
        json_path = base_dir / "data" / "lead_tracker.json"

    count = 0
    if json_path.exists() and json_path.is_file():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            entities = data.get("entities", {})
            for lead in entities.values():
                create_lead(lead, db_path=db_path)
                count += 1
            logger.info("Lead Tracker SQLite: Migrated %d leads from %s", count, json_path)
            return count
        except Exception as err:
            logger.warning("Lead Tracker SQLite: Failed to migrate from json (%s)", err)

    # If no JSON or empty JSON, keep database clean and empty (no auto-seeding)
    return 0


def seed_from_excel_if_empty(db_path: Path | str | None = None) -> int:
    """Seeds initial leads from Phase2/Lead_Tracker.xlsx or deterministic fallback if DB is empty."""
    init_db(db_path)
    conn = get_db_connection(db_path)
    try:
        cur = conn.execute("SELECT COUNT(*) AS cnt FROM lead_tracker_items")
        if cur.fetchone()["cnt"] > 0:
            return 0
    finally:
        conn.close()

    count = 0
    try:
        items = seed_leads_from_excel()
        for item in items:
            item_dict = item.model_dump() if hasattr(item, "model_dump") else item.dict()
            create_lead(item_dict, db_path=db_path)
            count += 1
        logger.info("Lead Tracker SQLite: Seeded %d leads from Excel into SQLite", count)
    except Exception as err:
        logger.warning("Lead Tracker SQLite: Excel seeding failed (%s)", err)
    return count


def _s3_transfer_file(action: str, local_path: Path, s3_key: str) -> None:
    """Shared S3 file upload/download helper using runtime boto3 import for testability."""
    import boto3

    s3 = boto3.client("s3", region_name=settings.aws_region)
    if action == "upload":
        s3.upload_file(str(local_path), settings.s3_bucket, s3_key)
    elif action == "download":
        s3.download_file(settings.s3_bucket, s3_key, str(local_path))
    else:
        raise ValueError(f"Unsupported S3 transfer action: {action}")


def backup_db_to_s3(db_path: Path | str | None = None) -> bool:
    """Backs up the SQLite database file to AWS S3 using VACUUM INTO."""
    target_path = Path(db_path) if db_path and db_path != ":memory:" else get_storage_path()
    if not target_path.exists():
        return False

    temp_backup = target_path.with_name(f".backup_{uuid.uuid4().hex[:10]}.db")
    if temp_backup.exists():
        temp_backup.unlink()

    with _DB_LOCK:
        conn = get_db_connection(target_path)
        try:
            escaped_backup = str(temp_backup).replace("'", "''")
            conn.execute(f"VACUUM INTO '{escaped_backup}';")
        finally:
            conn.close()

    try:
        _s3_transfer_file("upload", temp_backup, S3_LEAD_TRACKER_DB_KEY)
        logger.info("Lead Tracker SQLite: Successfully backed up database to s3://%s/%s", settings.s3_bucket, S3_LEAD_TRACKER_DB_KEY)
        return True
    except Exception as err:
        logger.warning(
            "Lead Tracker SQLite: S3 backup failed: %s (Bucket: %s, Key: %s). "
            "Ensure AWS Lambda IAM role has s3:PutObject permissions.",
            err,
            settings.s3_bucket,
            S3_LEAD_TRACKER_DB_KEY,
        )
        return False
    finally:
        if temp_backup.exists():
            temp_backup.unlink()


def restore_db_from_s3(db_path: Path | str | None = None) -> bool:
    """Restores SQLite database from AWS S3 (e.g. AWS Lambda cold start)."""
    target_path = Path(db_path) if db_path and db_path != ":memory:" else get_storage_path()
    tmp_path = target_path.with_name(f".restore_{uuid.uuid4().hex[:10]}.db")
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        # Clean up stale WAL or SHM files if present
        for ext in ["-wal", "-shm"]:
            wal_file = target_path.with_name(target_path.name + ext)
            if wal_file.exists():
                wal_file.unlink()
        _s3_transfer_file("download", tmp_path, S3_LEAD_TRACKER_DB_KEY)
        if tmp_path.exists():
            os.replace(tmp_path, target_path)
        logger.info("Lead Tracker SQLite: Restored database from s3://%s/%s", settings.s3_bucket, S3_LEAD_TRACKER_DB_KEY)
        return True
    except Exception as err:
        logger.warning(
            "Lead Tracker SQLite: S3 restore failed or unavailable: %s (Bucket: %s, Key: %s). "
            "Ensure S3 bucket exists and Lambda IAM role has s3:GetObject permissions.",
            err,
            settings.s3_bucket,
            S3_LEAD_TRACKER_DB_KEY,
        )
        return False
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


_COUNTRY_INDEX_LOCK = threading.Lock()
_DATAMYNE_COUNTRY_INDEX: tuple[dict[str, str], dict[str, str]] | None = None
_DATAMYNE_META_INDEX: tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]] | None = None
_APOLLO_COUNTRY_INDEX: tuple[dict[str, str], dict[str, str]] | None = None


def clear_entity_country_cache() -> None:
    """Clears cached entity-to-country and DataMyne metadata lookup maps."""
    global _DATAMYNE_COUNTRY_INDEX, _DATAMYNE_META_INDEX, _APOLLO_COUNTRY_INDEX
    with _COUNTRY_INDEX_LOCK:
        _DATAMYNE_COUNTRY_INDEX = None
        _DATAMYNE_META_INDEX = None
        _APOLLO_COUNTRY_INDEX = None


def has_datamyne_country_index() -> bool:
    """Returns True when the DataMyne country index has been populated from Parquet."""
    with _COUNTRY_INDEX_LOCK:
        if _DATAMYNE_COUNTRY_INDEX is None:
            return False
        return bool(_DATAMYNE_COUNTRY_INDEX[0] or _DATAMYNE_COUNTRY_INDEX[1])


def is_mumbai_city(city: str | None) -> bool:
    """Return True when city string identifies Mumbai / Navi Mumbai."""
    return "mumbai" in (city or "").strip().lower()


def _load_datamyne_entity_meta_index() -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    global _DATAMYNE_COUNTRY_INDEX, _DATAMYNE_META_INDEX
    with _COUNTRY_INDEX_LOCK:
        if _DATAMYNE_META_INDEX is not None:
            return _DATAMYNE_META_INDEX
        country_id_map: dict[str, str] = {}
        country_name_map: dict[str, str] = {}
        meta_id_map: dict[str, dict[str, str]] = {}
        meta_name_map: dict[str, dict[str, str]] = {}
        con = None
        try:
            from src.api.database import get_cached_parquet_path
            from src.api.database import get_db_connection as get_duckdb_cursor

            con = get_duckdb_cursor()
            for dataset in (
                "datamyne",
                "datamyne_valid",
                "datamyne_missing",
                "datamyne_brazil",
                "datamyne_turkey",
            ):
                try:
                    p = get_cached_parquet_path(dataset)
                except Exception as path_err:
                    logger.warning("DataMyne country path unavailable for %s: %s", dataset, path_err)
                    continue
                if not p.exists():
                    continue
                rows = con.execute(
                    "SELECT id, company_name, country, category, city FROM read_parquet(?)",
                    [str(p)],
                ).fetchall()
                for eid, cname, country, category, city in rows:
                    clean_c = str(country or "").strip()
                    clean_cat = str(category or "").strip()
                    clean_city = str(city or "").strip()
                    meta = {"country": clean_c, "category": clean_cat, "city": clean_city}
                    if eid:
                        key_id = str(eid).strip().lower()
                        if clean_c:
                            country_id_map.setdefault(key_id, clean_c)
                        if clean_c or clean_cat or clean_city:
                            meta_id_map.setdefault(key_id, meta)
                    if cname:
                        key_name = str(cname).strip().lower()
                        if clean_c:
                            country_name_map.setdefault(key_name, clean_c)
                        if clean_c or clean_cat or clean_city:
                            meta_name_map.setdefault(key_name, meta)
        except Exception as err:
            logger.warning("DataMyne country index load notice: %s", err)
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
        if country_id_map or country_name_map:
            _DATAMYNE_COUNTRY_INDEX = (country_id_map, country_name_map)
        if meta_id_map or meta_name_map:
            _DATAMYNE_META_INDEX = (meta_id_map, meta_name_map)
        return (meta_id_map, meta_name_map)


def _load_datamyne_country_index() -> tuple[dict[str, str], dict[str, str]]:
    with _COUNTRY_INDEX_LOCK:
        if _DATAMYNE_COUNTRY_INDEX is not None:
            return _DATAMYNE_COUNTRY_INDEX
    _load_datamyne_entity_meta_index()
    with _COUNTRY_INDEX_LOCK:
        return _DATAMYNE_COUNTRY_INDEX or ({}, {})


def resolve_entity_datamyne_meta(
    entity_type: str | None,
    entity_id: str | None,
    company_name: str | None = None,
) -> dict[str, str]:
    """Resolve country, commodity category, and city for a DataMyne-linked entity."""
    et = (entity_type or "").strip().lower()
    eid = (entity_id or "").strip().lower()
    cname = (company_name or "").strip().lower()

    if et == "datamyne" or eid.startswith("dm-"):
        meta: dict[str, str] = {}
        id_map, name_map = _load_datamyne_entity_meta_index()
        if eid and eid in id_map:
            meta = dict(id_map[eid])
        elif cname and cname in name_map:
            meta = dict(name_map[cname])

        if not meta.get("category"):
            try:
                from src.api.snehal_phase2_seed import SNEHAL_PHASE2_ENTRIES

                for entry in SNEHAL_PHASE2_ENTRIES:
                    e_id = str(entry.get("entity_id") or "").strip().lower()
                    e_name = str(entry.get("company_name") or "").strip().lower()
                    if (eid and eid == e_id) or (cname and cname == e_name):
                        meta.setdefault("category", "Perishables")
                        if not meta.get("city") and "[phase 2 - mumbai]" in str(entry.get("note") or "").lower():
                            meta["city"] = "Mumbai"
                        break
            except Exception:
                pass
        return meta
    return {}


def _load_apollo_country_index() -> tuple[dict[str, str], dict[str, str]]:
    global _APOLLO_COUNTRY_INDEX
    with _COUNTRY_INDEX_LOCK:
        if _APOLLO_COUNTRY_INDEX is not None:
            return _APOLLO_COUNTRY_INDEX
        id_map: dict[str, str] = {}
        name_map: dict[str, str] = {}
        con = None
        try:
            from src.api.database import get_cached_parquet_path
            from src.api.database import get_db_connection as get_duckdb_cursor

            p = get_cached_parquet_path("apollo")
            if p.exists():
                con = get_duckdb_cursor()
                rows = con.execute(
                    "SELECT organization_id, organization_name, hq_country FROM read_parquet(?) "
                    "WHERE hq_country IS NOT NULL AND trim(hq_country) != ''",
                    [str(p)],
                ).fetchall()
                for eid, cname, country in rows:
                    clean_c = str(country or "").strip()
                    if not clean_c:
                        continue
                    if eid:
                        id_map.setdefault(str(eid).strip().lower(), clean_c)
                    if cname:
                        name_map.setdefault(str(cname).strip().lower(), clean_c)
        except Exception as err:
            logger.warning("Apollo country index load notice: %s", err)
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
        if id_map or name_map:
            _APOLLO_COUNTRY_INDEX = (id_map, name_map)
        return (id_map, name_map)


def resolve_entity_country(
    entity_type: str | None,
    entity_id: str | None,
    company_name: str | None = None,
) -> str | None:
    """Resolves a lead's canonical country from its linked dataset/entity."""
    et = (entity_type or "").strip().lower()
    eid = (entity_id or "").strip().lower()
    cname = (company_name or "").strip().lower()

    if et in ("hot_leads", "jfll_customer"):
        return "India"

    if et == "datamyne" or eid.startswith("dm-"):
        id_map, name_map = _load_datamyne_country_index()
        if eid and eid in id_map:
            return id_map[eid]
        if cname and cname in name_map:
            return name_map[cname]
        if eid.startswith(("dm-val-", "dm-mis-")):
            return "India"
        return None

    if et == "apollo":
        id_map, name_map = _load_apollo_country_index()
        if eid and eid in id_map:
            return id_map[eid]
        if cname and cname in name_map:
            return name_map[cname]
        return None

    return None


def backfill_missing_lead_countries(db_path: Path | str | None = None) -> int:
    """Idempotently populates missing `country` values on existing tracked leads."""
    use_dsql = _use_dsql_authoritative(db_path)
    missing_rows = store_fetch_all(
        """
        SELECT id, company_name, linked_entity_type, linked_entity_id, country
        FROM lead_tracker_items
        WHERE (country IS NULL OR TRIM(COALESCE(country, '')) = '')
        """,
        [],
        use_dsql=use_dsql,
        sqlite_connect=lambda: get_db_connection(db_path),
    )
    if not missing_rows:
        return 0

    updates: list[tuple[str, str]] = []
    for row in missing_rows:
        resolved = resolve_entity_country(
            row.get("linked_entity_type"),
            row.get("linked_entity_id"),
            row.get("company_name"),
        )
        if resolved:
            updates.append((resolved, str(row["id"])))

    if not updates:
        return 0

    now_iso = datetime.now(UTC).isoformat()
    if use_dsql:
        from src.api.dsql_client import run_dsql_transaction

        total_updated = 0
        chunk_size = 25
        for start in range(0, len(updates), chunk_size):
            batch = updates[start : start + chunk_size]

            def _tx_backfill(tx: Any, rows_batch: list[tuple[str, str]] = batch) -> int:
                for country_val, lid in rows_batch:
                    tx.execute(
                        "UPDATE lead_tracker_items SET country = ?, updated_at = ? WHERE id = ?",
                        (country_val, now_iso, lid),
                    )
                return len(rows_batch)

            total_updated += int(run_dsql_transaction(_tx_backfill))
        return total_updated

    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            with conn:
                for country_val, lid in updates:
                    conn.execute(
                        "UPDATE lead_tracker_items SET country = ?, updated_at = ? WHERE id = ?",
                        (country_val, now_iso, lid),
                    )
        finally:
            conn.close()

    if db_path is None:
        from src.api.dsql_client import is_dsql_enabled

        if is_dsql_enabled():
            for country_val, lid in updates:
                try:
                    lead_row = get_lead_by_id(lid, db_path=db_path)
                    if lead_row:
                        _write_lead_to_dsql(lead_row)
                except Exception as err:
                    logger.debug("DSQL country backfill sync notice for %s: %s", lid, err)

    return len(updates)


def deduplicate_per_user_tracker_rows(db_path: Path | str | None = None) -> int:
    """Idempotently archives duplicate active rows for the same owner and company, merging metadata."""
    use_dsql = _use_dsql_authoritative(db_path)
    archived_false = bool_literal(False, use_dsql=use_dsql)
    rows = store_fetch_all(
        f"""
        SELECT * FROM lead_tracker_items
        WHERE is_archived = {archived_false}
        ORDER BY updated_at DESC, created_at DESC
        """,
        [],
        use_dsql=use_dsql,
        sqlite_connect=lambda: get_db_connection(db_path),
    )
    if not rows:
        return 0

    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        raw_email = (row.get("assigned_to_email") or "").strip().lower()
        raw_name = (row.get("assigned_to") or "").strip().lower()
        owner_key = raw_email or SALES_REP_EMAILS.get(raw_name, "") or raw_name
        comp_key = " ".join((row.get("company_name") or "").strip().lower().split())
        if not owner_key or not comp_key:
            continue
        groups.setdefault((owner_key, comp_key), []).append(dict(row))

    merge_fields = (
        "country",
        "report_sent_to",
        "report_sent_branch",
        "feedback_notes",
        "next_followup_date",
        "next_action",
        "contact_person",
        "contact_phone",
        "contact_email",
        "linked_entity_id",
        "lead_source",
    )
    actions: list[tuple[str, dict[str, Any], list[str]]] = []

    for (owner_key, _comp_key), group in groups.items():
        if len(group) < 2:
            continue
        ranked = sorted(
            group,
            key=lambda r: (
                bool((r.get("report_sent_to") or "").strip() or (r.get("report_sent_branch") or "").strip()),
                bool((r.get("country") or "").strip()),
                str(r.get("status") or "") == "Won",
                bool((r.get("assigned_to_email") or "").strip()),
                str(r.get("updated_at") or ""),
                str(r.get("created_at") or ""),
                str(r.get("id") or ""),
            ),
            reverse=True,
        )
        keeper = ranked[0]
        dups = ranked[1:]
        keeper_patch: dict[str, Any] = {}
        if not (keeper.get("assigned_to_email") or "").strip() and "@" in owner_key:
            keeper_patch["assigned_to_email"] = owner_key
        for field in merge_fields:
            if not str(keeper.get(field) or "").strip():
                for dup in dups:
                    val = dup.get(field)
                    if str(val or "").strip():
                        keeper_patch[field] = val
                        break
        dup_ids = [str(d["id"]) for d in dups if d.get("id")]
        if dup_ids:
            actions.append((str(keeper["id"]), keeper_patch, dup_ids))

    if not actions:
        return 0

    now_iso = datetime.now(UTC).isoformat()
    archived_true = bool_literal(True, use_dsql=use_dsql)

    if use_dsql:
        from src.api.dsql_client import run_dsql_transaction

        archived_count = 0
        chunk_size = 15
        for start in range(0, len(actions), chunk_size):
            batch = actions[start : start + chunk_size]

            def _tx_dedup(tx: Any, ops: list[tuple[str, dict[str, Any], list[str]]] = batch) -> int:
                cnt = 0
                for keeper_id, patch, dup_ids in ops:
                    if patch:
                        sets = [f"{col} = ?" for col in patch] + ["updated_at = ?"]
                        params = [*patch.values(), now_iso, keeper_id]
                        tx.execute(
                            f"UPDATE lead_tracker_items SET {', '.join(sets)} WHERE id = ?",
                            tuple(params),
                        )
                    for did in dup_ids:
                        tx.execute(
                            "UPDATE lead_tracker_activities SET lead_id = ? WHERE lead_id = ?",
                            (keeper_id, did),
                        )
                        tx.execute(
                            f"UPDATE lead_tracker_items SET is_archived = {archived_true}, updated_at = ? WHERE id = ?",
                            (now_iso, did),
                        )
                        cnt += 1
                return cnt

            archived_count += int(run_dsql_transaction(_tx_dedup))
        return archived_count

    archived_count = 0
    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            with conn:
                for keeper_id, patch, dup_ids in actions:
                    if patch:
                        sets = [f"{col} = ?" for col in patch] + ["updated_at = ?"]
                        params = [*patch.values(), now_iso, keeper_id]
                        conn.execute(
                            f"UPDATE lead_tracker_items SET {', '.join(sets)} WHERE id = ?",
                            tuple(params),
                        )
                    for did in dup_ids:
                        conn.execute(
                            "UPDATE lead_tracker_activities SET lead_id = ? WHERE lead_id = ?",
                            (keeper_id, did),
                        )
                        conn.execute(
                            f"UPDATE lead_tracker_items SET is_archived = {archived_true}, updated_at = ? WHERE id = ?",
                            (now_iso, did),
                        )
                        archived_count += 1
        finally:
            conn.close()

    return archived_count
