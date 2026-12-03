"""Account administration and password-based staff sessions."""

from datetime import timedelta
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import COOKIE, SESSION_SECONDS, CurrentUser, get_current_user, require_roles, token_digest
from app.config import Settings, get_settings
from app.database.models import StaffAccount, StaffSession, utcnow
from app.database.session import get_db
from app.domain import UserRole

router = APIRouter(prefix="/api/auth")
admin = APIRouter(prefix="/api/admin/users")
admin_user = Depends(require_roles(UserRole.ADMIN))
passwords = PasswordHasher()
dummy_hash = passwords.hash(token_urlsafe(24))
Username = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        min_length=3,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*(?:@[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*\.[A-Za-z]{2,})?$",
    ),
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Password = Annotated[str, Field(min_length=12, max_length=128)]


class Login(BaseModel):
    username: Username
    password: Annotated[str, Field(min_length=1, max_length=128)]


class PasswordChange(BaseModel):
    current_password: Annotated[str, Field(min_length=1, max_length=128)]
    new_password: Password


class AccountCreate(BaseModel):
    username: Username
    name: Name
    role: Literal["FIELD_OFFICER", "OPERATOR"] = "FIELD_OFFICER"


class AccountStatus(BaseModel):
    active: bool


class LoginLimits:
    """Bound password hashing per address and per account for one app worker."""

    def __init__(self):
        self.attempts = {}
        self.lock = Lock()

    def take(self, address: str, username: str) -> None:
        now = monotonic()
        keys = (("address", address, 20), ("account", username, 5))
        with self.lock:
            for key in list(self.attempts):
                if self.attempts[key][1] <= now:
                    del self.attempts[key]
            if any(self.attempts.get((scope, value), (0, 0))[0] >= cap for scope, value, cap in keys):
                raise HTTPException(429, "Terlalu banyak percobaan. Coba lagi dalam 15 menit.")
            for scope, value, _ in keys:
                key = (scope, value)
                count, expires = self.attempts.get(key, (0, now + 900))
                self.attempts[key] = (count + 1, expires)

    def success(self, username: str) -> None:
        with self.lock:
            self.attempts.pop(("account", username), None)


def verify(encoded: str, password: str) -> bool:
    try:
        return passwords.verify(encoded, password)
    except VerificationError:
        return False


def account_public(account: StaffAccount) -> dict:
    return {key: getattr(account, key) for key in ("id", "username", "name", "role", "active", "must_change_password")}


def new_account(payload: AccountCreate, password: str, role: UserRole, *, temporary: bool) -> StaffAccount:
    return StaffAccount(id=str(uuid4()), username=payload.username, name=payload.name, role=role,
                        password_hash=passwords.hash(password), active=True, must_change_password=temporary)


def start_session(db: Session, account: StaffAccount, response: Response, settings: Settings) -> None:
    token = token_urlsafe(32)
    now = utcnow()
    db.execute(delete(StaffSession).where(StaffSession.expires_at <= now))
    db.add(StaffSession(token_hash=token_digest(token), account_id=account.id,
                        expires_at=now + timedelta(seconds=SESSION_SECONDS)))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=settings.auth_origin.startswith("https:"), samesite="lax")


def revoke_sessions(db: Session, account_id: str) -> None:
    db.execute(delete(StaffSession).where(StaffSession.account_id == account_id))


@router.post("/login")
def login(payload: Login, request: Request, response: Response, db: Session = Depends(get_db),
          settings: Settings = Depends(get_settings)):
    limits = request.app.state.login_limits
    limits.take(request.client.host if request.client else "unknown", payload.username)
    account = db.scalar(select(StaffAccount).where(StaffAccount.username == payload.username))
    valid = verify(account.password_hash if account else dummy_hash, payload.password)
    if not valid or not account or not account.active:
        raise HTTPException(401, "Nama pengguna, email, atau kata sandi salah.")
    # Serialize session issuance with account deactivation and password resets.
    unchanged = db.execute(update(StaffAccount).where(
        StaffAccount.id == account.id, StaffAccount.active.is_(True),
        StaffAccount.password_hash == account.password_hash,
    ).values(active=True))
    if unchanged.rowcount != 1:
        raise HTTPException(401, "Nama pengguna, email, atau kata sandi salah.")
    if request.cookies.get(COOKIE):
        db.execute(delete(StaffSession).where(StaffSession.token_hash == token_digest(request.cookies[COOKIE])))
    start_session(db, account, response, settings)
    limits.success(account.username)
    response.headers["Cache-Control"] = "no-store"
    return account_public(account)


@router.get("/me")
def profile(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    account = db.get(StaffAccount, user.id)
    if account is None or not account.active:
        raise HTTPException(401, "Silakan masuk terlebih dahulu.")
    return account_public(account)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           settings: Settings = Depends(get_settings)):
    token = request.cookies.get(COOKIE)
    if token:
        db.execute(delete(StaffSession).where(StaffSession.token_hash == token_digest(token)))
        db.commit()
    response.delete_cookie(COOKIE, httponly=True, samesite="lax", secure=settings.auth_origin.startswith("https:"))


@router.post("/change-password")
def change_password(payload: PasswordChange, response: Response, user: CurrentUser = Depends(get_current_user),
                    db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    account = db.get(StaffAccount, user.id)
    if not account or not account.active or not verify(account.password_hash, payload.current_password):
        raise HTTPException(400, "Kata sandi saat ini salah.")
    if payload.current_password == payload.new_password:
        raise HTTPException(400, "Gunakan kata sandi baru yang berbeda.")
    modified = db.execute(update(StaffAccount).where(
        StaffAccount.id == account.id, StaffAccount.active.is_(True),
        StaffAccount.password_hash == account.password_hash,
    ).values(password_hash=passwords.hash(payload.new_password), must_change_password=False))
    if modified.rowcount != 1:
        raise HTTPException(409, "Akun berubah. Silakan masuk ulang.")
    revoke_sessions(db, account.id)
    start_session(db, account, response, settings)
    return account_public(account)


def managed_account(db: Session, account_id: str) -> StaffAccount:
    account = db.get(StaffAccount, account_id)
    if not account or account.role not in {UserRole.FIELD_OFFICER, UserRole.OPERATOR}:
        raise HTTPException(404, "Akun petugas tidak ditemukan.")
    return account


@admin.get("", dependencies=[admin_user])
def list_accounts(role: Literal["FIELD_OFFICER", "OPERATOR", "ALL"] = "FIELD_OFFICER", db: Session = Depends(get_db)):
    roles = (UserRole.FIELD_OFFICER, UserRole.OPERATOR) if role == "ALL" else (UserRole(role),)
    return [account_public(row) for row in db.scalars(select(StaffAccount)
            .where(StaffAccount.role.in_(roles)).order_by(StaffAccount.username))]


@admin.post("", status_code=201, dependencies=[admin_user])
def create_account(payload: AccountCreate, db: Session = Depends(get_db)):
    temporary = token_urlsafe(24)
    account = new_account(payload, temporary, UserRole(payload.role), temporary=True)
    db.add(account)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Nama pengguna sudah digunakan.") from exc
    return {"account": account_public(account), "temporary_password": temporary}


@admin.patch("/{account_id}", dependencies=[admin_user])
def set_active(account_id: str, payload: AccountStatus, db: Session = Depends(get_db)):
    account = managed_account(db, account_id)
    account.active = payload.active
    db.flush()
    if not payload.active:
        revoke_sessions(db, account.id)
    db.commit()
    return account_public(account)


@admin.post("/{account_id}/reset-password", dependencies=[admin_user])
def reset_password(account_id: str, db: Session = Depends(get_db)):
    account = managed_account(db, account_id)
    temporary = token_urlsafe(24)
    account.password_hash = passwords.hash(temporary)
    account.must_change_password = True
    db.flush()
    revoke_sessions(db, account.id)
    db.commit()
    return {"account": account_public(account), "temporary_password": temporary}


def install_staff_pages(application, templates_dir: Path) -> None:
    brand_dir = templates_dir.parent / "static" / "brand"

    @application.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return FileResponse(
            brand_dir / "favicon.ico",
            media_type="image/x-icon",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @application.get("/apple-touch-icon.png", include_in_schema=False)
    def apple_touch_icon():
        return FileResponse(
            brand_dir / "apple-touch-icon.png",
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    def _home_for(user) -> str:
        if user.must_change_password:
            return "/account"
        if user.role == UserRole.FIELD_OFFICER:
            return "/tugas-saya"
        if user.role in {UserRole.ADMIN, UserRole.OPERATOR}:
            return "/dashboard"
        return "/account"

    @application.get("/", include_in_schema=False)
    @application.get("/beranda", include_in_schema=False)
    @application.get("/landing", include_in_schema=False)
    def landing_page():
        return FileResponse(templates_dir / "landing.html", headers={"Cache-Control": "no-store"})

    @application.get("/lacak", include_in_schema=False)
    @application.get("/lacak/{tracking_code}", include_in_schema=False)
    def tracking_page(tracking_code: str | None = None):
        return FileResponse(templates_dir / "tracking.html", headers={"Cache-Control": "no-store"})

    @application.get("/dashboard", include_in_schema=False)
    def dashboard_page(request: Request):
        user = request.state.staff_user
        if user is None:
            return RedirectResponse("/login")
        if user.must_change_password:
            return RedirectResponse("/account")
        if user.role == UserRole.FIELD_OFFICER:
            return RedirectResponse("/tugas-saya")
        if user.role not in {UserRole.ADMIN, UserRole.OPERATOR}:
            return RedirectResponse("/account")
        return FileResponse(templates_dir / "index.html", headers={"Cache-Control": "no-store"})

    @application.get("/login", include_in_schema=False)
    @application.get("/account", include_in_schema=False)
    @application.get("/tugas-saya", include_in_schema=False)
    @application.get("/penugasan", include_in_schema=False)
    def account_page(request: Request):
        user = request.state.staff_user
        if request.url.path != "/login" and user is None:
            return RedirectResponse("/login")
        if request.url.path == "/login" and user is not None:
            return RedirectResponse(_home_for(user))
        if request.url.path in {"/tugas-saya", "/penugasan"}:
            if user.must_change_password:
                return RedirectResponse("/account")
            role = UserRole.ADMIN if request.url.path == "/penugasan" else UserRole.FIELD_OFFICER
            if user.role != role:
                return RedirectResponse(_home_for(user))
            if request.url.path == "/penugasan":
                return FileResponse(templates_dir / "index.html", headers={"Cache-Control": "no-store"})
        return FileResponse(templates_dir / "staff.html", headers={"Cache-Control": "no-store"})
