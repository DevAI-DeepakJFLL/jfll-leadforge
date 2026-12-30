"""FastAPI router and persistence controller for sales coordinator approach logs and active conversions."""

import json
import os
import re
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, status
from pydantic import BaseModel

from src.api.access_control import ROOT_ADMIN_EMAILS, Permission, has_permission
from src.api.approach_models import (
    FUNNEL_RANKS,
    MANDATORY_NOTE_STATUSES,
    ApproachEntityType,
    ApproachLogCreate,
    ApproachLogEntry,
    BulkStatusesResponse,
    ConvertToActiveRequest,
    EntityApproachHistory,
    SalesAction,
    SalesStatus,
    UserStatusSummary,
)
from src.api.config import settings
from src.api.helpers import require_permission
from src.api.logger import logger

approach_router = APIRouter(prefix="/api/v1/approach-logs", tags=["Sales Approach Logs"])

_FILE_LOCK = threading.Lock()
_CACHED_DATA: dict[str, Any] | None = None
_CACHED_MTIME: float | None = None
_CACHED_STORAGE_KEY: str | None = None
_LAST_S3_SYNC: float = 0.0
_S3_SYNC_STATE: str = "unknown"

S3_APPROACH_LOGS_KEY = "data/approach_logs.json"

_DEEPAK_TEST_EMAILS = ("deepak@jfll.com", "deepak.naidu@jfll.com")
_DEEPAK_TEST_NAMES = ("deepak naidu",)
_EMO_TRANS_SUBSTRING = "emo trans"
_DEEPAK_EMO_CLEANUP_DONE = False
_DEEPAK_EMO_CLEANUP_LOCK = threading.Lock()
_BRANCH_BACKFILL_DONE = False
_BRANCH_BACKFILL_LOCK = threading.Lock()


def _is_s3_not_found(err: Exception) -> bool:
    if isinstance(err, FileNotFoundError):
        return True
    resp = getattr(err, "response", None)
    if not isinstance(resp, dict):
        return False
    code = str(resp.get("Error", {}).get("Code", ""))
    http_status = resp.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in ("NoSuchKey", "404", "NotFound") or http_status == 404


def _is_s3_backup_enabled(force_s3: bool = False) -> bool:
    return bool(
        force_s3
        or os.getenv("AWS_LAMBDA_FUNCTION_NAME")
        or settings.env != "local"
        or os.getenv("ENABLE_S3_APPROACH_BACKUP")
    )


def _restore_from_s3(storage_path: Path) -> bool:
    """Restores approach_logs.json from S3 if available, distinguishing 404 from transient errors."""
    global _LAST_S3_SYNC, _S3_SYNC_STATE
    tmp_path = storage_path.with_suffix(".s3tmp")
    try:
        import boto3

        s3 = boto3.client("s3", region_name=settings.aws_region)
        storage_path.parent.mkdir(parents=True, exist_ok=True)
        s3.download_file(settings.s3_bucket, S3_APPROACH_LOGS_KEY, str(tmp_path))
        if tmp_path.exists():
            os.replace(tmp_path, storage_path)
        _S3_SYNC_STATE = "restored"
        logger.info(
            "Approach Logs: Restored approach_logs.json from s3://%s/%s",
            settings.s3_bucket,
            S3_APPROACH_LOGS_KEY,
        )
        return True
    except Exception as err:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        if _is_s3_not_found(err):
            _S3_SYNC_STATE = "not_found"
            logger.info("Approach Logs: S3 key missing (%s); initial seed allowed", S3_APPROACH_LOGS_KEY)
        else:
            _S3_SYNC_STATE = "error"
            _LAST_S3_SYNC = 0.0
            logger.warning("Approach Logs: S3 restore failed (preserving remote state): %s", err)
        return False


def _backup_to_s3(storage_path: Path) -> None:
    """Uploads approach_logs.json to S3 so approach records persist across Lambda cold starts."""
    global _S3_SYNC_STATE
    try:
        import boto3

        s3 = boto3.client("s3", region_name=settings.aws_region)
        if _S3_SYNC_STATE == "error":
            try:
                s3.head_object(Bucket=settings.s3_bucket, Key=S3_APPROACH_LOGS_KEY)
                logger.warning(
                    "Approach Logs: Remote S3 object exists while local sync is in error state; skipping overwrite."
                )
                return
            except Exception as probe_err:
                if _is_s3_not_found(probe_err):
                    _S3_SYNC_STATE = "not_found"
                else:
                    logger.warning(
                        "Approach Logs: S3 state unverified during backup; skipping overwrite: %s",
                        probe_err,
                    )
                    return

        s3.upload_file(str(storage_path), settings.s3_bucket, S3_APPROACH_LOGS_KEY)
        _S3_SYNC_STATE = "restored"
        logger.info(
            "Approach Logs: Persisted approach_logs.json to s3://%s/%s",
            settings.s3_bucket,
            S3_APPROACH_LOGS_KEY,
        )
    except Exception as err:
        logger.debug("Approach Logs: S3 backup skipped or unavailable: %s", err)


def get_storage_path() -> Path:
    """Resolves the persistence path for approach_logs.json."""
    custom_path = os.getenv("APPROACH_LOGS_PATH")
    if custom_path:
        return Path(custom_path)
    if os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        return Path("/tmp/data/approach_logs.json")
    base_dir = Path(__file__).resolve().parent.parent.parent
    return base_dir / "data" / "approach_logs.json"


def _build_empty_store() -> dict[str, Any]:
    return {
        "version": 1,
        "entities": {},
    }


def load_approach_data() -> dict[str, Any]:
    """Loads approach logs state from memory cache or disk, restoring from S3 if missing or periodically on Lambda."""
    global _CACHED_DATA, _CACHED_MTIME, _CACHED_STORAGE_KEY, _LAST_S3_SYNC, _S3_SYNC_STATE
    storage_path = get_storage_path()
    if _CACHED_STORAGE_KEY != str(storage_path):
        _S3_SYNC_STATE = "unknown"
    is_lambda = bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
    now = time.time()

    should_sync_s3 = not storage_path.exists() or (is_lambda and (now - _LAST_S3_SYNC > 10.0))

    if should_sync_s3:
        storage_path.parent.mkdir(parents=True, exist_ok=True)
        restored = _restore_from_s3(storage_path)
        if restored or _S3_SYNC_STATE == "not_found":
            _LAST_S3_SYNC = now
        if not storage_path.exists():
            if _S3_SYNC_STATE == "error" and _is_s3_backup_enabled():
                return _build_empty_store()
            initial_data = _build_empty_store()
            save_approach_data(initial_data)
            return initial_data
        if restored:
            _CACHED_MTIME = None

    try:
        current_mtime = storage_path.stat().st_mtime
        if (
            _CACHED_DATA is not None
            and _CACHED_STORAGE_KEY == str(storage_path)
            and _CACHED_MTIME == current_mtime
        ):
            return _CACHED_DATA

        with open(storage_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            if not isinstance(data, dict):
                raise TypeError("Corrupt approach logs file structure")
            if "entities" not in data or not isinstance(data["entities"], dict):
                data["entities"] = {}
            _CACHED_DATA = data
            _CACHED_MTIME = current_mtime
            _CACHED_STORAGE_KEY = str(storage_path)
            return data
    except Exception as err:
        logger.warning(
            "Approach Logs: Could not read JSON storage (%s), using empty fallback",
            err,
        )
        _CACHED_DATA = None
        _CACHED_MTIME = None
        _CACHED_STORAGE_KEY = None
        return _build_empty_store()


def save_approach_data(
    data: dict[str, Any],
    background_tasks: BackgroundTasks | None = None,
    force_s3: bool = False,
) -> None:
    """
    Atomically writes approach log data to disk using fsync and os.replace.
    """
    global _CACHED_DATA, _CACHED_MTIME, _CACHED_STORAGE_KEY, _LAST_S3_SYNC
    storage_path = get_storage_path()
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = storage_path.with_suffix(".tmp")

    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())

    try:
        os.chmod(temp_path, 0o600)
    except OSError:
        pass

    os.replace(temp_path, storage_path)
    try:
        os.chmod(storage_path, 0o600)
    except OSError:
        pass
    try:
        _CACHED_MTIME = storage_path.stat().st_mtime
        _CACHED_DATA = data
        _CACHED_STORAGE_KEY = str(storage_path)
    except OSError:
        pass

    should_backup = _is_s3_backup_enabled(force_s3=force_s3)
    if should_backup:
        if background_tasks is not None:
            background_tasks.add_task(_backup_to_s3, storage_path)
        else:
            _backup_to_s3(storage_path)
    _LAST_S3_SYNC = time.time()


def get_converted_active_entity_ids(entity_type: str = "jfll_customer") -> set[str]:
    """Returns set of entity IDs that have been converted to Active."""
    converted: set[str] = set()
    from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

    if is_dsql_enabled():
        try:
            rows = execute_dsql_query(
                """
                SELECT DISTINCT entity_id
                FROM prospect_approach_logs
                WHERE entity_type = ? AND status = ?
                """,
                (entity_type, SalesStatus.CONVERTED_TO_ACTIVE.value),
                fetch_all=True,
            )
            for r in rows or []:
                if r.get("entity_id"):
                    converted.add(str(r["entity_id"]))
        except Exception as err:
            logger.warning("DSQL converted active lookup error: %s", err)
        return converted

    with _FILE_LOCK:
        data = load_approach_data()
        entities = dict(data.get("entities", {}))

    prefix = f"{entity_type.lower()}:"
    for key, entity_record in entities.items():
        if key.startswith(prefix) and entity_record.get("is_active_converted"):
            raw_id = entity_record.get("entity_id") or key.split(":", 1)[1]
            converted.add(raw_id)

    return converted


def _entity_key(entity_type: str, entity_id: str) -> str:
    return f"{entity_type.strip().lower()}:{entity_id.strip()}"


def _get_or_create_entity(
    data: dict[str, Any], entity_type: str, entity_id: str
) -> dict[str, Any]:
    key = _entity_key(entity_type, entity_id)
    if key not in data["entities"]:
        data["entities"][key] = {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "current_status": SalesStatus.NOT_CONTACTED.value,
            "is_active_converted": False,
            "converted_at": None,
            "conversion_start_date": None,
            "logs": [],
        }
    return data["entities"][key]


def _authorize_approach_access(
    entity_type: str,
    authorization: str | None,
    x_device_fingerprint: str | None,
    perm: Permission,
) -> dict[str, Any]:
    user = require_permission(perm)(authorization, x_device_fingerprint=x_device_fingerprint)
    if entity_type == "jfll_customer":
        return require_permission(Permission.ADMIN_PORTAL)(authorization, x_device_fingerprint=x_device_fingerprint)
    return user


def _is_admin_caller(user: dict[str, Any] | None) -> bool:
    if not user:
        return False
    email = str(user.get("sub") or "").strip().lower()
    role = str(user.get("role") or "").strip()
    return email in ROOT_ADMIN_EMAILS or has_permission(role, Permission.ADMIN_PORTAL)


@approach_router.get(
    "/bulk-statuses",
    response_model=BulkStatusesResponse,
    summary="Get all latest approach statuses for an entity type",
)
def get_bulk_statuses(
    entity_type: ApproachEntityType = Query(..., description="Target dataset entity type"),
    entity_ids: list[str] | None = Query(default=None, description="Optional entity IDs to bound status lookup"),
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
) -> BulkStatusesResponse:
    """
    Returns an O(1) lookup dictionary of entity_id -> status for high-speed table rendering,
    including mapped company-level statuses and notes for seamless cross-dataset visibility.
    """
    user = _authorize_approach_access(entity_type, authorization, x_device_fingerprint, Permission.VIEW_LEADS)
    _run_deepak_emo_cleanup_once()
    _run_branch_backfill_once()
    is_admin = _is_admin_caller(user)
    caller_email = str(user.get("sub") or "").strip().lower()
    clean_entity_ids = [eid.strip() for eid in (entity_ids or []) if eid and eid.strip()][:200]

    statuses: dict[str, SalesStatus] = {}
    notes: dict[str, str] = {}
    company_statuses: dict[str, SalesStatus] = {}
    company_notes: dict[str, str] = {}
    user_statuses: dict[str, list[UserStatusSummary]] = {}
    company_user_statuses: dict[str, list[UserStatusSummary]] = {}
    seen_user_keys: dict[str, set[str]] = {}
    seen_comp_user_keys: dict[str, set[str]] = {}

    def _record_user_status(
        eid_key: str,
        u_name: str,
        u_email: str,
        u_status: SalesStatus,
        u_note: str | None,
        comp_name: str = "",
    ) -> None:
        if not is_admin:
            return
        norm_email = (u_email or "").strip().lower() or (u_name or "").strip().lower()
        if not norm_email:
            return
        summary = UserStatusSummary(
            user_name=(u_name or norm_email.split("@")[0].replace(".", " ").title()).strip(),
            user_email=norm_email,
            status=u_status,
            note=u_note or None,
        )
        if eid_key:
            seen = seen_user_keys.setdefault(eid_key, set())
            if norm_email not in seen:
                seen.add(norm_email)
                user_statuses.setdefault(eid_key, []).append(summary)
        norm_comp = (comp_name or "").strip().lower()
        if norm_comp:
            seen_c = seen_comp_user_keys.setdefault(norm_comp, set())
            if norm_email not in seen_c:
                seen_c.add(norm_email)
                company_user_statuses.setdefault(norm_comp, []).append(summary)

    from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

    if is_dsql_enabled():
        try:
            dsql_where = "entity_type = ?"
            dsql_params: list[Any] = [entity_type]
            if not is_admin and caller_email:
                dsql_where += " AND LOWER(TRIM(logged_by_email)) = ?"
                dsql_params.append(caller_email)
            if clean_entity_ids:
                placeholders = ",".join("?" for _ in clean_entity_ids)
                dsql_where += f" AND entity_id IN ({placeholders})"
                dsql_params.extend(clean_entity_ids)
            partition_cols = "entity_id, LOWER(TRIM(COALESCE(logged_by_email, '')))" if is_admin else "entity_id"
            rows = execute_dsql_query(
                f"""
                SELECT entity_id, company_name, status, note, logged_by, logged_by_email, created_at
                FROM (
                    SELECT entity_id, company_name, status, note, logged_by, logged_by_email, created_at,
                           ROW_NUMBER() OVER (PARTITION BY {partition_cols} ORDER BY created_at DESC) AS rn
                    FROM prospect_approach_logs
                    WHERE {dsql_where}
                ) ranked
                WHERE rn = 1
                ORDER BY created_at DESC
                """,
                tuple(dsql_params),
                fetch_all=True,
            )
            for row in rows or []:
                eid = str(row.get("entity_id") or "").strip()
                cname = (row.get("company_name") or "").strip()
                r_status = row.get("status") or SalesStatus.CONTACTED.value
                note_val = (row.get("note") or "").strip()
                try:
                    st = SalesStatus(r_status)
                except ValueError:
                    st = SalesStatus.CONTACTED
                if eid or cname:
                    _record_user_status(
                        eid,
                        str(row.get("logged_by") or ""),
                        str(row.get("logged_by_email") or ""),
                        st,
                        note_val,
                        cname,
                    )
                if eid and eid not in statuses:
                    statuses[eid] = st
                    if note_val:
                        notes[eid] = note_val
                if cname:
                    norm_c = cname.lower()
                    if norm_c not in company_statuses:
                        company_statuses[norm_c] = st
                        if note_val:
                            company_notes[norm_c] = note_val
        except Exception as err:
            logger.warning("Failed to query DSQL prospect_approach_logs for bulk statuses: %s", err)
    else:
        with _FILE_LOCK:
            data = load_approach_data()
            entities_snapshot = dict(data.get("entities", {}))

        prefix = f"{entity_type.lower()}:"
        for key, entity_record in entities_snapshot.items():
            if key.startswith(prefix):
                raw_id = entity_record.get("entity_id") or key.split(":", 1)[1]
                logs = entity_record.get("logs", [])
                if not is_admin and caller_email:
                    user_logs = [
                        l for l in logs
                        if str(l.get("salesperson_email") or "").strip().lower() == caller_email
                    ]
                    if not user_logs:
                        continue
                    user_logs.sort(key=lambda l: l.get("created_at", ""))
                    raw_status = user_logs[-1].get("status", SalesStatus.NOT_CONTACTED.value)
                    scoped_logs = user_logs
                else:
                    raw_status = entity_record.get("current_status", SalesStatus.NOT_CONTACTED.value)
                    scoped_logs = logs
                try:
                    st = SalesStatus(raw_status)
                except ValueError:
                    st = SalesStatus.NOT_CONTACTED
                statuses[raw_id] = st

                latest_note = ""
                for log in reversed(scoped_logs):
                    n = (log.get("note") or "").strip()
                    if n:
                        latest_note = n
                        break
                if latest_note:
                    notes[raw_id] = latest_note

                comp_name = (entity_record.get("company_name") or "").strip()
                if not comp_name:
                    for log in reversed(logs):
                        c = (log.get("company_name") or "").strip()
                        if c:
                            comp_name = c
                            break
                if is_admin:
                    latest_per_user: dict[str, dict[str, Any]] = {}
                    for log in sorted(logs, key=lambda l: l.get("created_at", "")):
                        le = str(log.get("salesperson_email") or "").strip().lower()
                        if le:
                            latest_per_user[le] = log
                    for le, ulog in sorted(latest_per_user.items(), key=lambda kv: kv[1].get("created_at", ""), reverse=True):
                        try:
                            ust = SalesStatus(ulog.get("status", SalesStatus.NOT_CONTACTED.value))
                        except ValueError:
                            ust = SalesStatus.NOT_CONTACTED
                        _record_user_status(
                            raw_id,
                            str(ulog.get("salesperson_name") or ""),
                            le,
                            ust,
                            (ulog.get("note") or "").strip(),
                            (entity_record.get("company_name") or str(ulog.get("company_name") or "")).strip(),
                        )

                if comp_name:
                    norm_c = comp_name.lower()
                    company_statuses[norm_c] = st
                    if latest_note:
                        company_notes[norm_c] = latest_note

    # Augment with synced leads from lead_tracker_db; share status badge to prevent
    # duplicate outreach, but redact private notes for leads not assigned to caller.
    try:
        from src.api.lead_tracker_db import _use_dsql_authoritative, get_db_connection
        from src.api.lead_tracker_routes import _is_lead_owned_by_user
        from src.api.relational_store import bool_literal
        from src.api.relational_store import fetch_all as store_fetch_all

        use_dsql_tracker = _use_dsql_authoritative()
        tracker_clauses = [
            "linked_entity_type = ?",
            f"is_archived = {bool_literal(False, use_dsql=use_dsql_tracker)}",
        ]
        tracker_params: list[Any] = [entity_type]
        if not is_admin and caller_email:
            tracker_clauses.append("LOWER(TRIM(assigned_to_email)) = ?")
            tracker_params.append(caller_email)
        if clean_entity_ids:
            placeholders = ",".join("?" for _ in clean_entity_ids)
            tracker_clauses.append(f"linked_entity_id IN ({placeholders})")
            tracker_params.extend(clean_entity_ids)

        tracker_where = " AND ".join(tracker_clauses)
        tracker_rows = store_fetch_all(
            f"""
            SELECT linked_entity_id, company_name, status, feedback_notes, assigned_to, assigned_to_email
            FROM lead_tracker_items
            WHERE {tracker_where}
            """,
            tracker_params,
            use_dsql=use_dsql_tracker,
            sqlite_connect=get_db_connection,
        )

        is_authenticated_caller = bool(user and user.get("sub"))
        for row in tracker_rows or []:
            lid = row.get("linked_entity_id")
            cname = (row.get("company_name") or "").strip()
            r_status = row.get("status")
            can_read_notes = not is_authenticated_caller or _is_lead_owned_by_user(row, user)
            f_notes = (row.get("feedback_notes") or "").strip() if can_read_notes else ""

            st = SalesStatus.CONTACTED
            for s in SalesStatus:
                if s.value == r_status:
                    st = s
                    break

            if lid or cname:
                _record_user_status(
                    str(lid or ""),
                    str(row.get("assigned_to") or ""),
                    str(row.get("assigned_to_email") or ""),
                    st,
                    f_notes,
                    cname,
                )
            if lid and lid not in statuses:
                statuses[lid] = st
                if f_notes:
                    notes[lid] = f_notes
            if cname:
                norm_c = cname.lower()
                if norm_c not in company_statuses:
                    company_statuses[norm_c] = st
                if f_notes and norm_c not in company_notes:
                    company_notes[norm_c] = f_notes
    except Exception as err:
        logger.debug(f"Failed to query lead tracker DB for bulk statuses: {err}")

    return BulkStatusesResponse(
        entity_type=entity_type,
        total_tracked=len(statuses),
        statuses=statuses,
        notes=notes,
        company_statuses=company_statuses,
        company_notes=company_notes,
        user_statuses=user_statuses,
        company_user_statuses=company_user_statuses,
    )


def _serialize_dt(val: Any) -> str:
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val or datetime.now(UTC).isoformat())


def _extract_conversion_start_date(note: str | None) -> str | None:
    if not note:
        return None
    m = re.search(r"Effective start date:\s*(\d{4}-\d{2}-\d{2})", note)
    return m.group(1) if m else None


def _build_dsql_entity_history(
    entity_type: ApproachEntityType,
    entity_id: str,
    rows: list[dict[str, Any]],
) -> tuple[EntityApproachHistory, str | None]:
    sorted_rows = sorted(rows, key=lambda r: _serialize_dt(r.get("created_at")))
    prev_status = SalesStatus.NOT_CONTACTED
    prev_by_user: dict[str, SalesStatus] = {}
    is_conv = False
    converted_at: str | None = None
    conversion_start_date: str | None = None
    latest_company: str | None = None
    dsql_logs: list[ApproachLogEntry] = []

    for r in sorted_rows:
        try:
            st_enum = SalesStatus(r.get("status"))
        except ValueError:
            st_enum = SalesStatus.CONTACTED
        try:
            act_enum = SalesAction(r.get("action"))
        except ValueError:
            act_enum = SalesAction.CALLED_CUSTOMER
        created_str = _serialize_dt(r.get("created_at"))
        note_val = r.get("note")
        comp_val = (r.get("company_name") or "").strip()
        if comp_val:
            latest_company = comp_val

        logged_name = r.get("logged_by") or "Sales Coordinator"
        logged_email = (r.get("logged_by_email") or "sales@jfll.com").strip()
        user_key = logged_email.lower()
        user_prev_status = prev_by_user.get(user_key, SalesStatus.NOT_CONTACTED)
        raw_sent_to = (r.get("report_sent_to") or "").strip() or None
        raw_sent_branch = (r.get("report_sent_branch") or "").strip() or None
        if raw_sent_to or raw_sent_branch:
            from src.api.lead_tracker_db import resolve_entity_datamyne_meta
            from src.api.lead_tracker_seeder import resolve_report_sent_routing

            dm_meta = resolve_entity_datamyne_meta(entity_type, entity_id, comp_val or latest_company)
            raw_sent_to, raw_sent_branch = resolve_report_sent_routing(
                raw_sent_to,
                raw_sent_branch,
                commodity_category=dm_meta.get("category"),
                entity_country=dm_meta.get("country"),
                logged_by_name=logged_name,
                logged_by_email=logged_email,
            )

        dsql_logs.append(
            ApproachLogEntry(
                id=str(r["id"]),
                action=act_enum,
                previous_status=user_prev_status,
                status=st_enum,
                note=note_val,
                report_sent_to=raw_sent_to,
                report_sent_branch=raw_sent_branch,
                salesperson_name=logged_name,
                salesperson_email=r.get("logged_by_email") or "sales@jfll.com",
                created_at=created_str,
            )
        )
        if st_enum == SalesStatus.CONVERTED_TO_ACTIVE:
            is_conv = True
            converted_at = created_str
            conversion_start_date = _extract_conversion_start_date(note_val) or conversion_start_date
        prev_by_user[user_key] = st_enum
        prev_status = st_enum

    dsql_logs.reverse()
    return (
        EntityApproachHistory(
            entity_type=entity_type,
            entity_id=entity_id,
            current_status=prev_status,
            is_active_converted=is_conv,
            converted_at=converted_at,
            conversion_start_date=conversion_start_date,
            logs=dsql_logs,
        ),
        latest_company,
    )


def _load_entity_history_from_dsql(
    entity_type: ApproachEntityType,
    entity_id: str,
    company_name: str | None = None,
) -> tuple[EntityApproachHistory, str | None] | None:
    from src.api.dsql_client import execute_dsql_query

    _ensure_dsql_branch_backfill_once()

    rows = execute_dsql_query(
        """
        SELECT id, entity_type, entity_id, company_name, action, status, note,
               report_sent_to, report_sent_branch,
               logged_by, logged_by_email, created_at
        FROM prospect_approach_logs
        WHERE entity_type = ? AND entity_id = ?
        ORDER BY created_at ASC
        """.strip(),
        (entity_type, entity_id),
        fetch_all=True,
    )
    if not rows and company_name and company_name.strip():
        match_rows = execute_dsql_query(
            """
            SELECT entity_id
            FROM prospect_approach_logs
            WHERE entity_type = ? AND LOWER(TRIM(company_name)) = LOWER(TRIM(?))
            ORDER BY created_at DESC
            LIMIT 1
            """.strip(),
            (entity_type, company_name.strip()),
            fetch_all=False,
        )
        if match_rows:
            matched_id = match_rows[0]["entity_id"]
            rows = execute_dsql_query(
                """
                SELECT id, entity_type, entity_id, company_name, action, status, note,
                       report_sent_to, report_sent_branch,
                       logged_by, logged_by_email, created_at
                FROM prospect_approach_logs
                WHERE entity_type = ? AND entity_id = ?
                ORDER BY created_at ASC
                """.strip(),
                (entity_type, matched_id),
                fetch_all=True,
            )
    if not rows:
        return None
    return _build_dsql_entity_history(entity_type, entity_id, rows)


def _load_tracker_fallback_history(
    entity_type: ApproachEntityType,
    entity_id: str,
    company_name: str,
    caller_email: str | None = None,
    is_admin: bool = True,
) -> EntityApproachHistory | None:
    from src.api.lead_tracker_db import _use_dsql_authoritative, get_db_connection
    from src.api.relational_store import bool_literal
    from src.api.relational_store import fetch_all as store_fetch_all

    use_dsql = _use_dsql_authoritative()
    clauses = [
        "((linked_entity_type = ? AND linked_entity_id = ?) OR LOWER(TRIM(company_name)) = LOWER(TRIM(?)))",
        f"is_archived = {bool_literal(False, use_dsql=use_dsql)}",
    ]
    params: list[Any] = [entity_type, entity_id, company_name.strip()]
    normalized_email = (caller_email or "").strip().lower()
    if not is_admin and normalized_email:
        clauses.append("LOWER(TRIM(COALESCE(assigned_to_email, ''))) = ?")
        params.append(normalized_email)

    where_sql = " AND ".join(clauses)
    rows = store_fetch_all(
        f"""
        SELECT id, status, feedback_notes, assigned_to, updated_at
        FROM lead_tracker_items
        WHERE {where_sql}
        LIMIT 1
        """,
        params,
        use_dsql=use_dsql,
        sqlite_connect=get_db_connection,
    )
    if not rows:
        return None
    row = rows[0]

    act_rows = store_fetch_all(
        """
        SELECT id, author_name, author_email, action, notes, new_status, timestamp
        FROM lead_tracker_activities
        WHERE lead_id = ?
        ORDER BY timestamp DESC
        """,
        (row["id"],),
        use_dsql=use_dsql,
        sqlite_connect=get_db_connection,
    )

    if not act_rows:
        return None

    fallback_logs: list[ApproachLogEntry] = []
    for act in act_rows:
        raw_act = act.get("action") or SalesAction.CALLED_CUSTOMER.value
        try:
            act_enum = SalesAction(raw_act)
        except ValueError:
            act_enum = SalesAction.OTHER
        fallback_logs.append(
            ApproachLogEntry(
                id=str(act["id"]),
                action=act_enum,
                previous_status=SalesStatus.NOT_CONTACTED,
                status=SalesStatus.CONTACTED,
                note=act.get("notes"),
                salesperson_name=act.get("author_name") or row.get("assigned_to") or "Sales Coordinator",
                salesperson_email=act.get("author_email") or "sales@jfll.com",
                created_at=_serialize_dt(act.get("timestamp")),
            )
        )
    return EntityApproachHistory(
        entity_type=entity_type,
        entity_id=entity_id,
        current_status=SalesStatus.CONTACTED,
        is_active_converted=False,
        logs=fallback_logs,
    )


def _is_admin_caller(user: dict[str, Any] | None) -> bool:
    if not user:
        return False
    email = str(user.get("sub") or "").strip().lower()
    role = str(user.get("role") or "").strip()
    return email in ROOT_ADMIN_EMAILS or has_permission(role, Permission.ADMIN_PORTAL)


def _scope_history_for_caller(
    hist: EntityApproachHistory,
    is_admin: bool,
    caller_email: str,
) -> EntityApproachHistory:
    normalized_email = caller_email.strip().lower()
    if is_admin or not normalized_email:
        return hist
    own_logs = [l for l in hist.logs if l.salesperson_email.strip().lower() == normalized_email]
    return EntityApproachHistory(
        entity_type=hist.entity_type,
        entity_id=hist.entity_id,
        current_status=own_logs[0].status if own_logs else SalesStatus.NOT_CONTACTED,
        is_active_converted=hist.is_active_converted,
        converted_at=hist.converted_at,
        conversion_start_date=hist.conversion_start_date,
        logs=own_logs,
    )


@approach_router.get(
    "/{entity_type}/{entity_id}",
    response_model=EntityApproachHistory,
    summary="Get approach history and timeline for a customer/lead",
)
def get_entity_approach_history(
    entity_type: ApproachEntityType,
    entity_id: str,
    company_name: str | None = Query(None, description="Optional company name fallback for cross-record resolution"),
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
) -> EntityApproachHistory:
    """
    Retrieves full audit log history and current status for a specific lead or customer.
    Defaults to 'Not Contacted' if no outreach has been logged yet.
    """
    user = _authorize_approach_access(entity_type, authorization, x_device_fingerprint, Permission.VIEW_LEADS)
    _run_deepak_emo_cleanup_once()
    _run_branch_backfill_once()
    is_admin = _is_admin_caller(user)
    caller_email = str(user.get("sub") or "").strip().lower()

    from src.api.dsql_client import is_dsql_enabled

    if is_dsql_enabled():
        try:
            dsql_res = _load_entity_history_from_dsql(entity_type, entity_id, company_name=company_name)
            if dsql_res is not None:
                return _scope_history_for_caller(dsql_res[0], is_admin, caller_email)
        except Exception as err:
            logger.warning("Failed to query DSQL prospect_approach_logs history: %s", err)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to load approach history from Aurora DSQL.",
            ) from err

        if company_name and company_name.strip():
            try:
                fallback = _load_tracker_fallback_history(
                    entity_type,
                    entity_id,
                    company_name,
                    caller_email=caller_email,
                    is_admin=is_admin,
                )
                if fallback is not None:
                    return _scope_history_for_caller(fallback, is_admin, caller_email)
            except Exception as err:
                logger.debug("Failed to query fallback approach history: %s", err)

        return EntityApproachHistory(
            entity_type=entity_type,
            entity_id=entity_id,
            current_status=SalesStatus.NOT_CONTACTED,
            is_active_converted=False,
            logs=[],
        )

    record = None
    with _FILE_LOCK:
        data = load_approach_data()
        key = _entity_key(entity_type, entity_id)
        record = data.get("entities", {}).get(key)

        # Fallback: cross-record match by company name if entity ID differs across import datasets
        if not record and company_name and company_name.strip():
            target_norm = company_name.strip().lower()
            prefix = f"{entity_type.lower()}:"
            for k, ent in data.get("entities", {}).items():
                if k.startswith(prefix):
                    ent_comp = (ent.get("company_name") or "").strip().lower()
                    if not ent_comp:
                        for l in ent.get("logs", []):
                            lc = (l.get("company_name") or "").strip().lower()
                            if lc:
                                ent_comp = lc
                                break
                    if ent_comp == target_norm:
                        record = ent
                        break

    if not record:
        if company_name and company_name.strip():
            try:
                fallback = _load_tracker_fallback_history(
                    entity_type,
                    entity_id,
                    company_name,
                    caller_email=caller_email,
                    is_admin=is_admin,
                )
                if fallback is not None:
                    return _scope_history_for_caller(fallback, is_admin, caller_email)
            except Exception as err:
                logger.debug(f"Failed to query fallback approach history: {err}")

        return EntityApproachHistory(
            entity_type=entity_type,
            entity_id=entity_id,
            current_status=SalesStatus.NOT_CONTACTED,
            is_active_converted=False,
            logs=[],
        )

    # Sort logs newest first for presentation
    logs_data = list(record.get("logs", []))
    logs_data.sort(key=lambda l: l.get("created_at", ""), reverse=True)

    return _scope_history_for_caller(
        EntityApproachHistory(
            entity_type=entity_type,
            entity_id=entity_id,
            current_status=SalesStatus(record.get("current_status", SalesStatus.NOT_CONTACTED.value)),
            is_active_converted=record.get("is_active_converted", False),
            converted_at=record.get("converted_at"),
            conversion_start_date=record.get("conversion_start_date"),
            logs=[ApproachLogEntry(**item) for item in logs_data],
        ),
        is_admin,
        caller_email,
    )


def _map_approach_to_tracker_status(sales_status: SalesStatus, action: SalesAction) -> str:
    """Maps SalesStatus / SalesAction to LeadTracker pipeline status."""
    if action == SalesAction.SENT_QUOTE:
        return "Quoted"
    if action == SalesAction.HELD_MEETING:
        return "Feedback Received"
    if action == SalesAction.FOLLOW_UP_SCHEDULED:
        return "Meeting Scheduled"

    status_map = {
        SalesStatus.NOT_CONTACTED: "Assigned",
        SalesStatus.CONTACTED: "Contacted",
        SalesStatus.REPORT_GENERATED: "Quoted",
        SalesStatus.REPORT_SENT: "Report Sent",
        SalesStatus.WORKING_ON_IT: "Contacted",
        SalesStatus.IN_PROGRESS: "Feedback Received",
        SalesStatus.ON_HOLD: "On Hold",
        SalesStatus.NO_RESPONSE: "On Hold",
        SalesStatus.NOT_INTERESTED: "Closed / Lost",
        SalesStatus.CONVERTED_TO_ACTIVE: "Won",
    }
    return status_map.get(sales_status, "Contacted")


def _sync_to_lead_tracker(
    entity_type: str,
    entity_id: str,
    company_name: str | None,
    action: str,
    status: SalesStatus,
    note: str | None,
    user_name: str,
    user_email: str,
    report_sent_to: str | None = None,
    report_sent_branch: str | None = None,
) -> None:
    """
    Synchronizes logged sales coordinator outreach to the SQLite Lead Status Tracker.
    If the lead is already tracked, appends an activity touchpoint and updates its status.
    If not yet tracked, creates a new tracked lead assigned to the logging user.
    """
    try:
        from src.api.lead_tracker_db import (
            _use_dsql_authoritative,
            add_activity,
            backup_db_to_s3,
            create_lead,
            get_db_connection,
            resolve_entity_country,
            update_lead,
        )
        from src.api.lead_tracker_routes import _ensure_db_initialized

        db_path = _ensure_db_initialized()
        use_dsql = _use_dsql_authoritative(db_path)

        sales_act = SalesAction.CALLED_CUSTOMER
        try:
            sales_act = SalesAction(action)
        except ValueError:
            pass

        mapped_status = _map_approach_to_tracker_status(status, sales_act)
        clean_company = (company_name or "").strip()
        if not clean_company:
            clean_company = entity_id.replace("dm_", "").replace("cust_", "").replace("_", " ").title()
        resolved_country = resolve_entity_country(entity_type, entity_id, clean_company)
        clean_sent_to = (report_sent_to or "").strip() or None
        clean_sent_branch = (report_sent_branch or "").strip() or None

        from src.api.lead_tracker_db import (
            is_mumbai_city,
            resolve_entity_datamyne_meta,
        )
        from src.api.lead_tracker_seeder import (
            is_perishable_commodity,
            resolve_coordinator_branch,
            resolve_report_sent_routing,
        )

        dm_meta = resolve_entity_datamyne_meta(entity_type, entity_id, clean_company)
        clean_sent_to, clean_sent_branch = resolve_report_sent_routing(
            clean_sent_to,
            clean_sent_branch,
            commodity_category=dm_meta.get("category"),
            entity_country=resolved_country or dm_meta.get("country"),
            logged_by_name=user_name,
            logged_by_email=user_email,
        )

        owner_branch = resolve_coordinator_branch(user_name, user_email) or "Mumbai Branch"
        if (
            owner_branch == "Mumbai Branch"
            and is_perishable_commodity(dm_meta.get("category"))
            and is_mumbai_city(dm_meta.get("city"))
        ):
            owner_branch = "Mumbai Branch - Perishables"

        from src.api.relational_store import bool_literal
        from src.api.relational_store import fetch_all as store_fetch_all

        caller_email_norm = user_email.strip().lower()
        matched_rows = store_fetch_all(
            f"""
            SELECT id, assigned_to, assigned_to_email, status, country
            FROM lead_tracker_items
            WHERE is_archived = {bool_literal(False, use_dsql=use_dsql)}
              AND LOWER(TRIM(COALESCE(assigned_to_email, ''))) = ?
              AND (
                (linked_entity_type = ? AND linked_entity_id = ?)
                OR (LOWER(TRIM(company_name)) = LOWER(TRIM(?)))
              )
            LIMIT 1
            """,
            [caller_email_norm, entity_type, entity_id, clean_company],
            use_dsql=use_dsql,
            sqlite_connect=lambda: get_db_connection(db_path),
        )
        existing_row = matched_rows[0] if matched_rows else None
        existing_lead_id = existing_row["id"] if existing_row else None

        if existing_lead_id and existing_row is not None:
            owner_email = (existing_row.get("assigned_to_email") or "").strip().lower()
            owner_name = (existing_row.get("assigned_to") or "").strip().lower()
            caller_email = user_email.strip().lower()
            caller_name = user_name.strip().lower()
            is_owner = (
                (not owner_email and not owner_name)
                or (bool(owner_email) and owner_email == caller_email)
                or (not owner_email and owner_name == caller_name)
            )

            add_activity(
                lead_id=existing_lead_id,
                activity_data={
                    "author_name": user_name,
                    "author_email": user_email,
                    "action": action,
                    "notes": note,
                    "new_status": mapped_status if is_owner else (existing_row.get("status") or mapped_status),
                    "update_lead_notes": is_owner,
                    "report_sent_to": clean_sent_to if is_owner else None,
                    "report_sent_branch": clean_sent_branch if is_owner else None,
                },
                db_path=db_path,
            )
            if is_owner:
                update_payload: dict[str, Any] = {
                    "status": mapped_status,
                    "linked_entity_type": entity_type,
                    "linked_entity_id": entity_id,
                }
                if note:
                    update_payload["feedback_notes"] = note
                if clean_sent_to:
                    update_payload["report_sent_to"] = clean_sent_to
                if clean_sent_branch:
                    update_payload["report_sent_branch"] = clean_sent_branch
                if not (existing_row.get("country") or "").strip() and resolved_country:
                    update_payload["country"] = resolved_country
                update_lead(
                    lead_id=existing_lead_id,
                    update_data=update_payload,
                    db_path=db_path,
                )
        else:
            create_lead(
                lead_data={
                    "company_name": clean_company,
                    "assigned_to": user_name,
                    "assigned_to_email": user_email,
                    "assigned_by": user_name,
                    "status": mapped_status,
                    "feedback_notes": note,
                    "linked_entity_type": entity_type,
                    "linked_entity_id": entity_id,
                    "country": resolved_country,
                    "report_sent_to": clean_sent_to,
                    "report_sent_branch": clean_sent_branch,
                    "branch": owner_branch,
                    "history": [
                        {
                            "author_name": user_name,
                            "author_email": user_email,
                            "action": action,
                            "new_status": mapped_status,
                            "notes": note,
                        }
                    ],
                },
                db_path=db_path,
            )

        if db_path is not None and (os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("ENABLE_S3_TRACKER_BACKUP") or settings.env != "local"):
            backup_db_to_s3(db_path)
    except Exception as err:
        logger.warning("Lead Tracker Sync: Failed to sync activity for %s %s: %s", entity_type, entity_id, err)


def _is_deepak_owner(name: Any, email: Any) -> bool:
    clean_email = str(email or "").strip().lower()
    clean_name = str(name or "").strip().lower()
    return clean_email in _DEEPAK_TEST_EMAILS or clean_name in _DEEPAK_TEST_NAMES


def _is_emo_trans_company(company_name: Any) -> bool:
    return _EMO_TRANS_SUBSTRING in str(company_name or "").strip().lower()


def remove_deepak_emo_trans_test_log(db_path: Path | str | None = None) -> int:
    """Idempotently removes Deepak Naidu's test EMO Trans approach logs and Lead Tracker rows while preserving other reps."""
    from src.api.dsql_client import execute_dsql_query, is_dsql_enabled, run_dsql_transaction

    if db_path is None and is_dsql_enabled():
        emo_entity_rows = execute_dsql_query(
            """
            SELECT entity_type, entity_id
            FROM prospect_approach_logs
            WHERE LOWER(COALESCE(company_name, '')) LIKE '%emo trans%'
            """,
            fetch_all=True,
        ) or []
        emo_tracker_rows = execute_dsql_query(
            """
            SELECT id, company_name, assigned_to, assigned_to_email, linked_entity_type, linked_entity_id
            FROM lead_tracker_items
            WHERE LOWER(COALESCE(company_name, '')) LIKE '%emo trans%'
            """,
            fetch_all=True,
        ) or []

        emo_entity_keys: set[tuple[str, str]] = set()
        for r in emo_entity_rows:
            et = str(r.get("entity_type") or "").strip().lower()
            eid = str(r.get("entity_id") or "").strip()
            if et and eid:
                emo_entity_keys.add((et, eid))
        for r in emo_tracker_rows:
            et = str(r.get("linked_entity_type") or "").strip().lower()
            eid = str(r.get("linked_entity_id") or "").strip()
            if et and eid:
                emo_entity_keys.add((et, eid))

        deepak_log_rows = execute_dsql_query(
            """
            SELECT id, entity_type, entity_id, company_name, logged_by, logged_by_email
            FROM prospect_approach_logs
            WHERE LOWER(TRIM(COALESCE(logged_by_email, ''))) IN ('deepak@jfll.com', 'deepak.naidu@jfll.com')
               OR LOWER(TRIM(COALESCE(logged_by, ''))) = 'deepak naidu'
            """,
            fetch_all=True,
        ) or []

        log_ids_to_delete: list[str] = []
        for r in deepak_log_rows:
            et = str(r.get("entity_type") or "").strip().lower()
            eid = str(r.get("entity_id") or "").strip()
            if _is_emo_trans_company(r.get("company_name")) or (et, eid) in emo_entity_keys:
                rid = str(r.get("id") or "").strip()
                if rid:
                    log_ids_to_delete.append(rid)

        deleted_lead_ids: list[str] = []
        remaining_emo_lead_ids: list[str] = []
        for r in emo_tracker_rows:
            lid = str(r.get("id") or "").strip()
            if not lid:
                continue
            if _is_deepak_owner(r.get("assigned_to"), r.get("assigned_to_email")):
                deleted_lead_ids.append(lid)
            else:
                remaining_emo_lead_ids.append(lid)

        activity_ids_to_delete: list[str] = []
        for lid in deleted_lead_ids:
            act_rows = execute_dsql_query(
                "SELECT id FROM lead_tracker_activities WHERE lead_id = ?",
                (lid,),
                fetch_all=True,
            ) or []
            for ar in act_rows:
                aid = str(ar.get("id") or "").strip()
                if aid:
                    activity_ids_to_delete.append(aid)

        for lid in remaining_emo_lead_ids:
            act_rows = execute_dsql_query(
                """
                SELECT id, author_name, author_email
                FROM lead_tracker_activities
                WHERE lead_id = ?
                """,
                (lid,),
                fetch_all=True,
            ) or []
            for ar in act_rows:
                if _is_deepak_owner(ar.get("author_name"), ar.get("author_email")):
                    aid = str(ar.get("id") or "").strip()
                    if aid:
                        activity_ids_to_delete.append(aid)

        if not log_ids_to_delete and not deleted_lead_ids and not activity_ids_to_delete:
            return 0

        def _tx_cleanup(tx: Any) -> int:
            removed = 0
            for aid in activity_ids_to_delete:
                tx.execute("DELETE FROM lead_tracker_activities WHERE id = ?", (aid,))
                removed += 1
            for lid in deleted_lead_ids:
                tx.execute("DELETE FROM lead_tracker_items WHERE id = ?", (lid,))
                removed += 1
            for log_id in log_ids_to_delete:
                tx.execute("DELETE FROM prospect_approach_logs WHERE id = ?", (log_id,))
                removed += 1
            return removed

        return int(run_dsql_transaction(_tx_cleanup))

    removed_total = 0
    with _FILE_LOCK:
        data = load_approach_data()
        entities = data.get("entities", {})
        changed_json = False
        for key in list(entities.keys()):
            ent = entities[key]
            logs = ent.get("logs") or []
            is_emo = _is_emo_trans_company(ent.get("company_name")) or any(
                _is_emo_trans_company(item.get("company_name")) for item in logs
            )
            if not is_emo:
                continue
            kept_logs = [
                item
                for item in logs
                if not _is_deepak_owner(
                    item.get("salesperson_name") or item.get("logged_by"),
                    item.get("salesperson_email") or item.get("logged_by_email"),
                )
            ]
            removed_here = len(logs) - len(kept_logs)
            if removed_here <= 0:
                continue
            removed_total += removed_here
            changed_json = True
            if not kept_logs:
                del entities[key]
            else:
                ent["logs"] = kept_logs
                latest = max(kept_logs, key=lambda item: item.get("created_at", ""))
                ent["current_status"] = latest.get("status", SalesStatus.NOT_CONTACTED.value)
                ent["is_active_converted"] = any(
                    item.get("status") == SalesStatus.CONVERTED_TO_ACTIVE.value for item in kept_logs
                )
        if changed_json:
            save_approach_data(data, force_s3=True)

    from src.api.lead_tracker_db import _DB_LOCK, backup_db_to_s3, get_db_connection

    deleted_sqlite = 0
    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            has_items = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lead_tracker_items'"
            ).fetchone()
            if has_items:
                emo_rows = conn.execute(
                    """
                    SELECT id, assigned_to, assigned_to_email
                    FROM lead_tracker_items
                    WHERE LOWER(COALESCE(company_name, '')) LIKE '%emo trans%'
                    """
                ).fetchall()
                deleted_ids = [
                    str(r["id"])
                    for r in emo_rows
                    if _is_deepak_owner(r["assigned_to"], r["assigned_to_email"])
                ]
                remaining_ids = [
                    str(r["id"])
                    for r in emo_rows
                    if str(r["id"]) not in set(deleted_ids)
                ]
                with conn:
                    for lid in deleted_ids:
                        cur = conn.execute(
                            "DELETE FROM lead_tracker_activities WHERE lead_id = ?",
                            (lid,),
                        )
                        deleted_sqlite += max(int(cur.rowcount or 0), 0)
                        cur_item = conn.execute(
                            "DELETE FROM lead_tracker_items WHERE id = ?",
                            (lid,),
                        )
                        deleted_sqlite += max(int(cur_item.rowcount or 0), 0)
                    for lid in remaining_ids:
                        cur_act = conn.execute(
                            """
                            DELETE FROM lead_tracker_activities
                            WHERE lead_id = ?
                              AND (
                                LOWER(TRIM(COALESCE(author_email, ''))) IN ('deepak@jfll.com', 'deepak.naidu@jfll.com')
                                OR LOWER(TRIM(COALESCE(author_name, ''))) = 'deepak naidu'
                              )
                            """,
                            (lid,),
                        )
                        deleted_sqlite += max(int(cur_act.rowcount or 0), 0)
        finally:
            conn.close()

    if deleted_sqlite > 0 and db_path is None:
        try:
            backup_db_to_s3()
        except Exception as err:
            logger.debug("SQLite S3 backup notice after EMO Trans cleanup: %s", err)

    return removed_total + deleted_sqlite


def _run_deepak_emo_cleanup_once(db_path: Path | None = None) -> None:
    global _DEEPAK_EMO_CLEANUP_DONE
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    if _DEEPAK_EMO_CLEANUP_DONE:
        return
    with _DEEPAK_EMO_CLEANUP_LOCK:
        if _DEEPAK_EMO_CLEANUP_DONE:
            return
        try:
            removed = remove_deepak_emo_trans_test_log(db_path=db_path)
            if removed:
                logger.info("Removed %d Deepak Naidu EMO Trans test records", removed)
            _DEEPAK_EMO_CLEANUP_DONE = True
        except Exception as err:
            logger.warning("Deepak EMO Trans cleanup notice: %s", err)


def _run_branch_backfill_once(db_path: Path | None = None) -> None:
    global _BRANCH_BACKFILL_DONE
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    if _BRANCH_BACKFILL_DONE:
        return
    with _BRANCH_BACKFILL_LOCK:
        if _BRANCH_BACKFILL_DONE:
            return
        try:
            updated = backfill_branch_from_assignee_and_logs(db_path=db_path)
            if updated:
                logger.info("Backfilled branch metadata on %d historical records", updated)
            _BRANCH_BACKFILL_DONE = True
        except Exception as err:
            logger.warning("Branch backfill notice: %s", err)


def backfill_branch_from_assignee_and_logs(db_path: Path | str | None = None) -> int:
    """Idempotently aligns historical approach log and tracker branches with assignee/coordinator branches."""
    from src.api.dsql_client import execute_dsql_query, is_dsql_enabled, run_dsql_transaction
    from src.api.lead_tracker_db import (
        _DB_LOCK,
        backup_db_to_s3,
        get_db_connection,
        is_mumbai_city,
        resolve_entity_datamyne_meta,
    )
    from src.api.lead_tracker_seeder import (
        is_perishable_commodity,
        resolve_coordinator_branch,
        resolve_report_sent_routing,
    )
    from src.api.relational_store import bool_literal

    def _compute_sent_patch(
        sent_to: Any,
        sent_branch: Any,
        entity_type: Any = None,
        entity_id: Any = None,
        company_name: Any = None,
        logged_by_name: Any = None,
        logged_by_email: Any = None,
        row_country: Any = None,
    ) -> dict[str, str]:
        clean_to = str(sent_to or "").strip()
        clean_br = str(sent_branch or "").strip()
        dm_meta = resolve_entity_datamyne_meta(
            str(entity_type or "") or None,
            str(entity_id or "") or None,
            str(company_name or "") or None,
        )
        eff_country = str(row_country or "").strip() or dm_meta.get("country")
        resolved_to, resolved_br = resolve_report_sent_routing(
            clean_to,
            clean_br,
            commodity_category=dm_meta.get("category"),
            overwrite_mumbai_team=True,
            entity_country=eff_country,
            logged_by_name=str(logged_by_name or "") or None,
            logged_by_email=str(logged_by_email or "") or None,
        )
        patch: dict[str, str] = {}
        if resolved_to and resolved_to != clean_to:
            patch["report_sent_to"] = resolved_to
        if resolved_br and resolved_br != clean_br:
            patch["report_sent_branch"] = resolved_br
        return patch

    def _resolve_tracker_owner_branch(row: Any) -> str | None:
        curr_br_raw = str(row.get("branch") or "").strip()
        if curr_br_raw.lower() in ("brazil", "brazil region"):
            return "Brazil"
        owner_br = resolve_coordinator_branch(row.get("assigned_to"), row.get("assigned_to_email"))
        if owner_br == "Mumbai Branch":
            dm_meta = resolve_entity_datamyne_meta(
                row.get("linked_entity_type"),
                row.get("linked_entity_id"),
                row.get("company_name"),
            )
            if is_perishable_commodity(dm_meta.get("category")) and is_mumbai_city(dm_meta.get("city")):
                return "Mumbai Branch - Perishables"
        return owner_br

    if db_path is None and is_dsql_enabled():
        now_iso = datetime.now(UTC).isoformat()
        log_rows = execute_dsql_query(
            """
            SELECT id, entity_type, entity_id, company_name, report_sent_to, report_sent_branch,
                   logged_by, logged_by_email
            FROM prospect_approach_logs
            WHERE COALESCE(TRIM(report_sent_to), '') != ''
               OR COALESCE(TRIM(report_sent_branch), '') != ''
               OR LOWER(TRIM(COALESCE(logged_by_email, ''))) = 'akash.dhara@jfll.com'
               OR LOWER(TRIM(COALESCE(logged_by, ''))) LIKE '%akash%'
            """,
            fetch_all=True,
        ) or []
        log_updates: list[tuple[str, dict[str, str]]] = []
        for r in log_rows:
            patch = _compute_sent_patch(
                r.get("report_sent_to"),
                r.get("report_sent_branch"),
                r.get("entity_type"),
                r.get("entity_id"),
                r.get("company_name"),
                r.get("logged_by"),
                r.get("logged_by_email"),
            )
            if patch:
                log_updates.append((str(r["id"]), patch))

        tracker_rows = execute_dsql_query(
            f"""
            SELECT id, company_name, country, linked_entity_type, linked_entity_id,
                   branch, assigned_to, assigned_to_email, report_sent_to, report_sent_branch
            FROM lead_tracker_items
            WHERE COALESCE(is_archived, {bool_literal(False, use_dsql=True)}) = {bool_literal(False, use_dsql=True)}
            """,
            fetch_all=True,
        ) or []
        tracker_updates: list[tuple[str, dict[str, str]]] = []
        for r in tracker_rows:
            patch = _compute_sent_patch(
                r.get("report_sent_to"),
                r.get("report_sent_branch"),
                r.get("linked_entity_type"),
                r.get("linked_entity_id"),
                r.get("company_name"),
                r.get("assigned_to"),
                r.get("assigned_to_email"),
                r.get("country"),
            )
            owner_br = _resolve_tracker_owner_branch(r)
            curr_br = str(r.get("branch") or "").strip()
            if owner_br and curr_br.lower() != owner_br.lower():
                patch["branch"] = owner_br
            if patch:
                tracker_updates.append((str(r["id"]), patch))

        if not log_updates and not tracker_updates:
            return 0

        updated_total = 0
        chunk_size = 20

        for start in range(0, len(log_updates), chunk_size):
            batch = log_updates[start : start + chunk_size]

            def _tx_logs(tx: Any, ops: list[tuple[str, dict[str, str]]] = batch) -> int:
                cnt = 0
                for rid, patch in ops:
                    sets = [f"{col} = ?" for col in patch]
                    tx.execute(
                        f"UPDATE prospect_approach_logs SET {', '.join(sets)} WHERE id = ?",
                        (*patch.values(), rid),
                    )
                    cnt += 1
                return cnt

            updated_total += int(run_dsql_transaction(_tx_logs))

        for start in range(0, len(tracker_updates), chunk_size):
            batch = tracker_updates[start : start + chunk_size]

            def _tx_items(tx: Any, ops: list[tuple[str, dict[str, str]]] = batch) -> int:
                cnt = 0
                for rid, patch in ops:
                    sets = [f"{col} = ?" for col in patch] + ["updated_at = ?"]
                    tx.execute(
                        f"UPDATE lead_tracker_items SET {', '.join(sets)} WHERE id = ?",
                        (*patch.values(), now_iso, rid),
                    )
                    cnt += 1
                return cnt

            updated_total += int(run_dsql_transaction(_tx_items))

        return updated_total

    updated_json = 0
    with _FILE_LOCK:
        data = load_approach_data()
        changed_json = False
        for ent in data.get("entities", {}).values():
            ent_type = ent.get("entity_type")
            ent_id = ent.get("entity_id")
            ent_name = ent.get("company_name")
            for log in ent.get("logs") or []:
                patch = _compute_sent_patch(
                    log.get("report_sent_to"),
                    log.get("report_sent_branch"),
                    ent_type,
                    ent_id,
                    log.get("company_name") or ent_name,
                    log.get("salesperson_name"),
                    log.get("salesperson_email"),
                )
                if patch:
                    log.update(patch)
                    changed_json = True
                    updated_json += 1
        if changed_json:
            save_approach_data(data, force_s3=True)

    updated_sqlite = 0
    now_iso = datetime.now(UTC).isoformat()
    with _DB_LOCK:
        conn = get_db_connection(db_path)
        try:
            has_items = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'lead_tracker_items'"
            ).fetchone()
            if has_items:
                rows = conn.execute(
                    """
                    SELECT id, company_name, country, linked_entity_type, linked_entity_id,
                           branch, assigned_to, assigned_to_email, report_sent_to, report_sent_branch
                    FROM lead_tracker_items
                    WHERE is_archived = 0
                    """
                ).fetchall()
                updates: list[tuple[str, dict[str, str]]] = []
                for r in rows:
                    row_dict = dict(r)
                    patch = _compute_sent_patch(
                        row_dict.get("report_sent_to"),
                        row_dict.get("report_sent_branch"),
                        row_dict.get("linked_entity_type"),
                        row_dict.get("linked_entity_id"),
                        row_dict.get("company_name"),
                        row_dict.get("assigned_to"),
                        row_dict.get("assigned_to_email"),
                        row_dict.get("country"),
                    )
                    owner_br = _resolve_tracker_owner_branch(row_dict)
                    curr_br = str(row_dict.get("branch") or "").strip()
                    if owner_br and curr_br.lower() != owner_br.lower():
                        patch["branch"] = owner_br
                    if patch:
                        updates.append((str(row_dict["id"]), patch))
                if updates:
                    with conn:
                        for rid, patch in updates:
                            sets = [f"{col} = ?" for col in patch] + ["updated_at = ?"]
                            conn.execute(
                                f"UPDATE lead_tracker_items SET {', '.join(sets)} WHERE id = ?",
                                (*patch.values(), now_iso, rid),
                            )
                            updated_sqlite += 1
        finally:
            conn.close()

    if updated_sqlite > 0 and db_path is None:
        try:
            backup_db_to_s3()
        except Exception as err:
            logger.debug("SQLite S3 backup notice after branch backfill: %s", err)

    return updated_json + updated_sqlite


_DSQL_BRANCH_BACKFILL_DONE = False


def _ensure_dsql_branch_backfill_once() -> None:
    """Runs branch/recipient normalization in DSQL once Parquet metadata is available."""
    global _DSQL_BRANCH_BACKFILL_DONE
    if _DSQL_BRANCH_BACKFILL_DONE or os.getenv("PYTEST_CURRENT_TEST"):
        return
    try:
        from src.api.dsql_client import is_dsql_enabled
        from src.api.lead_tracker_db import has_datamyne_country_index

        if not is_dsql_enabled():
            return
        backfill_branch_from_assignee_and_logs(db_path=None)
        if has_datamyne_country_index():
            _DSQL_BRANCH_BACKFILL_DONE = True
    except Exception as err:
        logger.debug("Lazy DSQL branch backfill notice: %s", err)


def seed_snehal_phase2_approach_logs_if_missing() -> int:
    """Idempotently seed Snehal Birje's Phase 2 sheet remarks into Aurora DSQL approach logs."""
    from src.api.dsql_client import execute_dsql_query, is_dsql_enabled
    from src.api.snehal_phase2_seed import (
        SNEHAL_PHASE2_ENTRIES,
        SNEHAL_SEED_CREATED_AT,
        SNEHAL_SEED_USER_EMAIL,
        SNEHAL_SEED_USER_NAME,
    )

    if not is_dsql_enabled():
        return 0

    existing_rows = execute_dsql_query(
        """
        SELECT entity_id
        FROM prospect_approach_logs
        WHERE entity_type = 'datamyne'
          AND LOWER(TRIM(logged_by_email)) = ?
        """,
        (SNEHAL_SEED_USER_EMAIL,),
        fetch_all=True,
    )
    existing_ids = {str(r.get("entity_id") or "").strip() for r in (existing_rows or [])}

    inserted = 0
    for item in SNEHAL_PHASE2_ENTRIES:
        eid = item["entity_id"]
        if eid in existing_ids:
            continue
        log_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"snehal-phase2:{eid}"))
        ok = _write_approach_log_to_dsql(
            log_id=log_id,
            entity_type="datamyne",
            entity_id=eid,
            company_name=item["company_name"],
            action=item["action"],
            status=item["status"],
            note=item["note"],
            user_name=SNEHAL_SEED_USER_NAME,
            user_email=SNEHAL_SEED_USER_EMAIL,
            created_at=SNEHAL_SEED_CREATED_AT,
            strict=False,
        )
        if ok:
            inserted += 1
    return inserted


def backfill_missing_per_user_tracker_rows(db_path: Path | None = None) -> int:
    """
    Idempotently creates missing per-user Lead Tracker rows from historical approach logs
    (e.g. Snehal's earlier Report Sent logs when a shared company row already existed for Akash).
    """
    from src.api.dsql_client import execute_dsql_query, is_dsql_enabled
    from src.api.lead_tracker_db import (
        _use_dsql_authoritative,
        backup_db_to_s3,
        create_lead,
        get_db_connection,
        is_mumbai_city,
        resolve_entity_country,
        resolve_entity_datamyne_meta,
        update_lead,
    )
    from src.api.lead_tracker_seeder import (
        SALES_REP_EMAILS,
        is_perishable_commodity,
        resolve_coordinator_branch,
        resolve_report_sent_routing,
    )
    from src.api.relational_store import bool_literal
    from src.api.relational_store import fetch_all as store_fetch_all

    use_dsql = _use_dsql_authoritative(db_path)
    latest_by_user: dict[tuple[str, str, str], dict[str, Any]] = {}
    pre_separation_cutoff = "2026-12-18T08:45:00"
    akash_email = "akash.dhara@jfll.com"

    if db_path is None and is_dsql_enabled():
        execute_dsql_query(
            """
            UPDATE prospect_approach_logs
            SET status = ?
            WHERE LOWER(TRIM(logged_by_email)) = ?
              AND status = ?
              AND created_at < ?
            """,
            (
                SalesStatus.REPORT_GENERATED.value,
                akash_email,
                SalesStatus.REPORT_SENT.value,
                pre_separation_cutoff,
            ),
            fetch_all=False,
        )
        rows = execute_dsql_query(
            """
            SELECT entity_type, entity_id, company_name, action, status, note,
                   report_sent_to, report_sent_branch,
                   logged_by, logged_by_email, created_at
            FROM prospect_approach_logs
            ORDER BY created_at ASC
            """,
            fetch_all=True,
        )
        for r in rows or []:
            u_email = str(r.get("logged_by_email") or "").strip().lower()
            if not u_email or u_email == "sales.coordinator@jfll.com":
                continue
            st_val = str(r.get("status") or "")
            if not st_val or st_val == SalesStatus.NOT_CONTACTED.value:
                continue
            et = str(r.get("entity_type") or "").strip().lower()
            eid = str(r.get("entity_id") or "").strip()
            if not et or not eid:
                continue
            latest_by_user[(et, eid, u_email)] = {
                "entity_type": et,
                "entity_id": eid,
                "company_name": (r.get("company_name") or "").strip(),
                "action": r.get("action") or SalesAction.CALLED_CUSTOMER.value,
                "status": st_val,
                "note": (r.get("note") or "").strip() or None,
                "report_sent_to": (r.get("report_sent_to") or "").strip() or None,
                "report_sent_branch": (r.get("report_sent_branch") or "").strip() or None,
                "user_name": (r.get("logged_by") or u_email.split("@")[0].replace(".", " ").title()).strip(),
                "user_email": u_email,
            }
    else:
        with _FILE_LOCK:
            data = load_approach_data()
            changed_json = False
            for ent in data.get("entities", {}).values():
                ent_logs = ent.get("logs", [])
                for l in ent_logs:
                    if (
                        str(l.get("salesperson_email") or "").strip().lower() == akash_email
                        and l.get("status") == SalesStatus.REPORT_SENT.value
                        and str(l.get("created_at") or "") < pre_separation_cutoff
                    ):
                        l["status"] = SalesStatus.REPORT_GENERATED.value
                        changed_json = True
                if ent_logs:
                    latest_log = max(ent_logs, key=lambda l: l.get("created_at", ""))
                    if (
                        str(latest_log.get("salesperson_email") or "").strip().lower() == akash_email
                        and latest_log.get("status") == SalesStatus.REPORT_GENERATED.value
                        and ent.get("current_status") == SalesStatus.REPORT_SENT.value
                    ):
                        ent["current_status"] = SalesStatus.REPORT_GENERATED.value
                        changed_json = True
            if changed_json:
                save_approach_data(data)
            entities_snapshot = dict(data.get("entities", {}))
        for ent in entities_snapshot.values():
            et = str(ent.get("entity_type") or "").strip().lower()
            eid = str(ent.get("entity_id") or "").strip()
            ent_company = (ent.get("company_name") or "").strip()
            if not et or not eid:
                continue
            logs = sorted(ent.get("logs", []), key=lambda l: l.get("created_at", ""))
            for l in logs:
                u_email = str(l.get("salesperson_email") or "").strip().lower()
                if not u_email or u_email == "sales.coordinator@jfll.com":
                    continue
                st_val = str(l.get("status") or "")
                if not st_val or st_val == SalesStatus.NOT_CONTACTED.value:
                    continue
                c_name = (l.get("company_name") or ent_company).strip()
                latest_by_user[(et, eid, u_email)] = {
                    "entity_type": et,
                    "entity_id": eid,
                    "company_name": c_name,
                    "action": l.get("action") or SalesAction.CALLED_CUSTOMER.value,
                    "status": st_val,
                    "note": (l.get("note") or "").strip() or None,
                    "report_sent_to": (l.get("report_sent_to") or "").strip() or None,
                    "report_sent_branch": (l.get("report_sent_branch") or "").strip() or None,
                    "user_name": (l.get("salesperson_name") or u_email.split("@")[0].replace(".", " ").title()).strip(),
                    "user_email": u_email,
                }

    if not latest_by_user:
        return 0

    existing_rows = store_fetch_all(
        f"""
        SELECT id, status, linked_entity_type, linked_entity_id, company_name,
               assigned_to, assigned_to_email, report_sent_to, report_sent_branch
        FROM lead_tracker_items
        WHERE is_archived = {bool_literal(False, use_dsql=use_dsql)}
        """,
        [],
        use_dsql=use_dsql,
        sqlite_connect=lambda: get_db_connection(db_path),
    )
    existing_by_entity: dict[tuple[str, str, str], tuple[str, str, str, str]] = {}
    existing_by_company: dict[tuple[str, str], tuple[str, str, str, str]] = {}
    for er in existing_rows or []:
        oe = str(er.get("assigned_to_email") or "").strip().lower()
        if not oe:
            oe = SALES_REP_EMAILS.get(str(er.get("assigned_to") or "").strip().lower(), "")
        if not oe:
            continue
        row_info = (
            str(er["id"]),
            str(er.get("status") or ""),
            str(er.get("report_sent_to") or "").strip(),
            str(er.get("report_sent_branch") or "").strip(),
        )
        let = str(er.get("linked_entity_type") or "").strip().lower()
        leid = str(er.get("linked_entity_id") or "").strip()
        if let and leid:
            existing_by_entity[(let, leid, oe)] = row_info
        cn = str(er.get("company_name") or "").strip().lower()
        if cn:
            existing_by_company[(cn, oe)] = row_info

    created_count = 0
    for (et, eid, u_email), entry in latest_by_user.items():
        clean_company = entry["company_name"] or eid.replace("dm_", "").replace("cust_", "").replace("_", " ").title()
        try:
            st_enum = SalesStatus(entry["status"])
        except ValueError:
            st_enum = SalesStatus.CONTACTED
        try:
            act_enum = SalesAction(entry["action"])
        except ValueError:
            act_enum = SalesAction.CALLED_CUSTOMER
        mapped_status = _map_approach_to_tracker_status(st_enum, act_enum)

        existing_match = existing_by_entity.get((et, eid, u_email)) or existing_by_company.get((clean_company.lower(), u_email))
        if existing_match:
            existing_id, existing_status, existing_sent_to, existing_sent_branch = existing_match
            patch: dict[str, Any] = {}
            if (
                existing_status != mapped_status
                and existing_status in {"Quoted", "Report Sent"}
                and mapped_status in {"Quoted", "Report Sent"}
            ):
                patch["status"] = mapped_status
            if entry.get("report_sent_to") and not existing_sent_to:
                patch["report_sent_to"] = entry["report_sent_to"]
            if entry.get("report_sent_branch") and not existing_sent_branch:
                patch["report_sent_branch"] = entry["report_sent_branch"]
            if patch:
                update_lead(lead_id=existing_id, update_data=patch, db_path=db_path)
                created_count += 1
            continue
        deterministic_id = f"trk_{uuid.uuid5(uuid.NAMESPACE_DNS, f'tracker-backfill:{et}:{eid}:{u_email}').hex[:12]}"
        dm_meta = resolve_entity_datamyne_meta(et, eid, clean_company)
        resolved_country = resolve_entity_country(et, eid, clean_company)
        backfill_sent_to, backfill_sent_branch = resolve_report_sent_routing(
            entry.get("report_sent_to"),
            entry.get("report_sent_branch"),
            commodity_category=dm_meta.get("category"),
            overwrite_mumbai_team=True,
            entity_country=resolved_country or dm_meta.get("country"),
            logged_by_name=entry["user_name"],
            logged_by_email=u_email,
        )
        backfill_owner_branch = resolve_coordinator_branch(entry["user_name"], u_email) or "Mumbai Branch"
        if (
            backfill_owner_branch == "Mumbai Branch"
            and is_perishable_commodity(dm_meta.get("category"))
            and is_mumbai_city(dm_meta.get("city"))
        ):
            backfill_owner_branch = "Mumbai Branch - Perishables"

        created_lead = create_lead(
            lead_data={
                "id": deterministic_id,
                "company_name": clean_company,
                "assigned_to": entry["user_name"],
                "assigned_to_email": u_email,
                "assigned_by": entry["user_name"],
                "status": mapped_status,
                "feedback_notes": entry["note"],
                "linked_entity_type": et,
                "linked_entity_id": eid,
                "country": resolve_entity_country(et, eid, clean_company),
                "report_sent_to": backfill_sent_to,
                "report_sent_branch": backfill_sent_branch,
                "branch": backfill_owner_branch,
                "history": [
                    {
                        "author_name": entry["user_name"],
                        "author_email": u_email,
                        "action": entry["action"],
                        "new_status": mapped_status,
                        "notes": entry["note"],
                    }
                ],
            },
            db_path=db_path,
        )
        new_info = (
            str(created_lead["id"]),
            mapped_status,
            str(created_lead.get("report_sent_to") or "").strip(),
            str(created_lead.get("report_sent_branch") or "").strip(),
        )
        existing_by_entity[(et, eid, u_email)] = new_info
        existing_by_company[(clean_company.lower(), u_email)] = new_info
        created_count += 1

    if created_count > 0 and db_path is not None and (
        os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("ENABLE_S3_TRACKER_BACKUP") or settings.env != "local"
    ):
        backup_db_to_s3(db_path)

    return created_count


def record_initial_custom_approach_log(
    entity_id: str,
    company_name: str,
    tracker_status: str,
    note: str | None,
    user_name: str,
    user_email: str,
    report_sent_to: str | None = None,
    report_sent_branch: str | None = None,
) -> None:
    """Records an initial approach log entry for a manually added external ('custom') company."""
    from src.api.dsql_client import is_dsql_enabled

    tracker_to_sales: dict[str, SalesStatus] = {
        "Assigned": SalesStatus.NOT_CONTACTED,
        "Contacted": SalesStatus.CONTACTED,
        "Quoted": SalesStatus.REPORT_GENERATED,
        "Report Sent": SalesStatus.REPORT_SENT,
        "Meeting Scheduled": SalesStatus.IN_PROGRESS,
        "Feedback Received": SalesStatus.IN_PROGRESS,
        "Trial Shipment": SalesStatus.IN_PROGRESS,
        "On Hold": SalesStatus.ON_HOLD,
        "Closed / Lost": SalesStatus.NOT_INTERESTED,
        "Won": SalesStatus.CONVERTED_TO_ACTIVE,
    }
    sales_status = tracker_to_sales.get(tracker_status, SalesStatus.CONTACTED)
    if sales_status == SalesStatus.REPORT_GENERATED:
        action = SalesAction.INTERNAL_WORK
    elif sales_status == SalesStatus.REPORT_SENT:
        action = SalesAction.SENT_REPORT
    elif sales_status == SalesStatus.IN_PROGRESS:
        action = SalesAction.FOLLOW_UP_SCHEDULED
    elif sales_status in (SalesStatus.ON_HOLD, SalesStatus.NOT_INTERESTED):
        action = SalesAction.OTHER
    else:
        action = SalesAction.CALLED_CUSTOMER

    now_iso = datetime.now(UTC).isoformat()
    log_id = str(uuid.uuid4())
    clean_email = (user_email or "sales@jfll.com").strip().lower()
    clean_name = (user_name or clean_email.split("@")[0].replace(".", " ").title()).strip()

    if is_dsql_enabled():
        _write_approach_log_to_dsql(
            log_id=log_id,
            entity_type="custom",
            entity_id=entity_id,
            company_name=company_name,
            action=action.value,
            status=sales_status.value,
            note=note,
            user_name=clean_name,
            user_email=clean_email,
            created_at=now_iso,
            report_sent_to=report_sent_to,
            report_sent_branch=report_sent_branch,
            strict=False,
        )
        return

    with _FILE_LOCK:
        data = load_approach_data()
        entity = _get_or_create_entity(data, "custom", entity_id)
        entity["current_status"] = sales_status.value
        entity["company_name"] = company_name
        entity.setdefault("logs", []).append(
            {
                "id": log_id,
                "action": action.value,
                "previous_status": SalesStatus.NOT_CONTACTED.value,
                "status": sales_status.value,
                "note": note,
                "report_sent_to": report_sent_to,
                "report_sent_branch": report_sent_branch,
                "company_name": company_name,
                "salesperson_name": clean_name,
                "salesperson_email": clean_email,
                "created_at": now_iso,
            }
        )
        save_approach_data(data)


def _write_approach_log_to_dsql(
    log_id: str,
    entity_type: str,
    entity_id: str,
    company_name: str | None,
    action: str,
    status: str,
    note: str | None,
    user_name: str,
    user_email: str,
    created_at: str | None = None,
    report_sent_to: str | None = None,
    report_sent_branch: str | None = None,
    *,
    strict: bool = False,
) -> bool:
    """Writes a prospect approach log record to Aurora DSQL when enabled.

    Returns True if successfully written to DSQL, False if DSQL is not enabled or on non-strict error.
    """
    try:
        from src.api.dsql_client import execute_dsql_query, is_dsql_enabled

        if not is_dsql_enabled():
            return False

        sql = """
        INSERT INTO prospect_approach_logs (
            id, entity_type, entity_id, company_name,
            action, status, note, report_sent_to, report_sent_branch,
            logged_by, logged_by_email, created_at
        ) VALUES (
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?
        ) ON CONFLICT (id) DO UPDATE SET
            entity_type = EXCLUDED.entity_type,
            entity_id = EXCLUDED.entity_id,
            company_name = EXCLUDED.company_name,
            action = EXCLUDED.action,
            status = EXCLUDED.status,
            note = EXCLUDED.note,
            report_sent_to = EXCLUDED.report_sent_to,
            report_sent_branch = EXCLUDED.report_sent_branch,
            logged_by = EXCLUDED.logged_by,
            logged_by_email = EXCLUDED.logged_by_email,
            created_at = EXCLUDED.created_at;
        """.strip()
        params = (
            log_id,
            entity_type,
            entity_id,
            company_name or "",
            action,
            status,
            note or "",
            report_sent_to or "",
            report_sent_branch or "",
            user_name,
            user_email,
            created_at or datetime.now(UTC).isoformat(),
        )
        execute_dsql_query(sql, params)
        logger.debug("Approach Logs: Written log %s for %s %s to DSQL", log_id, entity_type, entity_id)
        return True
    except Exception as err:
        logger.warning("Approach Logs: Failed to write prospect approach log to DSQL: %s", err)
        if strict:
            raise
        return False


class ApproachLogDirectRequest(BaseModel):
    entity_type: ApproachEntityType = "datamyne"
    entity_id: str
    company_name: str | None = None
    action: SalesAction = SalesAction.CALLED_CUSTOMER
    status: SalesStatus = SalesStatus.CONTACTED
    note: str | None = None
    report_sent_to: str | None = None
    report_sent_branch: str | None = None


@approach_router.post(
    "/log",
    response_model=EntityApproachHistory,
    summary="Log a sales approach activity directly",
)
def post_direct_approach_log(
    payload: ApproachLogDirectRequest,
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
    background_tasks: BackgroundTasks = None,
) -> EntityApproachHistory:
    """Convenience endpoint accepting full payload including entity coordinates."""
    create_payload = ApproachLogCreate(
        action=payload.action,
        status=payload.status,
        note=payload.note,
        company_name=payload.company_name,
        report_sent_to=payload.report_sent_to,
        report_sent_branch=payload.report_sent_branch,
    )
    return log_approach_activity(
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        payload=create_payload,
        authorization=authorization,
        x_device_fingerprint=x_device_fingerprint,
        background_tasks=background_tasks,
    )


def _validate_approach_transition(current_status: SalesStatus, payload: ApproachLogCreate) -> None:
    target_status = payload.status
    current_rank = FUNNEL_RANKS.get(current_status, 0)
    target_rank = FUNNEL_RANKS.get(target_status, 0)

    if target_rank < current_rank and not payload.note:
        raise HTTPException(
            status_code=422,
            detail=f"Moving status backward from '{current_status.value}' to '{target_status.value}' requires an explanatory note.",
        )

    if target_status in MANDATORY_NOTE_STATUSES and not payload.note:
        raise HTTPException(
            status_code=422,
            detail=f"Setting status to '{target_status.value}' requires an explanatory note.",
        )


@approach_router.post(
    "/{entity_type}/{entity_id}",
    response_model=EntityApproachHistory,
    summary="Log a sales approach activity",
)
def log_approach_activity(
    entity_type: ApproachEntityType,
    entity_id: str,
    payload: ApproachLogCreate,
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
    background_tasks: BackgroundTasks = None,
) -> EntityApproachHistory:
    """
    Records a sales outreach action, validates status transitions, and enforces mandatory notes.
    """
    user = _authorize_approach_access(entity_type, authorization, x_device_fingerprint, Permission.LOG_APPROACH)
    user_email = user.get("sub", "sales.coordinator@jfll.com").strip().lower()
    user_name = user.get("name") or user_email.split("@")[0].replace(".", " ").title()

    # Rule: Converted to Active cannot be picked from standard status dropdown
    if payload.status == SalesStatus.CONVERTED_TO_ACTIVE:
        raise HTTPException(
            status_code=400,
            detail="Cannot select 'Converted to Active' directly. Use the dedicated Convert to Active button.",
        )

    from src.api.dsql_client import is_dsql_enabled
    from src.api.lead_tracker_db import resolve_entity_datamyne_meta
    from src.api.lead_tracker_seeder import resolve_report_sent_routing

    is_admin = _is_admin_caller(user)
    target_status = payload.status
    now_iso = datetime.now(UTC).isoformat()
    log_id = str(uuid.uuid4())
    dm_meta = resolve_entity_datamyne_meta(entity_type, entity_id, payload.company_name)
    resolved_sent_to, resolved_sent_branch = resolve_report_sent_routing(
        payload.report_sent_to,
        payload.report_sent_branch,
        commodity_category=dm_meta.get("category"),
        entity_country=dm_meta.get("country"),
        logged_by_name=user_name,
        logged_by_email=user_email,
    )

    if is_dsql_enabled():
        try:
            dsql_res = _load_entity_history_from_dsql(entity_type, entity_id, company_name=payload.company_name)
        except Exception as err:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to load current approach status from Aurora DSQL.",
            ) from err

        existing_hist = dsql_res[0] if dsql_res else None
        latest_company = dsql_res[1] if dsql_res else None
        if is_admin:
            current_status = existing_hist.current_status if existing_hist else SalesStatus.NOT_CONTACTED
        else:
            own_dsql_logs = [
                l for l in (existing_hist.logs if existing_hist else [])
                if l.salesperson_email.strip().lower() == user_email
            ]
            current_status = own_dsql_logs[0].status if own_dsql_logs else SalesStatus.NOT_CONTACTED
        _validate_approach_transition(current_status, payload)

        effective_company = payload.company_name or latest_company
        try:
            written = _write_approach_log_to_dsql(
                log_id=log_id,
                entity_type=entity_type,
                entity_id=entity_id,
                company_name=effective_company,
                action=payload.action.value,
                status=target_status.value,
                note=payload.note,
                user_name=user_name,
                user_email=user_email,
                created_at=now_iso,
                report_sent_to=resolved_sent_to,
                report_sent_branch=resolved_sent_branch,
                strict=True,
            )
            if not written:
                raise RuntimeError("DSQL approach log write returned False")
        except Exception as err:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to persist approach log to Aurora DSQL. Please retry.",
            ) from err

        _sync_to_lead_tracker(
            entity_type=entity_type,
            entity_id=entity_id,
            company_name=effective_company,
            action=payload.action.value,
            status=target_status,
            note=payload.note,
            user_name=user_name,
            user_email=user_email,
            report_sent_to=resolved_sent_to,
            report_sent_branch=resolved_sent_branch,
        )

        logger.info(
            "Sales Approach Logged: %s %s -> %s by %s",
            entity_type,
            entity_id,
            target_status.value,
            user_email,
            extra={
                "event": "SALES_APPROACH_LOGGED",
                "entity_type": entity_type,
                "entity_id": entity_id,
                "action": payload.action.value,
                "status": target_status.value,
                "user_email": user_email,
            },
        )

        new_log_entry = ApproachLogEntry(
            id=log_id,
            action=payload.action,
            previous_status=current_status,
            status=target_status,
            note=payload.note,
            report_sent_to=resolved_sent_to,
            report_sent_branch=resolved_sent_branch,
            salesperson_name=user_name,
            salesperson_email=user_email,
            created_at=now_iso,
        )
        prior_logs = list(existing_hist.logs) if existing_hist else []
        return _scope_history_for_caller(
            EntityApproachHistory(
                entity_type=entity_type,
                entity_id=entity_id,
                current_status=target_status,
                is_active_converted=existing_hist.is_active_converted if existing_hist else False,
                converted_at=existing_hist.converted_at if existing_hist else None,
                conversion_start_date=existing_hist.conversion_start_date if existing_hist else None,
                logs=[new_log_entry, *prior_logs],
            ),
            is_admin,
            user_email,
        )

    with _FILE_LOCK:
        data = load_approach_data()
        entity = _get_or_create_entity(data, entity_type, entity_id)

        if is_admin:
            current_status_val = entity.get("current_status", SalesStatus.NOT_CONTACTED.value)
        else:
            own_file_logs = sorted(
                [
                    l for l in entity.get("logs", [])
                    if str(l.get("salesperson_email") or "").strip().lower() == user_email
                ],
                key=lambda l: l.get("created_at", ""),
            )
            current_status_val = (
                own_file_logs[-1].get("status", SalesStatus.NOT_CONTACTED.value)
                if own_file_logs
                else SalesStatus.NOT_CONTACTED.value
            )
        try:
            current_status = SalesStatus(current_status_val)
        except ValueError:
            current_status = SalesStatus.NOT_CONTACTED

        _validate_approach_transition(current_status, payload)

        new_entry = {
            "id": log_id,
            "action": payload.action.value,
            "previous_status": current_status.value,
            "status": target_status.value,
            "note": payload.note,
            "report_sent_to": resolved_sent_to,
            "report_sent_branch": resolved_sent_branch,
            "company_name": payload.company_name,
            "salesperson_name": user_name,
            "salesperson_email": user_email,
            "created_at": now_iso,
        }

        entity["current_status"] = target_status.value
        if payload.company_name:
            entity["company_name"] = payload.company_name
        if "logs" not in entity:
            entity["logs"] = []
        entity["logs"].append(new_entry)

        save_approach_data(data, background_tasks=background_tasks)

    # Sync touchpoint to Lead Status Tracker SQLite database
    _sync_to_lead_tracker(
        entity_type=entity_type,
        entity_id=entity_id,
        company_name=payload.company_name,
        action=payload.action.value,
        status=target_status,
        note=payload.note,
        user_name=user_name,
        user_email=user_email,
        report_sent_to=resolved_sent_to,
        report_sent_branch=resolved_sent_branch,
    )

    logger.info(
        "Sales Approach Logged: %s %s -> %s by %s",
        entity_type,
        entity_id,
        target_status.value,
        user_email,
        extra={
            "event": "SALES_APPROACH_LOGGED",
            "entity_type": entity_type,
            "entity_id": entity_id,
            "action": payload.action.value,
            "status": target_status.value,
            "user_email": user_email,
        },
    )

    logs_sorted = list(entity["logs"])
    logs_sorted.sort(key=lambda l: l.get("created_at", ""), reverse=True)

    return _scope_history_for_caller(
        EntityApproachHistory(
            entity_type=entity_type,
            entity_id=entity_id,
            current_status=target_status,
            is_active_converted=entity.get("is_active_converted", False),
            converted_at=entity.get("converted_at"),
            conversion_start_date=entity.get("conversion_start_date"),
            logs=[ApproachLogEntry(**item) for item in logs_sorted],
        ),
        is_admin,
        user_email,
    )


@approach_router.post(
    "/{entity_type}/{entity_id}/convert-to-active",
    response_model=EntityApproachHistory,
    summary="Convert an inactive client or lead to Active",
)
def convert_client_to_active(
    entity_type: ApproachEntityType,
    entity_id: str,
    payload: ConvertToActiveRequest,
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
    background_tasks: BackgroundTasks = None,
) -> EntityApproachHistory:
    """
    Dedicated transition workflow: sets status to 'Converted to Active',
    records the effective start date, and appends a permanent milestone log.
    """
    user = _authorize_approach_access(entity_type, authorization, x_device_fingerprint, Permission.LOG_APPROACH)
    user_email = (user.get("sub") or "").strip().lower()
    user_role = (user.get("role") or "").strip()
    if user_role.lower() == "viewer" or (
        user_email not in ROOT_ADMIN_EMAILS and not has_permission(user_role, Permission.LOG_APPROACH)
    ):
        raise HTTPException(
            status_code=403,
            detail="FORBIDDEN_CONVERSION: Role not authorized to convert client to active.",
        )
    user_email = user.get("sub", "sales.coordinator@jfll.com").strip().lower()
    user_name = user.get("name") or user_email.split("@")[0].replace(".", " ").title()

    conversion_time = datetime.now(UTC).isoformat()
    log_id = str(uuid.uuid4())
    activation_note = f"Converted to Active. Effective start date: {payload.start_date}."
    if payload.note:
        activation_note += f" Handover Notes: {payload.note}"

    from src.api.dsql_client import is_dsql_enabled

    if is_dsql_enabled():
        try:
            dsql_res = _load_entity_history_from_dsql(entity_type, entity_id)
        except Exception as err:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to load current approach status from Aurora DSQL.",
            ) from err

        existing_hist = dsql_res[0] if dsql_res else None
        latest_company = dsql_res[1] if dsql_res else None
        previous_status = existing_hist.current_status if existing_hist else SalesStatus.NOT_CONTACTED

        try:
            written = _write_approach_log_to_dsql(
                log_id=log_id,
                entity_type=entity_type,
                entity_id=entity_id,
                company_name=latest_company,
                action=SalesAction.OTHER.value,
                status=SalesStatus.CONVERTED_TO_ACTIVE.value,
                note=activation_note,
                user_name=user_name,
                user_email=user_email,
                created_at=conversion_time,
                strict=True,
            )
            if not written:
                raise RuntimeError("DSQL approach conversion write returned False")
        except Exception as err:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Unable to persist active conversion to Aurora DSQL. Please retry.",
            ) from err

        _sync_to_lead_tracker(
            entity_type=entity_type,
            entity_id=entity_id,
            company_name=latest_company,
            action=SalesAction.OTHER.value,
            status=SalesStatus.CONVERTED_TO_ACTIVE,
            note=activation_note,
            user_name=user_name,
            user_email=user_email,
        )

        logger.info(
            "Client Converted to Active: %s %s by %s (Start Date: %s)",
            entity_type,
            entity_id,
            user_email,
            payload.start_date,
            extra={
                "event": "CLIENT_CONVERTED_ACTIVE",
                "entity_type": entity_type,
                "entity_id": entity_id,
                "user_email": user_email,
                "start_date": payload.start_date,
            },
        )

        new_entry = ApproachLogEntry(
            id=log_id,
            action=SalesAction.OTHER,
            previous_status=previous_status,
            status=SalesStatus.CONVERTED_TO_ACTIVE,
            note=activation_note,
            salesperson_name=user_name,
            salesperson_email=user_email,
            created_at=conversion_time,
        )
        prior_logs = list(existing_hist.logs) if existing_hist else []
        return EntityApproachHistory(
            entity_type=entity_type,
            entity_id=entity_id,
            current_status=SalesStatus.CONVERTED_TO_ACTIVE,
            is_active_converted=True,
            converted_at=conversion_time,
            conversion_start_date=payload.start_date,
            logs=[new_entry, *prior_logs],
        )

    with _FILE_LOCK:
        data = load_approach_data()
        entity = _get_or_create_entity(data, entity_type, entity_id)

        previous_status_str = entity.get("current_status", SalesStatus.NOT_CONTACTED.value)

        new_entry_dict = {
            "id": log_id,
            "action": SalesAction.OTHER.value,
            "previous_status": previous_status_str,
            "status": SalesStatus.CONVERTED_TO_ACTIVE.value,
            "note": activation_note,
            "salesperson_name": user_name,
            "salesperson_email": user_email,
            "created_at": conversion_time,
        }

        entity["current_status"] = SalesStatus.CONVERTED_TO_ACTIVE.value
        entity["is_active_converted"] = True
        entity["converted_at"] = conversion_time
        entity["conversion_start_date"] = payload.start_date
        if "logs" not in entity:
            entity["logs"] = []
        entity["logs"].append(new_entry_dict)

        save_approach_data(data, background_tasks=background_tasks)

    # Sync touchpoint to Lead Status Tracker SQLite database
    _sync_to_lead_tracker(
        entity_type=entity_type,
        entity_id=entity_id,
        company_name=entity.get("company_name"),
        action=SalesAction.OTHER.value,
        status=SalesStatus.CONVERTED_TO_ACTIVE,
        note=activation_note,
        user_name=user_name,
        user_email=user_email,
    )

    logger.info(
        "Client Converted to Active: %s %s by %s (Start Date: %s)",
        entity_type,
        entity_id,
        user_email,
        payload.start_date,
        extra={
            "event": "CLIENT_CONVERTED_ACTIVE",
            "entity_type": entity_type,
            "entity_id": entity_id,
            "user_email": user_email,
            "start_date": payload.start_date,
        },
    )

    logs_sorted = list(entity["logs"])
    logs_sorted.sort(key=lambda l: l.get("created_at", ""), reverse=True)

    return EntityApproachHistory(
        entity_type=entity_type,
        entity_id=entity_id,
        current_status=SalesStatus.CONVERTED_TO_ACTIVE,
        is_active_converted=True,
        converted_at=conversion_time,
        conversion_start_date=payload.start_date,
        logs=[ApproachLogEntry(**item) for item in logs_sorted],
    )

