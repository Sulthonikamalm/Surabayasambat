"""Small user-context boundary.

Development and tests may use explicit headers. Production deliberately refuses
this shim so a real identity provider must be integrated before deployment.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, Header, HTTPException, status

from app.config import Settings, get_settings
from app.domain import UserRole


@dataclass(frozen=True)
class CurrentUser:
    id: str
    name: str
    role: UserRole
    development_context: bool = False


def get_current_user(
    settings: Settings = Depends(get_settings),
    user_id: str | None = Header(default=None, alias="X-User-Id"),
    user_name: str | None = Header(default=None, alias="X-User-Name"),
    user_role: str | None = Header(default=None, alias="X-User-Role"),
) -> CurrentUser:
    if settings.app_env.lower() not in {"development", "test"}:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication integration is required outside development",
        )
    try:
        role = UserRole((user_role or UserRole.OPERATOR).upper())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Unknown development user role") from exc
    resolved_id = (user_id or "dev-operator").strip()
    resolved_name = (user_name or "Operator Development").strip()
    if not resolved_id or not resolved_name:
        raise HTTPException(status_code=400, detail="Development user context is incomplete")
    return CurrentUser(resolved_id, resolved_name, role, development_context=True)


def require_roles(*roles: UserRole) -> Callable:
    allowed = set(roles)

    def dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Role is not allowed for this action")
        return user

    return dependency
