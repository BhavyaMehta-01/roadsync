"""Reusable test infrastructure for RoadSync audit-aware tests."""
from django.db import connection

from audit.context import Actor, audited, get_audit_actor


class AuditTestCaseMixin:
    """Mixin ensuring audit_log cleanup and clean audit actor context for tests.

    Compatible with both Django TestCase (savepoint transactions) and
    TransactionTestCase.
    """

    default_audit_actor: str = Actor.system("test")

    def setUp(self) -> None:
        super().setUp()
        self.truncate_audit_logs()
        ctx = audited(self.default_audit_actor)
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
        """Clear audit_log rows if the audit_log table exists (without CASCADE)."""
        with connection.cursor() as cursor:
            if "audit_log" not in connection.introspection.table_names(cursor):
                return
            cursor.execute("DELETE FROM audit_log")
