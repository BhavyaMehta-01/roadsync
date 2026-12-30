"""Tests for recover_admin, advisory locking, and real PostgreSQL concurrency."""
import os
import threading
import time
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, close_old_connections, connection, connections, transaction
from django.test import TestCase, TransactionTestCase

from accounts.models import User
from accounts.services import (
    ADMIN_ADVISORY_LOCK_KEY,
    RecoverAdminError,
    acquire_admin_advisory_lock,
    bootstrap_admin_user,
    recover_admin_user,
)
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

    def test_advisory_lock_rejects_unsupported_vendor(self) -> None:
        with patch.object(connection, "vendor", "sqlite"):
            with self.assertRaises(RuntimeError):
                acquire_admin_advisory_lock()

    def test_advisory_lock_rejects_invalid_timeouts(self) -> None:
        for bad in (-0.1, float("nan"), float("inf"), float("-inf"), True, "1"):
            with self.assertRaises(ValueError):
                acquire_admin_advisory_lock(timeout_seconds=bad)  # type: ignore[arg-type]

    def test_advisory_lock_zero_timeout_succeeds_when_free(self) -> None:
        start = time.monotonic()
        with transaction.atomic():
            acquire_admin_advisory_lock(timeout_seconds=0)
        self.assertLess(time.monotonic() - start, 0.5)

    def test_commands_handle_lock_operational_error_cleanly(self) -> None:
        with patch(
            "accounts.services.acquire_admin_advisory_lock",
            side_effect=OperationalError("lock timeout"),
        ):
            with patch.dict(
                os.environ,
                {
                    "ROADSYNC_BOOTSTRAP_ADMIN_USERNAME": "boot_fail",
                    "ROADSYNC_BOOTSTRAP_ADMIN_PASSWORD": "NewStrong!Password99",
                },
            ):
                with self.assertRaises(CommandError):
                    call_command("bootstrap_admin")
            self.assertFalse(User.objects.filter(username="boot_fail").exists())

            with patch.dict(
                os.environ,
                {
                    "ROADSYNC_RECOVER_ADMIN_USERNAME": "rec_fail",
                    "ROADSYNC_RECOVER_ADMIN_PASSWORD": "NewStrong!Password99",
                },
            ):
                with self.assertRaises(CommandError):
                    call_command("recover_admin")
            self.assertFalse(User.objects.filter(username="rec_fail").exists())


class AdminPostgresConcurrencyTest(TransactionTestCase):
    def _run_concurrent(self, fn1, fn2):
        results = [None, None]
        errors = [None, None]
        barrier = threading.Barrier(2)

        def worker(idx, fn):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                results[idx] = fn()
            except BaseException as exc:  # noqa: BLE001
                errors[idx] = exc
            finally:
                connections.close_all()

        t1 = threading.Thread(target=worker, args=(0, fn1))
        t2 = threading.Thread(target=worker, args=(1, fn2))
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)
        return results, errors

    def test_concurrent_bootstrap_creates_single_admin(self) -> None:
        results, errors = self._run_concurrent(
            lambda: bootstrap_admin_user("boot_1", "NewStrong!Password99"),
            lambda: bootstrap_admin_user("boot_2", "NewStrong!Password99"),
        )
        self.assertEqual(errors, [None, None])
        created_flags = [r[1] for r in results]
        self.assertEqual(sorted(created_flags), [False, True])
        self.assertEqual(User.objects.filter(role=User.Role.ADMIN).count(), 1)

    def test_concurrent_recovery_creates_single_admin(self) -> None:
        results, errors = self._run_concurrent(
            lambda: recover_admin_user("rec_1", "NewStrong!Password99"),
            lambda: recover_admin_user("rec_2", "NewStrong!Password99"),
        )
        succeeded = [r for r in results if r is not None]
        failed = [e for e in errors if e is not None]
        self.assertEqual(len(succeeded), 1)
        self.assertEqual(len(failed), 1)
        self.assertIsInstance(failed[0], RecoverAdminError)
        self.assertEqual(User.objects.filter(role=User.Role.ADMIN, is_active=True).count(), 1)

    def test_competing_bootstrap_and_recovery_creates_single_admin(self) -> None:
        results, errors = self._run_concurrent(
            lambda: bootstrap_admin_user("comp_boot", "NewStrong!Password99"),
            lambda: recover_admin_user("comp_rec", "NewStrong!Password99"),
        )
        self.assertEqual(User.objects.filter(role=User.Role.ADMIN).count(), 1)
        # Either bootstrap won (recovery failed) or recovery won (bootstrap returned existing, False)
        if errors[1] is not None:
            self.assertIsInstance(errors[1], RecoverAdminError)
            self.assertTrue(results[0][1])
        else:
            self.assertEqual(errors, [None, None])
            self.assertFalse(results[0][1])

    def test_advisory_lock_timeout_rolls_back_without_creating_account(self) -> None:
        lock_acquired = threading.Event()
        release_lock = threading.Event()

        def hold_lock():
            close_old_connections()
            try:
                with connection.cursor() as cur:
                    cur.execute("BEGIN")
                    cur.execute("SELECT pg_advisory_xact_lock(%s)", [ADMIN_ADVISORY_LOCK_KEY])
                    lock_acquired.set()
                    release_lock.wait(timeout=10)
                    cur.execute("ROLLBACK")
            finally:
                connections.close_all()

        holder = threading.Thread(target=hold_lock)
        holder.start()
        try:
            self.assertTrue(lock_acquired.wait(timeout=5))
            start = time.monotonic()
            with self.assertRaises(OperationalError):
                with patch("accounts.services.ADMIN_LOCK_TIMEOUT_SECONDS", 0.1):
                    bootstrap_admin_user("timed_out_admin", "NewStrong!Password99")
            elapsed = time.monotonic() - start
            self.assertLess(elapsed, 1.0)
            self.assertFalse(User.objects.filter(username="timed_out_admin").exists())

            # Zero-timeout single-attempt behavior fails promptly when held
            zero_start = time.monotonic()
            with self.assertRaises(OperationalError):
                with transaction.atomic():
                    acquire_admin_advisory_lock(timeout_seconds=0)
            self.assertLess(time.monotonic() - zero_start, 0.5)
        finally:
            release_lock.set()
            holder.join(timeout=5)
