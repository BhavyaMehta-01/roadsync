"""Management command to idempotently create the initial RoadSync ADMIN."""
import getpass
import os

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError

from accounts.models import User
from accounts.services import BootstrapAdminError, bootstrap_admin_user


class Command(BaseCommand):
    help = "Idempotently create the initial RoadSync ADMIN user."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--username",
            dest="username",
            default=None,
            help="Username for the initial ADMIN user (or set ROADSYNC_BOOTSTRAP_ADMIN_USERNAME).",
        )

    def handle(self, *args, **options) -> None:
        if User.objects.filter(role=User.Role.ADMIN).exists():
            self.stdout.write("An ADMIN user already exists; no changes made.")
            return

        username = options.get("username") or os.environ.get(
            "ROADSYNC_BOOTSTRAP_ADMIN_USERNAME", ""
        )
        username = username.strip()
        if not username:
            raise CommandError(
                "Provide --username or set ROADSYNC_BOOTSTRAP_ADMIN_USERNAME."
            )

        password = os.environ.get("ROADSYNC_BOOTSTRAP_ADMIN_PASSWORD", "")
        if not password:
            pw1 = getpass.getpass("Password: ")
            pw2 = getpass.getpass("Password (again): ")
            if pw1 != pw2:
                raise CommandError("Passwords do not match.")
            password = pw1

        try:
            admin, created = bootstrap_admin_user(username=username, password=password)
        except OperationalError as exc:
            raise CommandError(
                f"Could not acquire database lock for bootstrap_admin: {exc}"
            ) from exc
        except (BootstrapAdminError, ValidationError) as exc:
            raise CommandError(str(exc)) from exc

        if created:
            self.stdout.write(
                self.style.SUCCESS(f"Created initial ADMIN user '{admin.username}'.")
            )
        else:
            self.stdout.write("An ADMIN user already exists; no changes made.")
