from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def create_test_app(settings, orchestrator):
    """Inject mock identities explicitly for legacy tests of non-auth APIs."""
    from app.auth import CurrentUser
    from app.domain import UserRole
    from app.main import create_app

    def identity(request):
        return CurrentUser(
            request.headers.get("X-User-Id", "test-admin"),
            request.headers.get("X-User-Name", "Test Admin"),
            UserRole(request.headers.get("X-User-Role", "ADMIN")),
            development_context=True,
        )

    return create_app(settings, orchestrator,
                      test_identity=None if settings.app_env == "production" else identity)
