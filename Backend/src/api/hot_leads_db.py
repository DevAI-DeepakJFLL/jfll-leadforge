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

from src.api.lead_tracker_db import _DB_LOCK, get_db_connection

logger = logging.getLogger(__name__)


def init_hot_leads_db(db_path: Path | str | None = None) -> None:
    """Initializes the hot_lead_contacts table and associated index."""
    try:
        from src.api.dsql_client import init_dsql_schema, is_dsql_enabled
        if is_dsql_enabled():
            init_dsql_schema()
    except Exception as err:
        logger.warning("Could not auto-initialize DSQL schema for hot leads: %s", err)

    # In AWS Lambda environment without active DSQL, restore SQLite database from S3 if missing
    if os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        try:
            from src.api.lead_tracker_db import get_storage_path, restore_db_from_s3
            target_path = Path(db_path) if db_path and db_path != ":memory:" else get_storage_path()
            if not target_path.exists():
                restore_db_from_s3(target_path)
        except Exception as err:
            logger.debug("Hot Leads: S3 restore check skipped: %s", err)

    with _DB_LOCK:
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


def get_all_hot_lead_contacts(db_path: Path | str | None = None) -> dict[int, dict[str, Any]]:
    """Returns all hot lead contact overrides indexed by sr_no."""
    init_hot_leads_db(db_path)

    # 1. When running in production/runtime (db_path is None or standard storage), query Aurora DSQL first
    if db_path is None:
        try:
            from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

            if is_dsql_enabled():
                sql = """
                    SELECT sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
                    FROM hot_lead_contacts
                """
                rows = execute_dsql_query(sql, fetch_all=True)
                results: dict[int, dict[str, Any]] = {}
                for row in rows or []:
                    sr = int(row["sr_no"])
                    results[sr] = {
                        "sr_no": sr,
                        "customer_name": row.get("customer_name"),
                        "gstin": row.get("gstin"),
                        "phone": row.get("phone"),
                        "contact_person": row.get("contact_person"),
                        "email": row.get("email"),
                        "notes": row.get("notes"),
                        "updated_at": str(row.get("updated_at") or ""),
                        "updated_by": row.get("updated_by"),
                    }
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
            results: dict[int, dict[str, Any]] = {}
            for row in cursor.fetchall():
                sr = int(row["sr_no"])
                results[sr] = {
                    "sr_no": sr,
                    "customer_name": row["customer_name"],
                    "gstin": row["gstin"],
                    "phone": row["phone"],
                    "contact_person": row["contact_person"],
                    "email": row["email"],
                    "notes": row["notes"],
                    "updated_at": row["updated_at"],
                    "updated_by": row["updated_by"],
                }
            return results
        finally:
            conn.close()


def get_hot_lead_contact(sr_no: int, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Returns contact details for a specific hot lead by sr_no."""
    init_hot_leads_db(db_path)

    # 1. When running in production/runtime (db_path is None), query Aurora DSQL first
    if db_path is None:
        try:
            from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

            if is_dsql_enabled():
                sql = """
                    SELECT sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
                    FROM hot_lead_contacts
                    WHERE sr_no = ?
                """
                rows = execute_dsql_query(sql, (sr_no,), fetch_all=False)
                if not rows:
                    return None
                row = rows[0]
                return {
                    "sr_no": int(row["sr_no"]),
                    "customer_name": row.get("customer_name"),
                    "gstin": row.get("gstin"),
                    "phone": row.get("phone"),
                    "contact_person": row.get("contact_person"),
                    "email": row.get("email"),
                    "notes": row.get("notes"),
                    "updated_at": str(row.get("updated_at") or ""),
                    "updated_by": row.get("updated_by"),
                }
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
            return {
                "sr_no": int(row["sr_no"]),
                "customer_name": row["customer_name"],
                "gstin": row["gstin"],
                "phone": row["phone"],
                "contact_person": row["contact_person"],
                "email": row["email"],
                "notes": row["notes"],
                "updated_at": row["updated_at"],
                "updated_by": row["updated_by"],
            }
        finally:
            conn.close()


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
) -> bool:
    """Writes hot lead contact enrichment to Aurora DSQL when enabled."""
    try:
        from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

        if not is_dsql_enabled():
            return False

        sql = """
        INSERT INTO hot_lead_contacts (
            sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?
        ) ON CONFLICT (sr_no) DO UPDATE SET
            customer_name = EXCLUDED.customer_name,
            gstin = EXCLUDED.gstin,
            phone = EXCLUDED.phone,
            contact_person = EXCLUDED.contact_person,
            email = EXCLUDED.email,
            notes = EXCLUDED.notes,
            updated_at = EXCLUDED.updated_at,
            updated_by = EXCLUDED.updated_by;
        """.strip()

        params = (
            sr_no,
            customer_name,
            gstin,
            phone,
            contact_person,
            email,
            notes,
            updated_at,
            updated_by or "Sales Coordinator",
        )
        execute_dsql_query(sql, params)
        return True
    except Exception as err:
        logger.warning("Hot Leads: Failed to sync contact to Aurora DSQL: %s", err)
        if strict:
            raise
        return False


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
    """Upserts hot lead contact information into SQLite.

    If a field is provided as a non-empty string, it updates the record.
    If existing record exists, preserves unmentioned fields.
    """
    init_hot_leads_db(db_path)
    now_iso = datetime.now(UTC).isoformat()
    clean_phone = phone.strip() if phone is not None else None
    clean_person = contact_person.strip() if contact_person is not None else None
    clean_email = email.strip() if email is not None else None
    clean_notes = notes.strip() if notes is not None else None
    effective_updater = (updated_by or "").strip() or "Sales Coordinator"

    res: dict[str, Any]
    with _DB_LOCK:
        # Read-modify-write under lock so concurrent partial edits don't overwrite sibling fields
        existing = get_hot_lead_contact(sr_no, db_path=db_path)

        final_customer = customer_name or (existing.get("customer_name") if existing else None)
        final_gstin = gstin or (existing.get("gstin") if existing else None)
        final_phone = clean_phone if phone is not None else (existing.get("phone") if existing else None)
        final_person = clean_person if contact_person is not None else (existing.get("contact_person") if existing else None)
        final_email = clean_email if email is not None else (existing.get("email") if existing else None)
        final_notes = clean_notes if notes is not None else (existing.get("notes") if existing else None)

        conn = get_db_connection(db_path)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO hot_lead_contacts (
                        sr_no, customer_name, gstin, phone, contact_person, email, notes, updated_at, updated_by
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(sr_no) DO UPDATE SET
                        customer_name = excluded.customer_name,
                        gstin = excluded.gstin,
                        phone = excluded.phone,
                        contact_person = excluded.contact_person,
                        email = excluded.email,
                        notes = excluded.notes,
                        updated_at = excluded.updated_at,
                        updated_by = excluded.updated_by
                    """,
                    (
                        sr_no,
                        final_customer,
                        final_gstin,
                        final_phone,
                        final_person,
                        final_email,
                        final_notes,
                        now_iso,
                        effective_updater,
                    ),
                )

            res = {
                "sr_no": sr_no,
                "customer_name": final_customer,
                "gstin": final_gstin,
                "phone": final_phone,
                "contact_person": final_person,
                "email": final_email,
                "notes": final_notes,
                "updated_at": now_iso,
                "updated_by": effective_updater,
            }
        finally:
            conn.close()

    # Perform remote DSQL sync and S3 backup OUTSIDE _DB_LOCK to prevent self-deadlock on backup_db_to_s3
    if db_path is None:
        _write_hot_lead_to_dsql(
            sr_no=sr_no,
            customer_name=res["customer_name"],
            gstin=res["gstin"],
            phone=res["phone"],
            contact_person=res["contact_person"],
            email=res["email"],
            notes=res["notes"],
            updated_at=now_iso,
            updated_by=effective_updater,
            strict=True,
        )
    if os.getenv("AWS_LAMBDA_FUNCTION_NAME") and (db_path is None or db_path != ":memory:"):
        try:
            from src.api.lead_tracker_db import backup_db_to_s3, get_storage_path
            backup_db_to_s3(Path(db_path) if db_path else get_storage_path())
        except Exception as err:
            logger.warning("Hot Leads: Failed to trigger S3 backup: %s", err)
    try:
        from src.services.report_service import clear_search_report_companies_cache
        clear_search_report_companies_cache()
    except Exception as err:
        logger.debug("Hot Leads: Report cache invalidation skipped: %s", err)
    return res
