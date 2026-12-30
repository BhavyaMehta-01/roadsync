"""Service helpers for accounts."""
from django.contrib.auth.password_validation import validate_password
from django.db import connection, transaction

from accounts.models import User
from audit.context import ACTOR_BOOTSTRAP_ADMIN, ACTOR_RECOVER_ADMIN, audit_actor


class BootstrapAdminError(Exception):
    """Raised when bootstrap_admin cannot proceed safely."""


class RecoverAdminError(Exception):
    """Raised when recover_admin cannot proceed safely."""


def bootstrap_admin_user(username: str, password: str) -> tuple[User, bool]:
    """Create the initial ADMIN user idempotently inside a transaction.

    Returns (user, created). If any ADMIN already exists, returns (existing, False)
    without modifying passwords or creating a duplicate admin.
    """
    clean_username = (username or "").strip()
    if not clean_username:
        raise BootstrapAdminError("Admin username must not be empty.")

    with transaction.atomic():
        existing_admin = User.objects.filter(role=User.Role.ADMIN).first()
        if existing_admin is not None:
            return existing_admin, False

        if User.objects.filter(username__iexact=clean_username).exists():
            raise BootstrapAdminError(
                f"Username '{clean_username}' already belongs to a non-ADMIN user."
            )

        if not password:
            raise BootstrapAdminError("Admin password must not be empty.")

        candidate = User(username=clean_username, role=User.Role.ADMIN)
        validate_password(password, user=candidate)

        with audit_actor(ACTOR_BOOTSTRAP_ADMIN):
            admin = User.objects.create_admin(
                username=clean_username,
                password=password,
            )
        return admin, True


def recover_admin_user(username: str, password: str) -> User:
    """Create a new active ADMIN user only when no active ADMIN exists.

    Preserves existing inactive ADMIN accounts. Uses a PostgreSQL transaction-level
    advisory lock to serialize concurrent recovery attempts.
    """
    clean_username = (username or "").strip()
    if not clean_username:
        raise RecoverAdminError("Admin username must not be empty.")

    with transaction.atomic():
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext('roadsync_recover_admin'))"
                )

        if User.objects.filter(role=User.Role.ADMIN, is_active=True).exists():
            raise RecoverAdminError(
                "An active ADMIN user already exists; recovery is refused."
            )

        if User.objects.filter(username__iexact=clean_username).exists():
            raise RecoverAdminError(
                f"Username '{clean_username}' already exists."
            )

        if not password:
            raise RecoverAdminError("Admin password must not be empty.")

        candidate = User(username=clean_username, role=User.Role.ADMIN)
        validate_password(password, user=candidate)

        with audit_actor(ACTOR_RECOVER_ADMIN):
            return User.objects.create_admin(
                username=clean_username,
                password=password,
            )
