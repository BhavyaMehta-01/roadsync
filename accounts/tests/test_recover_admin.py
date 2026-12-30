"""Tests for the recover_admin management command and service."""
import os
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase

from accounts.models import User
from accounts.services import RecoverAdminError, recover_admin_user
from accounts.tests.factories import make_admin, make_citizen


class RecoverAdminCommandTest(TestCase):
    def test_recovery_succeeds_when_only_inactive_admin_exists_and_preserves_it(self) -> None:
        inactive_admin = make_admin(
            username="old_admin",
            password="OldStrong!Password1",
            is_active=False,
        )
        out = StringIO()
        with patch.dict(
            os.environ,
            {
                "ROADSYNC_RECOVER_ADMIN_USERNAME": "recovered_admin",
                "ROADSYNC_RECOVER_ADMIN_PASSWORD": "NewStrong!Password99",
            },
        ):
            call_command("recover_admin", stdout=out)

        recovered = User.objects.get(username="recovered_admin")
        self.assertEqual(recovered.role, User.Role.ADMIN)
        self.assertTrue(recovered.is_active)
        self.assertFalse(recovered.is_staff)
        self.assertFalse(recovered.is_superuser)
        self.assertTrue(recovered.check_password("NewStrong!Password99"))

        inactive_admin.refresh_from_db()
        self.assertFalse(inactive_admin.is_active)
        self.assertTrue(inactive_admin.check_password("OldStrong!Password1"))

    def test_recovery_refused_when_active_admin_exists(self) -> None:
        make_admin(username="active_admin", is_active=True)
        with patch.dict(
            os.environ,
            {
                "ROADSYNC_RECOVER_ADMIN_USERNAME": "second_admin",
                "ROADSYNC_RECOVER_ADMIN_PASSWORD": "NewStrong!Password99",
            },
        ):
            with self.assertRaises(CommandError) as ctx:
                call_command("recover_admin")
        self.assertIn("active ADMIN", str(ctx.exception))
        self.assertFalse(User.objects.filter(username="second_admin").exists())

    def test_recovery_validates_password_and_rejects_existing_username(self) -> None:
        make_citizen(username="taken_user")
        with self.assertRaises(RecoverAdminError):
            recover_admin_user("taken_user", "NewStrong!Password99")

        with patch.dict(
            os.environ,
            {
                "ROADSYNC_RECOVER_ADMIN_USERNAME": "weak_admin",
                "ROADSYNC_RECOVER_ADMIN_PASSWORD": "123",
            },
        ):
            with self.assertRaises(CommandError):
                call_command("recover_admin")

    def test_recovery_does_not_accept_password_cli_argument(self) -> None:
        with self.assertRaises(CommandError):
            call_command("recover_admin", "--username=x", "--password=y")

    def test_recovery_sequential_second_attempt_refused_with_advisory_lock(self) -> None:
        with patch.object(connection, "cursor", wraps=connection.cursor) as spy_cursor:
            first = recover_admin_user("first_rec", "NewStrong!Password99")
            self.assertTrue(first.is_active)
            self.assertTrue(spy_cursor.called)

        with self.assertRaises(RecoverAdminError):
            recover_admin_user("second_rec", "NewStrong!Password99")
