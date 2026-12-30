"""Reusable test infrastructure for RoadSync audit-aware tests."""
from django.db import connection

from audit.context import audit_actor, get_audit_actor


class AuditTestCaseMixin:
    """Mixin ensuring a clean audit actor context and audit-log cleanup for tests.

    Compatible with both Django TestCase (savepoint transactions) and
    TransactionTestCase.
    """

    default_audit_actor: str = "system:test"

    def setUp(self) -> None:
        super().setUp()
        ctx = audit_actor(self.default_audit_actor)
        ctx.__enter__()
        self.addCleanup(self._exit_audit_context, ctx)

    @staticmethod
    def _exit_audit_context(ctx) -> None:
        ctx.__exit__(None, None, None)

    @staticmethod
    def current_audit_actor() -> str | None:
        return get_audit_actor()

    @staticmethod
    def truncate_audit_logs() -> None:
        """Clean up audit_log rows if the audit_log table exists.

        Uses DELETE inside atomic TestCase blocks (preserving transaction
        savepoints) and TRUNCATE when outside an atomic block.
        """
        with connection.cursor() as cursor:
            if "audit_log" not in connection.introspection.table_names(cursor):
                return
            if connection.in_atomic_block:
                cursor.execute("DELETE FROM audit_log")
            else:
                cursor.execute("TRUNCATE TABLE audit_log RESTART IDENTITY CASCADE")
