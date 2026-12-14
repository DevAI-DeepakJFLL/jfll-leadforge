"""SQLite persistence layer for Hot Leads contact enrichments and updates.

Persists sales coordinator contact additions (phone numbers, contact persons, emails)
directly to the persistent SQLite database, ensuring changes are durable, ACID-compliant,
and shared across all coordinators without relying on browser local storage.
"""

import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.api.lead_tracker_db import (
    _DB_LOCK,
    _use_dsql_authoritative,
    get_db_connection,
    get_storage_path,
)

logger = logging.getLogger(__name__)

_SCHEMA_INITIALIZED: set[tuple[Any, ...]] = set()

_HOT_LEAD_UPSERT_SQL = """
INSERT INTO hot_lead_contacts (
    sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
) VALUES (
    ?, ?, ?, ?, ?, ?, ?, ?, ?
) ON CONFLICT (sr_no) DO UPDATE SET
    customer_name = COALESCE(?, hot_lead_contacts.customer_name),
    gstin = COALESCE(?, hot_lead_contacts.gstin),
    phone = COALESCE(?, hot_lead_contacts.phone),
    contact_person = COALESCE(?, hot_lead_contacts.contact_person),
    email = COALESCE(?, hot_lead_contacts.email),
    notes = COALESCE(?, hot_lead_contacts.notes),
    updated_at = EXCLUDED.updated_at,
    updated_by = EXCLUDED.updated_by
RETURNING sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
""".strip()


def reset_hot_leads_schema_cache() -> None:
    """Clears per-target DDL initialization cache (useful for test resets)."""
    with _DB_LOCK:
        _SCHEMA_INITIALIZED.clear()


def _schema_target_key(db_path: Path | str | None) -> tuple[Any, ...] | None:
    if _use_dsql_authoritative(db_path):
        from src.api import dsql_client

        return (
            "dsql",
            dsql_client.get_dsql_endpoint() or "",
            getattr(dsql_client, "_RESET_EPOCH", 0),
        )
    if db_path is not None and str(db_path) == ":memory:":
        return None
    target_path = Path(db_path) if db_path is not None else get_storage_path()
    return ("sqlite", str(target_path.resolve()))


def _normalize_hot_lead_row(row: Any) -> dict[str, Any]:
    raw_updated = row["updated_at"]
    updated_str = (
        raw_updated.isoformat()
        if hasattr(raw_updated, "isoformat")
        else str(raw_updated or "")
    )
    return {
        "sr_no": int(row["sr_no"]),
        "customer_name": row["customer_name"],
        "gstin": row["gstin"],
        "phone": row["phone"],
        "contact_person": row["contact_person"],
        "email": row["email"],
        "notes": row["notes"],
        "updated_at": updated_str,
        "updated_by": row["updated_by"],
    }


def init_hot_leads_db(
    db_path: Path | str | None = None,
    *,
    allow_sqlite_fallback_on_dsql_error: bool = False,
) -> None:
    """Initializes the hot_lead_contacts table and associated index once per DB target."""
    if _use_dsql_authoritative(db_path):
        target_key = _schema_target_key(db_path)
        if target_key in _SCHEMA_INITIALIZED:
            return
        dsql_ready = False
        with _DB_LOCK:
            target_key = _schema_target_key(db_path)
            if target_key in _SCHEMA_INITIALIZED:
                return
            try:
                from src.api.dsql_client import init_dsql_schema

                init_dsql_schema()
                if target_key is not None:
                    _SCHEMA_INITIALIZED.add(target_key)
                dsql_ready = True
            except Exception as err:
                if not allow_sqlite_fallback_on_dsql_error:
                    raise
                logger.warning(
                    "Hot Leads: Failed to initialize Aurora DSQL schema: %s; initializing SQLite fallback.",
                    err,
                )
        if dsql_ready:
            return

    target_path = Path(db_path) if db_path and str(db_path) != ":memory:" else get_storage_path()
    target_key = (
        None
        if (db_path is not None and str(db_path) == ":memory:")
        else ("sqlite", str(target_path.resolve()))
    )
    if target_key is not None and target_key in _SCHEMA_INITIALIZED and target_path.exists():
        return

    with _DB_LOCK:
        if target_key is not None and target_key in _SCHEMA_INITIALIZED and target_path.exists():
            return

        # In AWS Lambda without active DSQL, restore SQLite database from S3 if missing
        if os.getenv("AWS_LAMBDA_FUNCTION_NAME") and (db_path is None or str(db_path) != ":memory:"):
            try:
                from src.api.lead_tracker_db import restore_db_from_s3

                if not target_path.exists():
                    restore_db_from_s3(target_path)
            except Exception as err:
                logger.debug("Hot Leads: S3 restore check skipped: %s", err)

        conn = get_db_connection(db_path)
        try:
            with conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS hot_lead_contacts (
                        sr_no INTEGER PRIMARY KEY,
                        customer_name TEXT,
                        gstin TEXT,
                        phone TEXT,
                        contact_person TEXT,
                        email TEXT,
                        notes TEXT,
                        updated_at TEXT NOT NULL,
                        updated_by TEXT
                    );
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_hot_lead_contacts_sr_no
                    ON hot_lead_contacts(sr_no);
                """)
        finally:
            conn.close()
        if target_key is not None:
            _SCHEMA_INITIALIZED.add(target_key)


def get_all_hot_lead_contacts(db_path: Path | str | None = None) -> dict[int, dict[str, Any]]:
    """Returns all hot lead contact overrides indexed by sr_no."""
    init_hot_leads_db(db_path, allow_sqlite_fallback_on_dsql_error=True)

    # 1. When DSQL is authoritative, query Aurora DSQL directly
    if _use_dsql_authoritative(db_path):
        try:
            from src.api.dsql_client import execute_dsql_query

            sql = """
                SELECT sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
                FROM hot_lead_contacts
            """
            rows = execute_dsql_query(sql, fetch_all=True)
            results: dict[int, dict[str, Any]] = {}
            for row in rows or []:
                norm = _normalize_hot_lead_row(row)
                results[norm["sr_no"]] = norm
            return results
        except Exception as err:
            logger.warning("Hot Leads: Failed to query contacts from Aurora DSQL: %s; falling back to SQLite.", err)

    # 2. SQLite local database (or test isolation when custom db_path is provided)
    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            cursor = conn.execute("""
                SELECT sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
                FROM hot_lead_contacts
            """)
            results = {}
            for row in cursor.fetchall():
                norm = _normalize_hot_lead_row(row)
                results[norm["sr_no"]] = norm
            return results
        finally:
            conn.close()


def get_hot_lead_contact(sr_no: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Returns contact details for a specific hot lead by sr_no."""
    init_hot_leads_db(db_path, allow_sqlite_fallback_on_dsql_error=True)

    # 1. When DSQL is authoritative, query Aurora DSQL directly
    if _use_dsql_authoritative(db_path):
        try:
            from src.api.dsql_client import execute_dsql_query

            sql = """
                SELECT sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
                FROM hot_lead_contacts
                WHERE sr_no = ?
            """
            rows = execute_dsql_query(sql, (sr_no,), fetch_all=False)
            if not rows:
                return None
            return _normalize_hot_lead_row(rows[0])
        except Exception as err:
            logger.warning("Hot Leads: Failed to query contact %d from Aurora DSQL: %s; falling back to SQLite.", sr_no, err)

    # 2. SQLite local database
    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            cursor = conn.execute(
                """
                SELECT sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
                FROM hot_lead_contacts
                WHERE sr_no = ?
                """,
                (sr_no,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return _normalize_hot_lead_row(row)
        finally:
            conn.close()


def _upsert_params(
    sr_no: int,
    customer_name: str | None,
    gstin: str | None,
    phone: str | None,
    contact_person: str | None,
    email: str | None,
    notes: str | None,
    updated_at: str,
    updated_by: str,
) -> tuple[Any, ...]:
    return (
        sr_no,
        customer_name,
        gstin,
        phone,
        contact_person,
        email,
        notes,
        updated_at,
        updated_by,
        customer_name,
        gstin,
        phone,
        contact_person,
        email,
        notes,
    )


def _write_hot_lead_to_dsql(
    sr_no: int,
    customer_name: str | None,
    gstin: str | None,
    phone: str | None,
    contact_person: str | None,
    email: str | None,
    notes: str | None,
    updated_at: str,
    updated_by: str | None,
    strict: bool = False,
) -> dict[str, Any] | None:
    """Writes hot lead contact enrichment atomically to Aurora DSQL using SQL COALESCE."""
    try:
        from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

        if not is_dsql_enabled():
            return None

        updater = (updated_by or "").strip() or "Sales Coordinator"
        params = _upsert_params(
            sr_no,
            customer_name,
            gstin,
            phone,
            contact_person,
            email,
            notes,
            updated_at,
            updater,
        )
        rows = execute_dsql_query(_HOT_LEAD_UPSERT_SQL, params, fetch_all=False)
        if rows:
            return _normalize_hot_lead_row(rows[0])
        return {
            "sr_no": sr_no,
            "customer_name": customer_name,
            "gstin": gstin,
            "phone": phone,
            "contact_person": contact_person,
            "email": email,
            "notes": notes,
            "updated_at": updated_at,
            "updated_by": updater,
        }
    except Exception as err:
        logger.warning("Hot Leads: Failed to sync contact to Aurora DSQL: %s", err)
        if strict:
            raise
        return None


def upsert_hot_lead_contact(
    sr_no: int,
    phone: str | None = None,
    contact_person: str | None = None,
    email: str | None = None,
    notes: str | None = None,
    customer_name: str | None = None,
    gstin: str | None = None,
    updated_by: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Atomically upserts hot lead contact info via SQL COALESCE without clobbering concurrent edits."""
    init_hot_leads_db(db_path)
    now_iso = datetime.now(UTC).isoformat()
    clean_customer = customer_name or None
    clean_gstin = gstin or None
    clean_phone = phone.strip() if phone is not None else None
    clean_person = contact_person.strip() if contact_person is not None else None
    clean_email = email.strip() if email is not None else None
    clean_notes = notes.strip() if notes is not None else None
    effective_updater = (updated_by or "").strip() or "Sales Coordinator"

    if _use_dsql_authoritative(db_path):
        res = _write_hot_lead_to_dsql(
            sr_no=sr_no,
            customer_name=clean_customer,
            gstin=clean_gstin,
            phone=clean_phone,
            contact_person=clean_person,
            email=clean_email,
            notes=clean_notes,
            updated_at=now_iso,
            updated_by=effective_updater,
            strict=True,
        )
        assert res is not None
    else:
        params = _upsert_params(
            sr_no,
            clean_customer,
            clean_gstin,
            clean_phone,
            clean_person,
            clean_email,
            clean_notes,
            now_iso,
            effective_updater,
        )
        with _DB_LOCK:
            conn = get_db_connection(db_path)
            try:
                with conn:
                    cur = conn.execute(_HOT_LEAD_UPSERT_SQL, params)
                    row = cur.fetchone()
                    res = _normalize_hot_lead_row(row) if row else {
                        "sr_no": sr_no,
                        "customer_name": clean_customer,
                        "gstin": clean_gstin,
                        "phone": clean_phone,
                        "contact_person": clean_person,
                        "email": clean_email,
                        "notes": clean_notes,
                        "updated_at": now_iso,
                        "updated_by": effective_updater,
                    }
            finally:
                conn.close()

        if os.getenv("AWS_LAMBDA_FUNCTION_NAME") and (db_path is None or str(db_path) != ":memory:"):
            from src.api.lead_tracker_db import backup_db_to_s3

            if not backup_db_to_s3(Path(db_path) if db_path else get_storage_path()):
                raise RuntimeError("Hot Leads: Failed to persist SQLite backup to S3 on Lambda.")

    try:
        from src.services.report_service import clear_search_report_companies_cache

        clear_search_report_companies_cache()
    except Exception as err:
        logger.debug("Hot Leads: Report cache invalidation skipped: %s", err)
    return res
