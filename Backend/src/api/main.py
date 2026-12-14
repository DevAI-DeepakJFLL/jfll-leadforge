import asyncio
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import BackgroundTasks, FastAPI, Header
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

import src.api.auth as auth_module
from src.api.access_control import (
    ROOT_ADMIN_EMAILS,
    Permission,
    block_entity,
    is_email_active,
    is_ip_or_fingerprint_blocked,
)
from src.api.admin_routes import admin_router
from src.api.approach_models import EntityApproachHistory
from src.api.approach_routes import (
    ApproachLogDirectRequest,
    approach_router,
    post_direct_approach_log,
)
from src.api.auth import router as auth_router
from src.api.config import settings
from src.api.helpers import get_client_ip, require_permission
from src.api.lead_tracker_routes import lead_tracker_router
from src.api.logger import CloudWatchLoggingMiddleware, logger
from src.api.models import HealthResponse
from src.api.report_routes import router as report_router
from src.api.routes import router as leads_router
from src.api.tier_routes import tier_router

is_production = settings.env == "production"

app = FastAPI(
    title="Customer Lead Master Service",
    description="Production-grade REST API querying ZSTD compressed Parquet over S3 / Floci emulator using DuckDB",
    version="1.0.0",
    docs_url=None if is_production else "/docs",
    redoc_url=None if is_production else "/redoc",
    openapi_url=None if is_production else "/openapi.json",
)


class AntiBotMiddleware(BaseHTTPMiddleware):
    """Enforces permanent rejection of blocked machines and auto-bans detected headless browsers."""
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if (
            request.method != "OPTIONS"
            and not path.endswith("/health")
            and not path.endswith("/device-status")
        ):
            ip = get_client_ip(request)
            fingerprint = request.headers.get("x-device-fingerprint")

            # Root Administrator bypass: require valid token, active account, and active session
            auth_header = request.headers.get("authorization")
            is_root = False
            if auth_header and auth_header.startswith("Bearer "):
                try:
                    token = auth_header.split("Bearer ", 1)[1].strip()
                    if getattr(request.state, "verified_token", None) == token:
                        payload = getattr(request.state, "verified_user", None)
                    else:
                        payload = auth_module.verify_token(token)
                        request.state.verified_user = payload
                        request.state.verified_token = token
                    if payload:
                        user_email = payload.get("sub", "").strip().lower()
                        if (
                            user_email in ROOT_ADMIN_EMAILS
                            and await asyncio.to_thread(is_email_active, user_email)
                            and await asyncio.to_thread(auth_module.check_session_active, payload, fingerprint)
                        ):
                            is_root = True
                except Exception as err:
                    logger.debug("Non-critical token inspection notice: %s", err)

            if not is_root:
                # 1. Immediate check: Is this device permanently banned?
                if await asyncio.to_thread(is_ip_or_fingerprint_blocked, ip, fingerprint):
                    return JSONResponse(
                        status_code=403,
                        content={
                            "detail": "DEVICE_BLOCKED: This device has been permanently restricted from accessing the platform.",
                            "code": "PERMANENT_DEVICE_BAN",
                        },
                    )

                # 2. Check for automated headless signature
                ua = request.headers.get("user-agent")
                if auth_module.is_headless_user_agent(ua):
                    # Auto-ban this IP and device fingerprint permanently
                    is_internal_test = (
                        request.client
                        and request.client.host == "testclient"
                        and not request.headers.get("x-forwarded-for")
                    )
                    if ip and ip != "unknown" and ip != "127.0.0.1" and not is_internal_test:
                        try:
                            await asyncio.to_thread(
                                block_entity,
                                ip=ip,
                                fingerprint=fingerprint if fingerprint and fingerprint not in ("unknown", "fp_fallback") else None,
                                reason=f"Automated headless bot detected: {ua}",
                                user_agent=ua,
                                actor="AntiBotMiddleware",
                            )
                        except Exception as err:
                            logger.warning("Could not auto-ban entity: %s", err)

                    return JSONResponse(
                        status_code=403,
                        content={
                            "detail": "AUTOMATED_AGENT_BLOCKED: Automated headless browser access is prohibited.",
                            "code": "AUTOMATED_AGENT_BLOCKED",
                        },
                    )
        return await call_next(request)


class RateLimitingMiddleware(BaseHTTPMiddleware):
    """Protects authentication endpoints from brute-force password/email spray attacks."""
    def __init__(self, app, max_requests: int = 20, window_seconds: int = 60):
        super().__init__(app)
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.requests: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _get_deque(self, ip: str) -> deque[float]:
        bucket = self.requests[ip]
        if not isinstance(bucket, deque):
            bucket = deque(bucket)
            self.requests[ip] = bucket
        return bucket

    def prune_expired(self, now: float | None = None) -> None:
        """Removes expired timestamps and deletes IP keys with no remaining active requests."""
        if now is None:
            now = time.time()
        cutoff = now - self.window_seconds
        expired_keys = []
        for ip in list(self.requests.keys()):
            dq = self._get_deque(ip)
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                expired_keys.append(ip)
        for ip in expired_keys:
            self.requests.pop(ip, None)

    def _is_rate_limited_redis(self, ip: str, now: float) -> bool | None:
        try:
            from src.api.session_store import _get_redis_client

            client = _get_redis_client()
            if client is None:
                return None
            bucket = int(now // self.window_seconds)
            key = f"rl:{ip}:{bucket}"
            count = client.incr(key)
            if count == 1:
                client.expire(key, self.window_seconds)
            return count > self.max_requests
        except Exception as err:
            logger.debug("Redis rate-limit fallback to local deque: %s", err)
            return None

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method != "OPTIONS" and path.startswith(
            (
                "/api/v1/auth/login",
                "/api/v1/auth/set-password",
                "/api/v1/auth/access-request",
                "/api/v1/auth/report-bot",
                "/api/v1/reports/enrich-web",
                "/api/v1/reports/generate",
            )
        ):
            ip = get_client_ip(request)
            # Skip throttling only for genuine internal TestClient instances
            is_internal_test = (
                request.client
                and request.client.host == "testclient"
                and not request.headers.get("x-forwarded-for")
            )
            if not is_internal_test:
                now = time.time()
                redis_limited = self._is_rate_limited_redis(ip, now)
                if redis_limited is True:
                    return JSONResponse(
                        status_code=429,
                        content={
                            "detail": "RATE_LIMIT_EXCEEDED: Too many authentication attempts. Please wait a minute before retrying.",
                            "code": "RATE_LIMIT_EXCEEDED",
                        },
                        headers={"Retry-After": str(self.window_seconds)},
                    )
                if redis_limited is None:
                    with self._lock:
                        if len(self.requests) > 500:
                            self.prune_expired(now)

                        dq = self._get_deque(ip)
                        cutoff = now - self.window_seconds
                        while dq and dq[0] <= cutoff:
                            dq.popleft()
                        if len(dq) >= self.max_requests:
                            return JSONResponse(
                                status_code=429,
                                content={
                                    "detail": "RATE_LIMIT_EXCEEDED: Too many authentication attempts. Please wait a minute before retrying.",
                                    "code": "RATE_LIMIT_EXCEEDED",
                                },
                                headers={"Retry-After": str(self.window_seconds)},
                            )
                        dq.append(now)

        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Enforces enterprise defense-in-depth security headers across all API responses."""
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        if is_production or not request.url.path.startswith(("/docs", "/redoc")):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'",
            )
        forwarded_proto = (request.headers.get("x-forwarded-proto") or "").strip().lower()
        if is_production or request.url.scheme == "https" or forwarded_proto == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


app.add_middleware(RateLimitingMiddleware)
app.add_middleware(AntiBotMiddleware)
# Added AFTER AntiBot/RateLimiting (FastAPI LIFO) so 403/429 responses also get security headers
app.add_middleware(SecurityHeadersMiddleware)

# CloudWatch & CloudFront Structured Request Telemetry Middleware
app.add_middleware(CloudWatchLoggingMiddleware)

# CORS configuration - strict origin allowlist with CloudFront and local development support
def get_allowed_origins() -> list[str]:
    configured = os.getenv("CORS_ALLOWED_ORIGINS", "")
    if configured:
        origins = [origin.strip() for origin in configured.split(",") if origin.strip() and origin.strip() != "*"]
        if origins:
            return origins
        logger.warning("Security: Wildcard '*' in CORS_ALLOWED_ORIGINS rejected with allow_credentials=True; using safe defaults")
    if is_production:
        return ["https://d3c4bsffw7tf7s.cloudfront.net"]
    return [
        "https://d3c4bsffw7tf7s.cloudfront.net",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4566",
        "http://localhost:8000",
    ]

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "Origin",
        "User-Agent",
        "X-Request-ID",
        "X-Amzn-Trace-Id",
        "X-Device-Fingerprint",
    ],
)

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(leads_router)
app.include_router(tier_router)
app.include_router(approach_router)
app.include_router(report_router)
app.include_router(lead_tracker_router)


@app.post("/api/v1/approaches/log", response_model=EntityApproachHistory, tags=["Sales Approach Logs"])
def api_v1_approaches_log(
    payload: ApproachLogDirectRequest,
    background_tasks: BackgroundTasks = None,
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
) -> EntityApproachHistory:
    """Canonical alias for direct approach logging."""
    return post_direct_approach_log(
        payload,
        authorization=authorization,
        x_device_fingerprint=x_device_fingerprint,
        background_tasks=background_tasks,
    )


@app.post("/api/leads/export", tags=["Leads Export"])
@app.get("/api/leads/export", tags=["Leads Export"])
def api_leads_export_alias(
    authorization: str | None = Header(None),
    x_device_fingerprint: str | None = Header(None, alias="X-Device-Fingerprint"),
):
    """Frontend-compatible CSV leads export alias guarded by ADMIN_PORTAL permission."""
    require_permission(Permission.ADMIN_PORTAL)(authorization, x_device_fingerprint=x_device_fingerprint)
    return Response(
        content="id,customer_name,customer_group,credit_status,status\n",
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="leads_export.csv"'},
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    import uuid

    incident_id = str(uuid.uuid4())[:8]
    logger.error(f"[Incident {incident_id}] Unhandled error on {request.method} {request.url.path}: {exc}", exc_info=True)
    origin = (request.headers.get("origin") or "").strip()
    headers: dict[str, str] = {}
    if origin and origin != "*" and origin in get_allowed_origins():
        headers = {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Vary": "Origin",
        }

    detail = "Internal server error" if is_production else str(exc)
    return JSONResponse(
        status_code=500,
        content={"detail": detail, "incident_id": incident_id},
        headers=headers,
    )


@app.get("/health", response_model=HealthResponse, tags=["Health"])
@app.get("/api/v1/health", response_model=HealthResponse, tags=["Health"])
def health_check():
    """Service health, DSQL connectivity, and storage connectivity probe."""
    from src.api.dsql_client import execute_dsql_query, get_dsql_endpoint, is_dsql_enabled

    ep = get_dsql_endpoint()
    dsql_info = f"configured ({ep})" if is_dsql_enabled() else "disabled (local sqlite)"

    if is_dsql_enabled():
        try:
            execute_dsql_query("SELECT 1", fetch_all=False)
            dsql_info = f"connected ({ep})"
        except Exception as err:
            logger.warning("DSQL health probe failed: %s", err)
            dsql_info = "configured (connection unavailable)"

    logger.info("Health check probe invoked. DSQL status: %s", dsql_info)

    return {
        "status": "healthy",
        "backend": "Floci AWS Emulator" if settings.env == "local" else "AWS S3 Production",
        "floci_endpoint": f"http://{settings.floci_endpoint}",
        "s3_target": settings.s3_uri,
        "dsql_status": dsql_info,
    }


# AWS Lambda Handler using Mangum ASGI Adapter
try:
    from mangum import Mangum
    handler = Mangum(app, lifespan="off")
except ImportError:
    handler = None


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("src.api.main:app", host=settings.api_host, port=settings.api_port, reload=False)

