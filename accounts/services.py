"""Service helpers for accounts."""
import math
import time

from django.contrib.auth.password_validation import validate_password
from django.db import OperationalError, connection, transaction

from accounts.models import User
from audit.context import Actor, audited

# Fixed 64-bit signed bigint advisory-lock key for RoadSync admin creation/recovery.
ADMIN_ADVISORY_LOCK_KEY = 726384910274819203
ADMIN_LOCK_TIMEOUT_SQL = "5s"
ADMIN_LOCK_TIMEOUT_SECONDS = 5.0


class BootstrapAdminError(Exception):
    """Raised when bootstrap_admin cannot proceed safely."""


class RecoverAdminError(Exception):
    """Raised when recover_admin cannot proceed safely."""


def acquire_admin_advisory_lock(
    *, timeout_seconds: float | None = None
) -> None:
    """Acquire the shared PostgreSQL transaction-level advisory lock.

    Sets `SET LOCAL lock_timeout = '5s'` and acquires `pg_try_advisory_xact_lock`
    with a fixed bigint key inside the current transaction. Rejects unsupported
    database vendors explicitly.
    """
    effective_timeout = (
        ADMIN_LOCK_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
    )
    if (
        isinstance(effective_timeout, bool)
        or not isinstance(effective_timeout, (int, float))
        or not math.isfinite(effective_timeout)
        or effective_timeout < 0
    ):
        raise ValueError(
            "timeout_seconds must be a finite non-negative number."
        )

    if connection.vendor != "postgresql":
        raise RuntimeError(
            f"Unsupported database vendor for admin advisory lock: {connection.vendor}"
        )
    if not connection.in_atomic_block:
        raise RuntimeError(
            "acquire_admin_advisory_lock() must be called inside transaction.atomic()."
        )

    deadline = time.monotonic() + effective_timeout
    with connection.cursor() as cursor:
        cursor.execute(f"SET LOCAL lock_timeout = '{ADMIN_LOCK_TIMEOUT_SQL}'")
        while True:
            cursor.execute(
                "SELECT pg_try_advisory_xact_lock(%s)", [ADMIN_ADVISORY_LOCK_KEY]
            )
            if cursor.fetchone()[0]:
                return
            if time.monotonic() >= deadline:
                raise OperationalError(
                    "Timed out waiting for the RoadSync admin advisory lock."
                )
            time.sleep(0.05)


def bootstrap_admin_user(username: str, password: str) -> tuple[User, bool]:
    """Create the initial ADMIN user idempotently inside a locked transaction.

    Returns (user, created). If any ADMIN already exists (active or inactive),
    returns (existing, False) without modifying passwords or creating a duplicate.
    """
    clean_username = (username or "").strip()
    if not clean_username:
        raise BootstrapAdminError("Admin username must not be empty.")

    with transaction.atomic():
        acquire_admin_advisory_lock()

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

        with audited(Actor.system("bootstrap_admin")):
            admin = User.objects.create_admin(
                username=clean_username,
                password=password,
            )
        return admin, True


def recover_admin_user(username: str, password: str) -> User:
    """Create a new active ADMIN user only when no active ADMIN exists.

    Preserves existing inactive ADMIN accounts. Serialized with the shared
    PostgreSQL advisory lock.
    """
    clean_username = (username or "").strip()
    if not clean_username:
        raise RecoverAdminError("Admin username must not be empty.")

    with transaction.atomic():
        acquire_admin_advisory_lock()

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

        with audited(Actor.system("recover_admin")):
            return User.objects.create_admin(
                username=clean_username,
                password=password,
            )
