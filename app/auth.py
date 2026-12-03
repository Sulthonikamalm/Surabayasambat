"""Staff identity and access checks for the internal FastAPI application."""

from dataclasses import dataclass
from hashlib import sha256
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.database import session as database
from app.database.models import StaffAccount, StaffSession, utcnow
from app.domain import UserRole

COOKIE = "surabayasambat_session"
SESSION_SECONDS = 8 * 60 * 60


@dataclass(frozen=True)
class CurrentUser:
    id: str
    name: str
    role: UserRole
    development_context: bool = False
    must_change_password: bool = False


def token_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def session_user(token: str | None) -> CurrentUser | None:
    if not token or len(token) > 128:
        return None
    with database.SessionLocal() as db:
        account = db.scalar(
            select(StaffAccount).join(StaffSession, StaffSession.account_id == StaffAccount.id).where(
                StaffSession.token_hash == token_digest(token),
                StaffSession.expires_at > utcnow(),
                StaffAccount.active.is_(True),
            )
        )
        if account:
            return CurrentUser(account.id, account.name, UserRole(account.role),
                               must_change_password=account.must_change_password)
    return None


def get_current_user(request: Request) -> CurrentUser:
    user = getattr(request.state, "staff_user", None)
    if user is None:
        raise HTTPException(401, "Silakan masuk terlebih dahulu.")
    return user


def require_roles(*roles: UserRole):
    def dependency(request: Request) -> CurrentUser:
        user = get_current_user(request)
        if user.role not in roles:
            raise HTTPException(403, "Akses tidak diizinkan.")
        return user
    return dependency


def validate_origin(origin: str) -> str:
    url = urlsplit(origin)
    if (not url.hostname or url.username or url.password or url.path or url.query or url.fragment
            or url.scheme not in {"http", "https"}
            or (url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"})):
        raise ValueError("AUTH_ORIGIN harus berupa origin HTTPS, atau HTTP loopback untuk penggunaan lokal.")
    return origin


def install_access_boundary(application, origin: str, test_identity=None):
    auth_paths = {"/api/auth/me", "/api/auth/logout", "/api/auth/change-password"}
    public_paths = {"/api/health", "/api/auth/login"}
    page_paths = {"/dashboard", "/login", "/account", "/tugas-saya", "/penugasan"}

    @application.middleware("http")
    async def access(request, call_next):
        path = request.url.path.rstrip("/")
        if not path.startswith("/api/") and path not in page_paths:
            return await call_next(request)

        if path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}:
            if test_identity is None and request.headers.get("origin") != origin:
                return JSONResponse({"detail": "Origin permintaan tidak diizinkan."}, status_code=403)
        if path in public_paths:
            return await call_next(request)
        if request.method in {"GET", "HEAD", "OPTIONS"} and (
            path == "/api/public/track" or path.startswith("/api/public/track/")
        ):
            return await call_next(request)

        user = (test_identity(request) if test_identity is not None
                else await run_in_threadpool(session_user, request.cookies.get(COOKIE)))
        request.state.staff_user = user
        if path in page_paths:
            return await call_next(request)
        if user is None:
            return JSONResponse({"detail": "Silakan masuk terlebih dahulu."}, status_code=401)
        if path not in auth_paths and not user.development_context:
            if user.must_change_password:
                return JSONResponse({"detail": "Ganti kata sandi terlebih dahulu."}, status_code=403)
            field_path = path == "/api/field-tasks" or path.startswith("/api/field-tasks/")
            assignment_path = path.split("/")
            staff_assignment = (request.method == "GET" and path.startswith("/api/assignments/")
                                or request.method == "POST" and len(assignment_path) == 5
                                and assignment_path[1:3] == ["api", "assignments"] and assignment_path[-1] in {"updates", "reports"})
            operator_path = path.startswith("/api/case-matching/") or (
                request.method == "GET" and (
                    path == "/api/analytics/dashboard" or path.startswith("/api/analytics/problems/")
                )
            )
            allowed = (user.role == UserRole.ADMIN or
                       (user.role == UserRole.FIELD_OFFICER and (field_path or staff_assignment)) or
                       (user.role == UserRole.OPERATOR and operator_path))
            if not allowed:
                return JSONResponse({"detail": "Akses tidak diizinkan."}, status_code=403)

        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response
