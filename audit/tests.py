"""Tests for audit actor context and AuditTestCaseMixin."""
from django.contrib.auth.models import AnonymousUser
from django.db import connection, transaction
from django.test import TestCase

from accounts.tests.factories import make_citizen
from audit.context import (
    ACTOR_BOOTSTRAP_ADMIN,
    ACTOR_PUBLIC_ANONYMOUS,
    ACTOR_RECOVER_ADMIN,
    AuditActorMissingError,
    audit_actor,
    get_audit_actor,
    require_audit_actor,
    system_actor,
    user_actor,
)
from audit.testing import AuditTestCaseMixin


class AuditContextTest(TestCase):
    def test_require_audit_actor_fails_closed_when_unset(self) -> None:
        self.assertIsNone(get_audit_actor())
        with self.assertRaises(AuditActorMissingError):
            require_audit_actor()

    def test_actor_helpers_and_constants(self) -> None:
        user = make_citizen(username="audit_cit")
        self.assertEqual(user_actor(user), f"user:{user.pk}")
        self.assertEqual(user_actor(AnonymousUser()), ACTOR_PUBLIC_ANONYMOUS)
        self.assertEqual(user_actor(None), ACTOR_PUBLIC_ANONYMOUS)
        self.assertEqual(ACTOR_BOOTSTRAP_ADMIN, "system:bootstrap_admin")
        self.assertEqual(ACTOR_RECOVER_ADMIN, "system:recover_admin")
        self.assertEqual(system_actor("cleanup"), "system:cleanup")

    def test_audit_actor_sets_and_resets_pg_guc_and_contextvar(self) -> None:
        with transaction.atomic():
            with audit_actor("user:42"):
                self.assertEqual(require_audit_actor(), "user:42")
                with connection.cursor() as cur:
                    cur.execute("SELECT current_setting('roadsync.audit_actor', true)")
                    self.assertEqual(cur.fetchone()[0], "user:42")

                with audit_actor("system:nested"):
                    self.assertEqual(require_audit_actor(), "system:nested")
                    with connection.cursor() as cur:
                        cur.execute("SELECT current_setting('roadsync.audit_actor', true)")
                        self.assertEqual(cur.fetchone()[0], "system:nested")

                self.assertEqual(require_audit_actor(), "user:42")
                with connection.cursor() as cur:
                    cur.execute("SELECT current_setting('roadsync.audit_actor', true)")
                    self.assertEqual(cur.fetchone()[0], "user:42")

        self.assertIsNone(get_audit_actor())


class AuditTestCaseMixinTest(AuditTestCaseMixin, TestCase):
    def test_mixin_binds_default_actor_and_truncates_safely(self) -> None:
        self.assertEqual(self.current_audit_actor(), "system:test")
        self.assertEqual(require_audit_actor(), "system:test")
        self.truncate_audit_logs()
