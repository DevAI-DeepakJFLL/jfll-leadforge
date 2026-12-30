"""FastAPI router and persistence controller for Phase 2 Lead Status Tracker.

Follows freight-forwarding domain concepts (Transport Mode, Routing Control,
Sales Feedback, Follow-up Cadence, Rate Validity Horizon) and DSA-conscious design principles:
- SQLite persistence backed by WAL mode for multi-worker safe concurrency.
- O(log N) indexed lookups and queries via relational SQLite tables.
- Single O(N) pass for high-level executive KPI metrics.
- Automatic migration from legacy lead_tracker.json or Phase2/Lead_Tracker.xlsx.
- S3 backup & restore integration for serverless cloud durability.
"""

import logging
import os
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from src.api.access_control import (
    ROOT_ADMIN_EMAILS,
    Permission,
    get_allowlist,
    has_permission,
)
from src.api.config import settings
from src.api.helpers import validate_bearer_session
from src.api.lead_tracker_db import (
    add_activity,
    backfill_missing_lead_countries,
    backup_db_to_s3,
    create_lead,
    deduplicate_per_user_tracker_rows,
    delete_lead,
    find_potential_duplicates,
    get_all_leads,
    get_db_connection,
    get_kpis,
    get_lead_by_id,
    has_datamyne_country_index,
    init_db,
    migrate_from_json_if_needed,
    resolve_entity_country,
    restore_db_from_s3,
    update_lead,
)
from src.api.lead_tracker_db import (
    get_storage_path as get_lead_tracker_db_storage_path,
)
from src.api.lead_tracker_models import (
    DuplicateCheckResponse,
    DuplicateLeadMatch,
    LeadTrackerCreate,
    LeadTrackerItem,
    LeadTrackerUpdate,
    TrackerActivityCreate,
    TrackerKPIs,
)
from src.api.lead_tracker_seeder import SALES_REP_EMAILS

lead_tracker_router = APIRouter(prefix="/api/v1/lead-tracker", tags=["Lead Status Tracker"])

_ROUTER_LOCK = threading.Lock()
_DB_INITIALIZED = False

TRACKER_ADMIN_EMAILS = {
    "deepak@jfll.com",
    "tyra.theknath@jfll.com",
    "tyra@jfll.com",
}

TRACKER_ADMIN_ROLES = {
    "root admin",
    "admin",
    "leadership",
    "tech lead",
}

TRACKER_COORDINATOR_ROLES = {
    "coordinator",
    "sales coordinator",
}

TRACKER_ALLOWED_ROLES = {
    "root admin",
    "admin",
    "leadership",
    "tech lead",
    "commercial lead",
    "commercial",
    "sales",
    "sales representative",
    "sales rep",
    "sales coordinator",
    "coordinator",
    "sales executive",
    "operations",
}


def is_tracker_admin(user: dict[str, Any]) -> bool:
    """Checks whether the user has administrator or leadership privileges."""
    user_email = (user.get("sub") or "").strip().lower()
    role = (user.get("role") or "").strip().lower()
    return (
        user_email in TRACKER_ADMIN_EMAILS
        or user_email in ROOT_ADMIN_EMAILS
        or role in TRACKER_ADMIN_ROLES
        or has_permission(role, Permission.ADMIN_PORTAL)
    )


def is_tracker_team_member(user: dict[str, Any]) -> bool:
    """Checks whether user belongs to authorized sales, operations, or admin roles."""
    if is_tracker_admin(user):
        return True
    role = (user.get("role") or "").strip().lower()
    return (
        role in TRACKER_COORDINATOR_ROLES
        or "coordinator" in role
        or role in TRACKER_ALLOWED_ROLES
        or has_permission(role, Permission.LOG_APPROACH)
    )


def get_storage_path() -> Path:
    """Resolves legacy json persistence path."""
    custom_path = os.getenv("LEAD_TRACKER_PATH")
    if custom_path:
        return Path(custom_path)
    if os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        return Path("/tmp/data/lead_tracker.json")
    base_dir = Path(__file__).resolve().parent.parent.parent
    return base_dir / "data" / "lead_tracker.json"


def get_db_path() -> Path:
    """Resolves SQLite database path via shared lead_tracker_db.get_storage_path."""
    return get_lead_tracker_db_storage_path()


_PER_USER_BACKFILL_DONE = False
_BRANCH_BACKFILL_DONE = False
_COUNTRY_BACKFILL_DONE = False


def _run_per_user_backfill_once(db_path: Path | None) -> None:
    global _PER_USER_BACKFILL_DONE, _BRANCH_BACKFILL_DONE, _COUNTRY_BACKFILL_DONE
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    if not _PER_USER_BACKFILL_DONE:
        try:
            from src.api.approach_routes import (
                _run_deepak_emo_cleanup_once,
                backfill_missing_per_user_tracker_rows,
                seed_snehal_phase2_approach_logs_if_missing,
            )

            _run_deepak_emo_cleanup_once(db_path=db_path)
            seeded = seed_snehal_phase2_approach_logs_if_missing()
            if seeded:
                logger.info("Seeded %d Snehal Phase 2 approach logs into Aurora DSQL", seeded)
            created = backfill_missing_per_user_tracker_rows(db_path=db_path)
            if created:
                logger.info("Backfilled %d per-user Lead Tracker rows from historical approach logs", created)
            deduped = deduplicate_per_user_tracker_rows(db_path=db_path)
            if deduped:
                logger.info("Archived %d duplicate per-user Lead Tracker rows", deduped)
            _PER_USER_BACKFILL_DONE = True
        except Exception as err:
            logger.warning("Per-user Lead Tracker backfill notice: %s", err)

    if not _BRANCH_BACKFILL_DONE:
        try:
            from src.api.approach_routes import backfill_branch_from_assignee_and_logs

            branch_fixed = backfill_branch_from_assignee_and_logs(db_path=db_path)
            if branch_fixed:
                logger.info("Backfilled branch metadata on %d Lead Tracker / approach records", branch_fixed)
            if db_path is not None or has_datamyne_country_index():
                _BRANCH_BACKFILL_DONE = True
        except Exception as err:
            logger.warning("Branch metadata backfill notice: %s", err)

    if not _COUNTRY_BACKFILL_DONE:
        try:
            country_updated = backfill_missing_lead_countries(db_path=db_path)
            if country_updated:
                logger.info("Backfilled country on %d Lead Tracker rows", country_updated)
            if has_datamyne_country_index():
                _COUNTRY_BACKFILL_DONE = True
        except Exception as err:
            logger.warning("Lead Tracker country backfill notice: %s", err)


def _ensure_db_initialized() -> Path | None:
    """Ensures DSQL schema (runtime) or SQLite schema (local/tests) is initialized."""
    global _DB_INITIALIZED
    from src.api.dsql_client import init_dsql_schema, is_dsql_enabled

    has_test_override = bool(os.getenv("LEAD_TRACKER_DB_PATH") or os.getenv("LEAD_TRACKER_PATH"))
    if not has_test_override and is_dsql_enabled():
        with _ROUTER_LOCK:
            if not _DB_INITIALIZED:
                init_dsql_schema()
                _DB_INITIALIZED = True
        _run_per_user_backfill_once(None)
        return None

    db_path = get_db_path()
    with _ROUTER_LOCK:
        if not db_path.exists() and os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
            restore_db_from_s3(db_path)
        init_db(db_path)
        conn = get_db_connection(db_path)
        try:
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM lead_tracker_items")
            cnt = cur.fetchone()["cnt"]
        finally:
            conn.close()

        if cnt == 0:
            migrate_from_json_if_needed(json_path=get_storage_path(), db_path=db_path)
        _DB_INITIALIZED = True
    _run_per_user_backfill_once(db_path)
    return db_path


def _maybe_backup_sqlite_to_s3(db_path: Path | None) -> None:
    if db_path is None:
        return
    if (
        os.getenv("AWS_LAMBDA_FUNCTION_NAME")
        or settings.env != "local"
        or os.getenv("ENABLE_S3_TRACKER_BACKUP")
    ) and not backup_db_to_s3(db_path):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to persist Lead Tracker SQLite snapshot to S3. Please retry.",
        )


def reset_tracker_cache() -> None:
    """Resets memory state for clean test isolation."""
    global _DB_INITIALIZED, _PER_USER_BACKFILL_DONE, _COUNTRY_BACKFILL_DONE
    _DB_INITIALIZED = False
    _PER_USER_BACKFILL_DONE = False
    _COUNTRY_BACKFILL_DONE = False


def require_lead_tracker_auth(
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
) -> dict[str, Any]:
    """Validates session token and RBAC for Lead Status Tracker endpoints."""
    user = validate_bearer_session(
        authorization,
        x_device_fingerprint=x_device_fingerprint,
        resource_name="Lead Status Tracker",
        check_password_setup=True,
        require_header=True,
        missing_header_detail="Authentication required to access Lead Status Tracker",
    )
    assert user is not None

    if not is_tracker_team_member(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="PERMISSION_DENIED: Lead Status Tracker is restricted to sales team members, coordinators, and administrators.",
        )

    return user


def _caller_identity(user: dict[str, Any]) -> tuple[str, str]:
    caller_email = str(user.get("sub") or "").strip().lower()
    caller_name = str(user.get("name") or caller_email.split("@")[0].replace(".", " ").title()).strip()
    return caller_email, caller_name


def _resolve_owner_scope(user: dict[str, Any]) -> tuple[str | None, str | None]:
    """Returns (owner_email, owner_name) for non-admin users, or (None, None) for admins."""
    if is_tracker_admin(user):
        return None, None
    return _caller_identity(user)


def _is_lead_owned_by_user(lead: dict[str, Any], user: dict[str, Any]) -> bool:
    if is_tracker_admin(user):
        return True
    caller_email, caller_name = _caller_identity(user)
    lead_email = str(lead.get("assigned_to_email") or "").strip().lower()
    if lead_email:
        return bool(caller_email and lead_email == caller_email)
    lead_name = str(lead.get("assigned_to") or "").strip().lower()
    return bool(caller_name and lead_name == caller_name.lower())


def _require_lead_access(lead: dict[str, Any], user: dict[str, Any]) -> None:
    if not _is_lead_owned_by_user(lead, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only leads assigned to you can be accessed or updated.",
        )


def _resolve_rep_email(assigned_to: str, explicit_email: str | None = None) -> str | None:
    if explicit_email and explicit_email.strip():
        return explicit_email.strip().lower()
    target = assigned_to.strip().lower()
    if not target:
        return None
    for name, email in SALES_REP_EMAILS.items():
        if name.strip().lower() == target:
            return email.strip().lower()
    try:
        for entry in get_allowlist(status="active"):
            entry_name = str(entry.get("name") or "").strip().lower()
            entry_email = str(entry.get("email") or "").strip().lower()
            if entry_email and (entry_name == target or entry_email == target):
                return entry_email
    except Exception as err:
        logging.getLogger(__name__).warning("Unable to resolve assignee email from allowlist: %s", err)
    return None


@lead_tracker_router.get(
    "/kpis",
    response_model=TrackerKPIs,
    summary="Get Lead Status Tracker high-level executive KPIs",
)
def get_tracker_kpis(
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> TrackerKPIs:
    """Returns aggregated executive metrics (team-wide for admins, self-scoped for standard users)."""
    db_path = _ensure_db_initialized()
    owner_email, owner_name = _resolve_owner_scope(user)
    kpi_dict = get_kpis(db_path=db_path, owner_email=owner_email, owner_name=owner_name)
    return TrackerKPIs(**kpi_dict)


@lead_tracker_router.get(
    "/reps",
    summary="List active assignable sales representatives for Lead Tracker",
)
def get_assignable_reps(
    _user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> list[dict[str, str]]:
    """Returns deduplicated active users with non-viewer roles from the allowlist."""
    by_email: dict[str, dict[str, str]] = {}

    for entry in get_allowlist(status="active"):
        role = str(entry.get("role") or "").strip()
        if not role or role.lower() == "viewer":
            continue
        email = str(entry.get("email") or "").strip().lower()
        if not email:
            continue
        by_email[email] = {
            "name": str(entry.get("name") or email.split("@")[0].replace(".", " ").title()),
            "email": email,
            "role": role,
        }

    return sorted(by_email.values(), key=lambda r: r["name"].lower())


@lead_tracker_router.get(
    "/check-duplicate",
    response_model=DuplicateCheckResponse,
    summary="Check whether a company already exists in Lead Tracker before adding",
)
def check_duplicate_lead(
    company_name: str = Query(..., min_length=2, description="Candidate company name"),
    _user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> DuplicateCheckResponse:
    """Checks for active tracked leads matching candidate company_name."""
    db_path = _ensure_db_initialized()
    raw_matches = find_potential_duplicates(company_name, db_path=db_path)
    matches = [DuplicateLeadMatch(**m) for m in raw_matches]
    return DuplicateCheckResponse(has_duplicates=bool(matches), matches=matches)


@lead_tracker_router.get(
    "",
    response_model=list[LeadTrackerItem],
    summary="List tracked freight leads with branch/rep filtering and overdue alerts",
)
def list_tracked_leads(
    branch: str | None = Query(default=None, description="Filter by branch (Mumbai, Gujarat, South India, etc.)"),
    report_sent_branch: str | None = Query(default=None, description="Filter by branch where the report was sent"),
    assigned_to: str | None = Query(default=None, description="Filter by assigned sales coordinator"),
    status: str | None = Query(default=None, description="Filter by pipeline stage"),
    overdue_only: bool = Query(default=False, description="Filter only active leads with overdue next follow-up"),
    search: str | None = Query(default=None, max_length=200, description="Free-text search across company, contact, notes, action"),
    sort_by: str = Query(default="updated_at", description="Field to sort by: updated_at, next_followup_date, company_name"),
    order: str = Query(default="desc", description="Sort order: asc or desc"),
    limit: int = Query(default=200, ge=1, le=1000, description="Maximum number of leads to return"),
    offset: int = Query(default=0, ge=0, description="Pagination offset"),
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> list[LeadTrackerItem]:
    """Lists tracked leads (team-wide for admins; strictly self-assigned for standard users)."""
    db_path = _ensure_db_initialized()
    owner_email, owner_name = _resolve_owner_scope(user)

    leads = get_all_leads(
        branch=branch,
        report_sent_branch=report_sent_branch,
        assigned_to=assigned_to,
        status_filter=status,
        search=search,
        overdue_only=overdue_only,
        sort_by=sort_by,
        order=order,
        db_path=db_path,
        limit=limit,
        offset=offset,
        owner_email=owner_email,
        owner_name=owner_name,
    )

    return [LeadTrackerItem(**item) for item in leads]


@lead_tracker_router.get(
    "/{id}",
    response_model=LeadTrackerItem,
    summary="Get details and activity history for a specific tracked lead",
)
def get_tracked_lead(
    id: str,
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> LeadTrackerItem:
    """Returns single LeadTrackerItem with full chronological history."""
    db_path = _ensure_db_initialized()

    lead = get_lead_by_id(id, db_path=db_path)
    if not lead or lead.get("is_archived"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tracked lead with ID '{id}' not found",
        )
    _require_lead_access(lead, user)

    return LeadTrackerItem(**lead)


@lead_tracker_router.post(
    "",
    response_model=LeadTrackerItem,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new tracked freight lead",
)
def create_tracked_lead(
    payload: LeadTrackerCreate,
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> LeadTrackerItem:
    """Creates a new lead entry with JWT-enforced ownership, attribution, and DSQL durability."""
    db_path = _ensure_db_initialized()

    caller_email = (user.get("sub") or "sales@jfll.com").strip().lower()
    caller_name = (user.get("name") or caller_email.split("@")[0].replace(".", " ").title()).strip()

    lead_dict = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
    lead_dict["created_by"] = caller_name
    lead_dict["created_by_email"] = caller_email
    if not (lead_dict.get("country") or "").strip():
        resolved_country = resolve_entity_country(
            lead_dict.get("linked_entity_type"),
            lead_dict.get("linked_entity_id"),
            lead_dict.get("company_name"),
        )
        if resolved_country:
            lead_dict["country"] = resolved_country

    if is_tracker_admin(user):
        assigned_by = (payload.assigned_by or caller_name).strip()
        lead_dict["assigned_by"] = assigned_by
        lead_dict["assigned_to"] = (payload.assigned_to or caller_name).strip()
        resolved_email = _resolve_rep_email(lead_dict["assigned_to"], lead_dict.get("assigned_to_email"))
        if resolved_email:
            lead_dict["assigned_to_email"] = resolved_email
        elif lead_dict["assigned_to"].lower() == caller_name.lower():
            lead_dict["assigned_to_email"] = caller_email
    else:
        # Standard salespeople self-assign new leads rather than assigning onto peers
        lead_dict["assigned_to"] = caller_name
        lead_dict["assigned_to_email"] = caller_email
        lead_dict["assigned_by"] = caller_name

    try:
        created = create_lead(lead_dict, db_path=db_path)
    except Exception as err:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to persist new lead to AWS database. Please retry.",
        ) from err

    if (created.get("linked_entity_type") or "").strip().lower() == "custom":
        try:
            from src.api.approach_routes import record_initial_custom_approach_log

            record_initial_custom_approach_log(
                entity_id=str(created["id"]),
                company_name=str(created.get("company_name") or ""),
                tracker_status=str(created.get("status") or "Contacted"),
                note=created.get("feedback_notes"),
                user_name=str(created.get("assigned_to") or caller_name),
                user_email=str(created.get("assigned_to_email") or caller_email),
                report_sent_to=created.get("report_sent_to"),
                report_sent_branch=created.get("report_sent_branch"),
            )
        except Exception as log_err:
            logger.warning("Custom approach log write notice for %s: %s", created.get("id"), log_err)

    _maybe_backup_sqlite_to_s3(db_path)
    return LeadTrackerItem(**created)


@lead_tracker_router.patch(
    "/{id}",
    response_model=LeadTrackerItem,
    summary="Update status, feedback notes, follow-up date, or sales rep for a tracked lead",
)
def update_tracked_lead(
    id: str,
    payload: LeadTrackerUpdate,
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> LeadTrackerItem:
    """Updates lead attributes and records automatic audit history entries."""
    db_path = _ensure_db_initialized()

    existing = get_lead_by_id(id, db_path=db_path)
    if not existing or existing.get("is_archived"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tracked lead with ID '{id}' not found",
        )
    _require_lead_access(existing, user)

    update_data = payload.model_dump(exclude_unset=True) if hasattr(payload, "model_dump") else payload.dict(exclude_unset=True)
    if not update_data:
        return LeadTrackerItem(**existing)

    author_name = user.get("name") or "Sales Team"
    author_email = user.get("sub") or "sales@jfll.com"

    # Detect reassignment and enforce RBAC: only admins can reassign
    new_rep = update_data.get("assigned_to")
    old_rep = existing.get("assigned_to")
    new_rep_email = update_data.get("assigned_to_email")
    old_rep_email = existing.get("assigned_to_email")

    audit_activities: list[dict[str, Any]] = []
    is_reassignment = (
        (new_rep is not None and new_rep.strip() != (old_rep or "").strip())
        or (new_rep_email is not None and new_rep_email.strip().lower() != (old_rep_email or "").strip().lower())
    )
    if is_reassignment:
        if not is_tracker_admin(user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only administrators can reassign leads",
            )
        if not new_rep_email:
            resolved_email = _resolve_rep_email(new_rep or "")
            if resolved_email:
                update_data["assigned_to_email"] = resolved_email
                new_rep_email = resolved_email
        else:
            update_data["assigned_to_email"] = new_rep_email.strip().lower()
        rep_label = new_rep or new_rep_email or old_rep_email or "unassigned"
        audit_activities.append(
            {
                "action": "Reassignment",
                "author_name": author_name,
                "author_email": author_email,
                "old_status": existing.get("status"),
                "new_status": existing.get("status"),
                "notes": f"Reassigned from {old_rep} to {rep_label}",
            }
        )

    # Detect status changes and log activity
    new_status = update_data.get("status")
    old_status = existing.get("status")
    if new_status and new_status != old_status:
        audit_activities.append(
            {
                "action": "Status Change",
                "author_name": author_name,
                "author_email": author_email,
                "old_status": old_status,
                "new_status": new_status,
                "notes": update_data.get("feedback_notes") or f"Stage moved to {new_status}",
            }
        )

    if "country" not in update_data and (
        not (existing.get("country") or "").strip()
        or "linked_entity_type" in update_data
        or "linked_entity_id" in update_data
    ):
        resolved_country = resolve_entity_country(
            update_data.get("linked_entity_type") or existing.get("linked_entity_type"),
            update_data.get("linked_entity_id") if "linked_entity_id" in update_data else existing.get("linked_entity_id"),
            update_data.get("company_name") or existing.get("company_name"),
        )
        if resolved_country:
            update_data["country"] = resolved_country

    updated = update_lead(
        id,
        update_data,
        db_path=db_path,
        audit_activities=audit_activities or None,
    )

    _maybe_backup_sqlite_to_s3(db_path)

    return LeadTrackerItem(**updated)


@lead_tracker_router.post(
    "/{id}/activity",
    response_model=LeadTrackerItem,
    summary="Append a new touchpoint/activity log entry to a tracked lead",
)
def append_tracker_activity(
    id: str,
    payload: TrackerActivityCreate,
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> LeadTrackerItem:
    """Appends an interaction log entry to history and optionally updates stage/followup date."""
    db_path = _ensure_db_initialized()

    existing = get_lead_by_id(id, db_path=db_path)
    if not existing or existing.get("is_archived"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tracked lead with ID '{id}' not found",
        )
    _require_lead_access(existing, user)

    user_email = (user.get("sub") or "").strip().lower()
    is_privileged = is_tracker_admin(user)

    # Prevent audit log author spoofing: bind attribution to verified JWT identity
    # Privileged admins may override author attribution; standard callers are locked to session
    if is_privileged and payload.author_email:
        author_email = payload.author_email.strip().lower()
        author_name = payload.author_name or author_email.split("@")[0].replace(".", " ").title()
    else:
        author_email = user_email or "sales@jfll.com"
        author_name = user.get("name") or author_email.split("@")[0].replace(".", " ").title()

    activity_data = {
        "action": payload.action,
        "author_name": author_name,
        "author_email": author_email,
        "status": payload.status,
        "next_followup_date": payload.next_followup_date,
        "notes": payload.notes,
        "report_sent_to": payload.report_sent_to,
        "report_sent_branch": payload.report_sent_branch,
        "pipeline_status": payload.pipeline_status,
        "pipeline_remarks": payload.pipeline_remarks,
    }

    add_activity(id, activity_data, db_path=db_path)
    updated = get_lead_by_id(id, db_path=db_path)

    _maybe_backup_sqlite_to_s3(db_path)

    return LeadTrackerItem(**updated)


@lead_tracker_router.delete(
    "/{id}",
    summary="Delete or archive a tracked lead",
)
def delete_tracked_lead(
    id: str,
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> dict[str, Any]:
    """Deletes or archives a tracked lead record by ID."""
    if not is_tracker_admin(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can delete or archive leads",
        )
    db_path = _ensure_db_initialized()

    existing = get_lead_by_id(id, db_path=db_path)
    if not existing or existing.get("is_archived"):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tracked lead with ID '{id}' not found",
        )

    delete_lead(id, hard_delete=False, db_path=db_path)

    _maybe_backup_sqlite_to_s3(db_path)

    return {
        "success": True,
        "deleted_id": id,
        "status": "success",
        "message": f"Tracked lead '{existing['company_name']}' has been archived",
        "id": id,
    }


def _require_tracker_admin(user: dict[str, Any]) -> None:
    if not is_tracker_admin(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="PERMISSION_DENIED: Only administrators may run S3 database sync or restore.",
        )


@lead_tracker_router.post(
    "/sync-s3",
    summary="Manually trigger synchronization of Lead Tracker database to AWS S3",
)
def sync_tracker_to_s3(
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> dict[str, Any]:
    """Flushes active SQLite database snapshot to AWS S3 bucket."""
    _require_tracker_admin(user)
    db_path = _ensure_db_initialized()
    if db_path is None:
        return {
            "status": "skipped",
            "message": "Aurora DSQL is active; SQLite S3 sync skipped",
        }
    ok = backup_db_to_s3(db_path)
    if not ok and (os.getenv("AWS_LAMBDA_FUNCTION_NAME") or settings.env != "local"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to persist Lead Tracker SQLite snapshot to S3.",
        )
    return {
        "status": "success" if ok else "skipped",
        "message": "SQLite database synced to S3" if ok else "S3 sync skipped (running locally or S3 unreachable)",
    }


@lead_tracker_router.post(
    "/restore-s3",
    summary="Manually trigger restoration of Lead Tracker database from AWS S3",
)
def restore_tracker_from_s3(
    user: dict[str, Any] = Depends(require_lead_tracker_auth),
) -> dict[str, Any]:
    """Fetches SQLite database snapshot from AWS S3 and replaces local file."""
    _require_tracker_admin(user)
    db_path = get_db_path()
    ok = restore_db_from_s3(db_path)
    if ok:
        reset_tracker_cache()
        _ensure_db_initialized()
    return {
        "status": "success" if ok else "skipped",
        "message": "SQLite database restored from S3" if ok else "No remote S3 snapshot restored",
    }
