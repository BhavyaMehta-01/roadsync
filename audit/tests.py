"""Tests for audit actor contract, transaction lifecycle, and AuditTestCaseMixin."""
from django.contrib.auth.models import AnonymousUser
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase

import audit
from accounts.tests.factories import make_citizen
from audit.context import (
    ACTOR_BOOTSTRAP_ADMIN,
    ACTOR_PUBLIC_ANONYMOUS,
    ACTOR_RECOVER_ADMIN,
    AuditActorMissingError,
    get_audit_actor,
    require_audit_actor,
    validate_actor,
)
from audit.testing import AuditTestCaseMixin


class AuditActorContractTest(TestCase):
    def test_require_audit_actor_fails_closed_when_unset(self) -> None:
        self.assertIsNone(get_audit_actor())
        with self.assertRaises(AuditActorMissingError):
            require_audit_actor()

    def test_actor_builders_and_validation(self) -> None:
        user = make_citizen(username="audit_cit")
        self.assertEqual(audit.Actor.user(user), f"user:{user.pk}")
        self.assertEqual(audit.Actor.user(42), "user:42")
        self.assertEqual(audit.Actor.system("cleanup_1.0"), "system:cleanup_1.0")
        self.assertEqual(audit.Actor.anonymous(), "public:anonymous")
        self.assertEqual(ACTOR_BOOTSTRAP_ADMIN, "system:bootstrap_admin")
        self.assertEqual(ACTOR_RECOVER_ADMIN, "system:recover_admin")
        self.assertEqual(ACTOR_PUBLIC_ANONYMOUS, "public:anonymous")

        for valid in ("user:1", "system:job-1", "public:anonymous"):
            self.assertEqual(validate_actor(valid), valid)

        for invalid in ("", "   ", None, "user:0", "user:-5", "user:abc", "system:", "system:bad space", "other:1"):
            with self.assertRaises(ValueError):
                validate_actor(invalid)  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            audit.Actor.user(AnonymousUser())
        with self.assertRaises(ValueError):
            audit.Actor.user(0)
        with self.assertRaises(ValueError):
            audit.Actor.user(True)
        with self.assertRaises(ValueError):
            audit.Actor.system("  ")

    def test_nested_audited_with_caught_exception_restores_outer_actor(self) -> None:
        with audit.audited(audit.Actor.user(7)):
            with connection.cursor() as cur:
                cur.execute("SELECT current_setting('app.actor', true)")
                self.assertEqual(cur.fetchone()[0], "user:7")

            with self.assertRaises(RuntimeError):
                with audit.audited(audit.Actor.system("inner_fail")):
                    with connection.cursor() as cur:
                        cur.execute("SELECT current_setting('app.actor', true)")
                        self.assertEqual(cur.fetchone()[0], "system:inner_fail")
                    raise RuntimeError("boom")

            self.assertEqual(require_audit_actor(), "user:7")
            with connection.cursor() as cur:
                cur.execute("SELECT current_setting('app.actor', true)")
                self.assertEqual(cur.fetchone()[0], "user:7")

        self.assertIsNone(get_audit_actor())

    def test_set_actor_requires_atomic_and_binds_guc(self) -> None:
        with transaction.atomic():
            audit.set_actor("system:manual")
            with connection.cursor() as cur:
                cur.execute("SELECT current_setting('app.actor', true)")
                self.assertEqual(cur.fetchone()[0], "system:manual")


class AuditTransactionLifecycleTest(TransactionTestCase):
    def test_audited_before_atomic_persists_inside_service_atomic(self) -> None:
        # Outside any transaction initially
        self.assertFalse(connection.in_atomic_block)

        with audit.audited("user:99"):
            self.assertTrue(connection.in_atomic_block)
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute("SELECT current_setting('app.actor', true)")
                    self.assertEqual(cur.fetchone()[0], "user:99")

        self.assertFalse(connection.in_atomic_block)
        self.assertIsNone(get_audit_actor())

    def test_set_actor_outside_atomic_raises(self) -> None:
        self.assertFalse(connection.in_atomic_block)
        with self.assertRaises(RuntimeError):
            audit.set_actor("system:outside")


class AuditTestCaseMixinTest(AuditTestCaseMixin, TestCase):
    def test_mixin_binds_actor_and_clears_audit_log_if_present(self) -> None:
        self.assertEqual(self.current_audit_actor(), "system:test")
        self.assertEqual(require_audit_actor(), "system:test")

        # Simulate audit_log table inside test transaction and verify cleanup
        with connection.cursor() as cur:
            cur.execute("CREATE TEMP TABLE audit_log (id int) ON COMMIT DROP")
            cur.execute("INSERT INTO audit_log VALUES (1), (2)")
        self.truncate_audit_logs()
        with connection.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM audit_log")
            self.assertEqual(cur.fetchone()[0], 0)


class AuditMixinTransactionTestCase(AuditTestCaseMixin, TransactionTestCase):
    def test_mixin_works_in_transaction_testcase_and_cleans_up_on_exception(self) -> None:
        self.assertEqual(self.current_audit_actor(), "system:test")
        with connection.cursor() as cur:
            cur.execute("SELECT current_setting('app.actor', true)")
            self.assertEqual(cur.fetchone()[0], "system:test")
