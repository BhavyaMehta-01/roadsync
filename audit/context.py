"""Audit actor context management for RoadSync.

Provides a fail-closed actor context (`roadsync.audit_actor`) compatible with
Django transactions and planned PostgreSQL audit triggers.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

from django.db import connection

ACTOR_BOOTSTRAP_ADMIN = "system:bootstrap_admin"
ACTOR_RECOVER_ADMIN = "system:recover_admin"
ACTOR_PUBLIC_ANONYMOUS = "public:anonymous"

_current_actor: ContextVar[str | None] = ContextVar("roadsync_audit_actor", default=None)


class AuditActorMissingError(RuntimeError):
    """Raised when an audited operation is attempted without an audit actor."""


def user_actor(user) -> str:
    """Return the canonical audit actor string for a Django user or anonymous."""
    if user is not None and getattr(user, "is_authenticated", False) and user.pk is not None:
        return f"user:{user.pk}"
    return ACTOR_PUBLIC_ANONYMOUS


def system_actor(operation: str) -> str:
    """Return the canonical audit actor string for an automated system operation."""
    clean = (operation or "").strip()
    if not clean:
        raise ValueError("System operation name must not be empty.")
    return f"system:{clean}"


def get_audit_actor() -> str | None:
    """Return the current audit actor, or None if unset."""
    return _current_actor.get()


def require_audit_actor() -> str:
    """Return the current audit actor or fail closed if missing."""
    actor = _current_actor.get()
    if not actor:
        raise AuditActorMissingError(
            "Audit actor is required for this operation; wrap execution in audit_actor()."
        )
    return actor


def _set_pg_local_actor(actor: str) -> None:
    if connection.vendor == "postgresql" and connection.in_atomic_block and not connection.needs_rollback:
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('roadsync.audit_actor', %s, true)", [actor])


@contextmanager
def audit_actor(actor: str) -> Iterator[str]:
    """Bind an audit actor for the current context and PostgreSQL transaction."""
    clean = (actor or "").strip()
    if not clean:
        raise ValueError("Audit actor must not be empty.")
    token = _current_actor.set(clean)
    _set_pg_local_actor(clean)
    try:
        yield clean
    finally:
        _current_actor.reset(token)
        prev = _current_actor.get()
        _set_pg_local_actor(prev or "")
