"""Management command to recover ADMIN access when no active ADMIN exists."""
import getpass
import os

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError

from accounts.models import User
from accounts.services import RecoverAdminError, recover_admin_user


class Command(BaseCommand):
    help = "Create a new active ADMIN user only when no active ADMIN exists."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--username",
            dest="username",
            default=None,
            help="Username for the recovery ADMIN user (or set ROADSYNC_RECOVER_ADMIN_USERNAME).",
        )

    def handle(self, *args, **options) -> None:
        if User.objects.filter(role=User.Role.ADMIN, is_active=True).exists():
            raise CommandError(
                "An active ADMIN user already exists; recovery is refused."
            )

        username = options.get("username") or os.environ.get(
            "ROADSYNC_RECOVER_ADMIN_USERNAME", ""
        )
        username = username.strip()
        if not username:
            raise CommandError(
                "Provide --username or set ROADSYNC_RECOVER_ADMIN_USERNAME."
            )

        password = os.environ.get("ROADSYNC_RECOVER_ADMIN_PASSWORD", "")
        if not password:
            pw1 = getpass.getpass("Password: ")
            pw2 = getpass.getpass("Password (again): ")
            if pw1 != pw2:
                raise CommandError("Passwords do not match.")
            password = pw1

        try:
            admin = recover_admin_user(username=username, password=password)
        except OperationalError as exc:
            raise CommandError(
                f"Could not acquire database lock for recover_admin: {exc}"
            ) from exc
        except (RecoverAdminError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.SUCCESS(f"Created recovery ADMIN user '{admin.username}'.")
        )
