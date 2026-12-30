"""Tests for audit actor contract, transaction lifecycle, factories, and mixin."""
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase

import audit
from accounts.models import Department
from accounts.tests.factories import (
    make_admin,
    make_citizen,
    make_department,
    make_department_user,
)
from audit.context import (
    _NOT_CAPTURED,
    _PG_BIGINT_MAX,
    ACTOR_BOOTSTRAP_ADMIN,
    ACTOR_PUBLIC_ANONYMOUS,
    ACTOR_RECOVER_ADMIN,
    AuditActorMissingError,
    _current_actor,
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

    def test_actor_builders_validation_and_bigint_bounds(self) -> None:
        user = make_citizen(username="audit_cit")
        self.assertIsNone(get_audit_actor())
        self.assertEqual(audit.Actor.user(user), f"user:{user.pk}")
        self.assertEqual(audit.Actor.user(42), "user:42")
        self.assertEqual(audit.Actor.user(_PG_BIGINT_MAX), f"user:{_PG_BIGINT_MAX}")
        self.assertEqual(
            validate_actor(f"user:{_PG_BIGINT_MAX}"), f"user:{_PG_BIGINT_MAX}"
        )
        self.assertEqual(audit.Actor.system("cleanup_1.0"), "system:cleanup_1.0")
        self.assertEqual(audit.Actor.anonymous(), "public:anonymous")
        self.assertEqual(ACTOR_BOOTSTRAP_ADMIN, "system:bootstrap_admin")
        self.assertEqual(ACTOR_RECOVER_ADMIN, "system:recover_admin")
        self.assertEqual(ACTOR_PUBLIC_ANONYMOUS, "public:anonymous")

        for valid in ("user:1", "system:job-1", "public:anonymous"):
            self.assertEqual(validate_actor(valid), valid)

        for invalid in (
            "",
            "   ",
            None,
            "user:0",
            "user:-5",
            "user:01",
            "user:abc",
            f"user:{_PG_BIGINT_MAX + 1}",
            "user:99999999999999999999",
            "system:",
            "system:bad space",
            "other:1",
        ):
            with self.assertRaises(ValueError):
                validate_actor(invalid)  # type: ignore[arg-type]

        for bad_uid in (AnonymousUser(), 0, -1, True, _PG_BIGINT_MAX + 1):
            with self.assertRaises(ValueError):
                audit.Actor.user(bad_uid)
        with self.assertRaises(ValueError):
            audit.Actor.system("  ")

    def test_nested_audited_with_caught_exception_restores_outer_actor_and_usability(self) -> None:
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
                cur.execute("SELECT 1")
                self.assertEqual(cur.fetchone()[0], 1)

        self.assertIsNone(get_audit_actor())

    def test_nested_audited_db_integrity_error_restores_outer_actor_and_usability(self) -> None:
        with audit.audited(audit.Actor.user(7)):
            Department.objects.create(name="Unique Dept", code="UNQ1")

            with self.assertRaises(IntegrityError):
                with audit.audited(audit.Actor.system("inner_db_fail")):
                    Department.objects.create(name="Duplicate Code", code="UNQ1")

            self.assertEqual(require_audit_actor(), "user:7")
            with connection.cursor() as cur:
                cur.execute("SELECT current_setting('app.actor', true)")
                self.assertEqual(cur.fetchone()[0], "user:7")
            self.assertEqual(Department.objects.filter(code="UNQ1").count(), 1)

        self.assertIsNone(get_audit_actor())

    def test_set_actor_and_nested_audited_restoration_normal_and_exception(self) -> None:
        with transaction.atomic():
            audit.set_actor("system:outer")
            # Repeated same-actor set_actor is allowed
            audit.set_actor("system:outer")

            with audit.audited("system:inner"):
                with connection.cursor() as cur:
                    cur.execute("SELECT current_setting('app.actor', true)")
                    self.assertEqual(cur.fetchone()[0], "system:inner")

            with connection.cursor() as cur:
                cur.execute("SELECT current_setting('app.actor', true)")
                self.assertEqual(cur.fetchone()[0], "system:outer")

            with self.assertRaises(RuntimeError):
                with audit.audited("system:inner_err"):
                    raise RuntimeError("boom")

            with connection.cursor() as cur:
                cur.execute("SELECT current_setting('app.actor', true)")
                self.assertEqual(cur.fetchone()[0], "system:outer")
            self.assertIsNone(get_audit_actor())

    def test_audited_inside_plain_outer_atomic_clears_actor_on_exit(self) -> None:
        with transaction.atomic():
            with audit.audited("user:12"):
                with connection.cursor() as cur:
                    cur.execute("SELECT current_setting('app.actor', true)")
                    self.assertEqual(cur.fetchone()[0], "user:12")

            with connection.cursor() as cur:
                cur.execute("SELECT NULLIF(current_setting('app.actor', true), '')")
                self.assertIsNone(cur.fetchone()[0])

    def test_captured_null_ignores_stale_contextvar_and_skipped_capture_clears(self) -> None:
        with transaction.atomic():
            # Ensure DB actor is unset/empty, then inject stale ContextVar
            with connection.cursor() as cur:
                cur.execute("SELECT set_config('app.actor', '', true)")
            stale_tok = _current_actor.set("system:stale")
            try:
                with audit.audited("system:inner"):
                    pass
                with connection.cursor() as cur:
                    cur.execute("SELECT NULLIF(current_setting('app.actor', true), '')")
                    self.assertIsNone(cur.fetchone()[0])
            finally:
                _current_actor.reset(stale_tok)

        # Skipped capture (_NOT_CAPTURED) with stale ContextVar restores '' (never ContextVar)
        with transaction.atomic():
            audit.set_actor("system:prior")
            stale_tok = _current_actor.set("system:stale")
            try:
                with patch("audit.context._capture_pg_actor", return_value=_NOT_CAPTURED):
                    with audit.audited("system:inner"):
                        pass
                with connection.cursor() as cur:
                    cur.execute("SELECT current_setting('app.actor', true)")
                    self.assertEqual(cur.fetchone()[0], "")
            finally:
                _current_actor.reset(stale_tok)

    def test_set_actor_guards_vendor_rollback_and_contextvar_mismatch(self) -> None:
        with transaction.atomic():
            with patch.object(connection, "vendor", "sqlite"):
                with self.assertRaises(RuntimeError):
                    audit.set_actor("system:x")

            with patch.object(connection, "needs_rollback", True):
                with self.assertRaises(RuntimeError):
                    audit.set_actor("system:x")

        with audit.audited("system:bound"):
            # Same actor allowed
            audit.set_actor("system:bound")
            # Different actor rejected
            with self.assertRaises(RuntimeError):
                audit.set_actor("system:other")


class AuditTransactionLifecycleTest(TransactionTestCase):
    def test_outermost_audited_ownership_and_connection_reuse(self) -> None:
        self.assertFalse(connection.in_atomic_block)

        with audit.audited("user:99"):
            self.assertTrue(connection.in_atomic_block)
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute("SELECT current_setting('app.actor', true)")
                    self.assertEqual(cur.fetchone()[0], "user:99")

        self.assertFalse(connection.in_atomic_block)
        self.assertIsNone(get_audit_actor())

        # Outer rollback followed by subsequent transaction on same connection
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                audit.set_actor("system:rolled_back")
                raise RuntimeError("abort outer")

        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("SELECT NULLIF(current_setting('app.actor', true), '')")
                self.assertIsNone(cur.fetchone()[0])

    def test_set_actor_outside_atomic_raises(self) -> None:
        self.assertFalse(connection.in_atomic_block)
        with self.assertRaises(RuntimeError):
            audit.set_actor("system:outside")


class AuditFactoryIsolationTestCaseTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.dept = make_department(name="SetupTD Dept", code="SUTD")
        cls.cit = make_citizen(username="sutd_cit")

    def test_factories_work_in_setup_testdata_and_testcase_without_leaking(self) -> None:
        self.assertIsNone(get_audit_actor())
        with connection.cursor() as cur:
            cur.execute("SELECT NULLIF(current_setting('app.actor', true), '')")
            self.assertIsNone(cur.fetchone()[0])

        admin = make_admin(username="tc_admin")
        dept_user = make_department_user(department=self.dept, username="tc_du")
        self.assertTrue(admin.pk and dept_user.pk)
        self.assertIsNone(get_audit_actor())
        with connection.cursor() as cur:
            cur.execute("SELECT NULLIF(current_setting('app.actor', true), '')")
            self.assertIsNone(cur.fetchone()[0])


class AuditFactoryIsolationTransactionTest(TransactionTestCase):
    def test_factories_work_in_transaction_testcase_without_leaking(self) -> None:
        self.assertIsNone(get_audit_actor())
        dept = make_department(name="TTC Dept", code="TTC")
        make_department_user(department=dept, username="ttc_du")
        make_citizen(username="ttc_cit")
        self.assertIsNone(get_audit_actor())


class AuditTestCaseMixinTest(AuditTestCaseMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.custom_ran = True

    def test_mixin_binds_actor_and_clears_audit_log_if_present(self) -> None:
        self.assertTrue(self.custom_ran)
        self.assertEqual(self.current_audit_actor(), "system:test")
        self.assertEqual(require_audit_actor(), "system:test")

        with connection.cursor() as cur:
            cur.execute("CREATE TEMP TABLE audit_log (id int) ON COMMIT DROP")
            cur.execute("INSERT INTO audit_log VALUES (1), (2)")
        self.truncate_audit_logs()
        with connection.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM audit_log")
            self.assertEqual(cur.fetchone()[0], 0)


class AuditMixinMissingSuperGuardTest(AuditTestCaseMixin, TestCase):
    # Intentionally omits super().setUp() to document that AuditTestCaseMixin
    # will not bind default_audit_actor unless subclasses call super().setUp().
    def setUp(self) -> None:
        pass

    def test_missing_super_setup_leaves_actor_unbound(self) -> None:
        self.assertIsNone(self.current_audit_actor())
