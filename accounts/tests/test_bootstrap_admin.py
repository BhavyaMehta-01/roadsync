"""Tests for the bootstrap_admin management command."""
import os
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from accounts.models import User
from accounts.services import BootstrapAdminError, bootstrap_admin_user
from accounts.tests.factories import make_admin, make_citizen


class BootstrapAdminCommandTest(TestCase):
    def test_bootstrap_admin_idempotent_creation(self) -> None:
        out1 = StringIO()
        with patch.dict(
            os.environ,
            {
                "ROADSYNC_BOOTSTRAP_ADMIN_USERNAME": "sys_admin",
                "ROADSYNC_BOOTSTRAP_ADMIN_PASSWORD": "VeryStrong!Password99",
            },
        ):
            call_command("bootstrap_admin", stdout=out1)

        admin = User.objects.get(username="sys_admin")
        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertFalse(admin.is_staff)
        self.assertFalse(admin.is_superuser)
        self.assertTrue(admin.check_password("VeryStrong!Password99"))

        # Second invocation makes no changes and does not overwrite password
        out2 = StringIO()
        with patch.dict(
            os.environ,
            {
                "ROADSYNC_BOOTSTRAP_ADMIN_USERNAME": "other_admin",
                "ROADSYNC_BOOTSTRAP_ADMIN_PASSWORD": "Different!Password99",
            },
        ):
            call_command("bootstrap_admin", stdout=out2)

        self.assertEqual(User.objects.filter(role=User.Role.ADMIN).count(), 1)
        admin.refresh_from_db()
        self.assertTrue(admin.check_password("VeryStrong!Password99"))
        self.assertIn("already exists", out2.getvalue())

    def test_bootstrap_admin_rejects_existing_non_admin_username(self) -> None:
        make_citizen(username="taken_name")
        with patch.dict(
            os.environ,
            {
                "ROADSYNC_BOOTSTRAP_ADMIN_USERNAME": "taken_name",
                "ROADSYNC_BOOTSTRAP_ADMIN_PASSWORD": "VeryStrong!Password99",
            },
        ):
            with self.assertRaises(CommandError):
                call_command("bootstrap_admin")

    def test_bootstrap_admin_validates_password(self) -> None:
        with patch.dict(
            os.environ,
            {
                "ROADSYNC_BOOTSTRAP_ADMIN_USERNAME": "sys_admin_weak",
                "ROADSYNC_BOOTSTRAP_ADMIN_PASSWORD": "123",
            },
        ):
            with self.assertRaises(CommandError):
                call_command("bootstrap_admin")

    def test_bootstrap_admin_user_service_idempotent_and_rejects_non_admin(self) -> None:
        existing_admin = make_admin(username="first_admin", password="Original!Password1")
        returned, created = bootstrap_admin_user("second_admin", "New!Password2")
        self.assertFalse(created)
        self.assertEqual(returned, existing_admin)
        existing_admin.refresh_from_db()
        self.assertTrue(existing_admin.check_password("Original!Password1"))

    def test_bootstrap_admin_user_service_rejects_existing_non_admin(self) -> None:
        make_citizen(username="existing_cit")
        with self.assertRaises(BootstrapAdminError):
            bootstrap_admin_user("existing_cit", "VeryStrong!Password99")
