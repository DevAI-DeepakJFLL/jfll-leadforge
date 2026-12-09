from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from src.api.access_control import (
    Permission,
    add_to_allowlist,
    approve_access_request,
    block_device,
    get_access_requests,
    get_allowlist,
    get_blocked_devices,
    reject_access_request,
    remove_from_allowlist,
    unblock_entity,
)
from src.api.helpers import require_permission
from src.api.models import (
    AccessRequestApproval,
    AccessRequestRejection,
    AccessRequestResponse,
    AllowlistEntryCreate,
    AllowlistEntryResponse,
)

admin_router = APIRouter(prefix="/api/v1/admin", tags=["Root Administration"])


require_admin_portal = require_permission(Permission.ADMIN_PORTAL)
require_manage_users = require_permission(Permission.MANAGE_USERS)


def require_admin(
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
) -> dict[str, Any]:
    """
    Enforces that the caller has an active authenticated session
    AND administrative privileges (Permission.ADMIN_PORTAL).
    """
    return require_admin_portal(authorization, x_device_fingerprint=x_device_fingerprint)


@admin_router.get(
    "/stats",
    summary="Get access portal telemetry (pending requests, active allowlist)",
)
def get_admin_stats(
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Returns quick telemetry counts for the admin notification badge and header."""
    all_requests = get_access_requests()
    pending = [r for r in all_requests if r.get("status") == "pending"]
    active_allowlist = get_allowlist(status="active")

    return {
        "pending_requests_count": len(pending),
        "active_allowlist_count": len(active_allowlist),
        "total_requests_count": len(all_requests),
    }


@admin_router.get(
    "/access-requests",
    response_model=list[AccessRequestResponse],
    summary="List all application access requests",
)
def list_access_requests(
    status: str | None = Query(default=None, description="Filter by status: pending, approved, rejected, all"),
    _admin: dict[str, Any] = Depends(require_admin),
):
    """Lists access requests submitted from the login screen for administrative review."""
    return get_access_requests(status=status)


@admin_router.post(
    "/access-requests/{request_id}/approve",
    response_model=dict[str, Any],
    summary="Approve access request and grant allowlist access",
)
def approve_request(
    request_id: str,
    payload: AccessRequestApproval = AccessRequestApproval(),
    admin: dict[str, Any] = Depends(require_manage_users),
):
    """
    Approves a pending access request, assigns the specified functional role,
    and automatically enrolls the user in the active allowlist.
    """
    admin_email = admin.get("sub", "admin")

    try:
        req = approve_access_request(
            request_id=request_id,
            role=payload.role,
            reviewed_by=admin_email,
            notes=payload.notes,
        )
        resp = {
            "success": True,
            "message": f"Access granted to {req['email']} with role '{payload.role}'.",
            "request": req,
        }
        if req.get("setup_token"):
            resp["setup_token"] = req["setup_token"]
        return resp
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Access request '{request_id}' not found.")
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to approve access request.")


@admin_router.post(
    "/access-requests/{request_id}/reject",
    response_model=dict[str, Any],
    summary="Reject access request",
)
def reject_request(
    request_id: str,
    payload: AccessRequestRejection = AccessRequestRejection(),
    admin: dict[str, Any] = Depends(require_manage_users),
):
    """Rejects a pending access request with optional explanatory notes."""
    admin_email = admin.get("sub", "admin")

    try:
        req = reject_access_request(
            request_id=request_id,
            reviewed_by=admin_email,
            notes=payload.notes,
        )
        return {
            "success": True,
            "message": f"Access request for {req['email']} declined.",
            "request": req,
        }
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Access request '{request_id}' not found.")
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to reject access request.")


@admin_router.get(
    "/allowlist",
    response_model=list[AllowlistEntryResponse],
    summary="List all authorized personnel on the email allowlist",
)
def list_allowlist(
    status: str | None = Query(default=None, description="Filter by status: active, revoked, all"),
    search: str | None = Query(default=None, description="Filter by email, name or role"),
    _admin: dict[str, Any] = Depends(require_admin),
):
    """Lists current authorized personnel on the email allowlist."""
    return get_allowlist(status=status, search=search)


@admin_router.post(
    "/allowlist",
    response_model=dict[str, Any],
    summary="Add an employee directly to the email allowlist",
)
def create_allowlist_entry(
    payload: AllowlistEntryCreate,
    admin: dict[str, Any] = Depends(require_manage_users),
):
    """Adds a new employee email directly to the allowlist without waiting for a request."""
    admin_email = admin.get("sub", "admin")

    try:
        entry = add_to_allowlist(
            email=payload.email,
            name=payload.name,
            role=payload.role,
            added_by=admin_email,
        )
        resp = {
            "success": True,
            "message": f"Added {entry['email']} ({entry['role']}) to allowlist.",
            "entry": entry,
        }
        if entry.get("setup_token"):
            resp["setup_token"] = entry["setup_token"]
        return resp
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))


@admin_router.delete(
    "/allowlist/{email}",
    response_model=dict[str, Any],
    summary="Revoke an employee's access",
)
def revoke_allowlist_entry(
    email: str,
    admin: dict[str, Any] = Depends(require_manage_users),
):
    """
    Revokes access for an email address.
    Invalidates any active session for that user immediately.
    Self-lockout and root administrator revocation are strictly prevented.
    """
    admin_email = admin.get("sub", "admin")

    try:
        entry = remove_from_allowlist(email=email, removed_by=admin_email)
        return {
            "success": True,
            "message": f"Access revoked for {entry['email']}.",
            "entry": entry,
        }
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Email '{email}' not found in allowlist.")


@admin_router.get(
    "/blocked-entities",
    summary="List permanently blocked bot machines and IP addresses",
)
@admin_router.get(
    "/blocked-devices",
    summary="List permanently blocked devices",
)
def list_blocked_entities(
    status: str = Query(default="active", description="active, unblocked, all"),
    _admin: dict[str, Any] = Depends(require_admin),
) -> list[dict[str, Any]]:
    """Returns directory of machines permanently blocked for automated bot activity."""
    return get_blocked_devices(status=status)


class BlockDevicePayload(BaseModel):
    fingerprint: str
    reason: str = "Administrator manual device block"
    device_name: str | None = None


@admin_router.post(
    "/blocked-devices",
    summary="Block a device at the hardware fingerprint level",
)
def create_blocked_device(
    payload: BlockDevicePayload,
    admin: dict[str, Any] = Depends(require_manage_users),
) -> dict[str, Any]:
    """Permanently blocks a device by its hardware fingerprint. Preserves employee email accounts."""
    admin_email = admin.get("sub", "admin")
    try:
        entry = block_device(
            fingerprint=payload.fingerprint,
            reason=payload.reason,
            actor=admin_email,
            device_name=payload.device_name,
        )
        return {
            "success": True,
            "message": f"Device '{payload.fingerprint}' has been permanently blocked.",
            "entry": entry,
        }
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))


@admin_router.delete(
    "/blocked-entities/{ban_id}",
    summary="Unblock a machine or IP address",
)
@admin_router.delete(
    "/blocked-devices/{ban_id}",
    summary="Unblock a device",
)
def delete_blocked_entity(
    ban_id: str,
    admin: dict[str, Any] = Depends(require_manage_users),
) -> dict[str, Any]:
    """Removes a permanent block from a previously banned machine or device."""
    admin_email = admin.get("sub", "admin")
    try:
        entry = unblock_entity(ban_id=ban_id, unblocked_by=admin_email)
        return {
            "success": True,
            "message": f"Unblocked {entry.get('fingerprint') or entry.get('ip')}.",
            "entry": entry,
        }
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Ban record '{ban_id}' not found.")
