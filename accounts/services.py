"""Service helpers for accounts."""
from django.contrib.auth.password_validation import validate_password
from django.db import transaction

from accounts.models import User


class BootstrapAdminError(Exception):
    """Raised when bootstrap_admin cannot proceed safely."""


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

        admin = User.objects.create_admin(
            username=clean_username,
            password=password,
        )
        return admin, True
