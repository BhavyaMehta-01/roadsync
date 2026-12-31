"""Audit actor context management for RoadSync.

Conforms to the baseline audit contract:
- PostgreSQL GUC: `app.actor`
- Actor API: `Actor.user`, `Actor.system`, `Actor.anonymous`
- Public functions: `audit.set_actor`, `audit.audited`
"""
from contextlib import contextmanager
from contextvars import ContextVar
import re
from typing import Iterator

from django.db import connection, transaction

_PG_BIGINT_MAX = (1 << 63) - 1
_MAX_ACTOR_LENGTH = 255
_MAX_SYSTEM_NAME_LENGTH = _MAX_ACTOR_LENGTH - len("system:")
_USER_ACTOR_RE = re.compile(r"^user:[1-9][0-9]*$")
_SYSTEM_ACTOR_RE = re.compile(r"^system:[A-Za-z0-9._-]+$")
_ANONYMOUS_ACTOR = "public:anonymous"

_NOT_CAPTURED = object()
_current_actor: ContextVar[str | None] = ContextVar("roadsync_audit_actor", default=None)


class AuditActorMissingError(RuntimeError):
    """Raised when an audited operation is attempted without a valid audit actor."""


class Actor:
    """Factory helpers for canonical RoadSync audit actor identifiers."""

    @staticmethod
    def user(user_or_id) -> str:
        """Build a `user:<integer>` actor from a user instance or positive bigint ID."""
        if isinstance(user_or_id, int) and not isinstance(user_or_id, bool):
            if 1 <= user_or_id <= _PG_BIGINT_MAX:
                return f"user:{user_or_id}"
            raise ValueError(
                f"User ID for Actor.user must be between 1 and {_PG_BIGINT_MAX}."
            )
        if (
            user_or_id is not None
            and getattr(user_or_id, "is_authenticated", False)
            and getattr(user_or_id, "pk", None) is not None
        ):
            pk = user_or_id.pk
            if isinstance(pk, int) and not isinstance(pk, bool) and 1 <= pk <= _PG_BIGINT_MAX:
                return f"user:{pk}"
            raise ValueError(
                f"User primary key for Actor.user must be between 1 and {_PG_BIGINT_MAX}."
            )
        raise ValueError(
            "Actor.user requires an authenticated user with a primary key or a positive bigint ID."
        )

    @staticmethod
    def system(name: str) -> str:
        """Build a `system:<non-empty-name>` actor."""
        clean = (name or "").strip()
        if not clean or not _SYSTEM_ACTOR_RE.fullmatch(f"system:{clean}"):
            raise ValueError(
                "Actor.system requires a non-empty name matching [A-Za-z0-9._-]+."
            )
        if len(clean) > _MAX_SYSTEM_NAME_LENGTH:
            raise ValueError(
                f"Actor.system name must be at most {_MAX_SYSTEM_NAME_LENGTH} characters."
            )
        return f"system:{clean}"

    @staticmethod
    def anonymous() -> str:
        """Return the canonical `public:anonymous` actor."""
        return _ANONYMOUS_ACTOR


ACTOR_BOOTSTRAP_ADMIN = Actor.system("bootstrap_admin")
ACTOR_RECOVER_ADMIN = Actor.system("recover_admin")
ACTOR_PUBLIC_ANONYMOUS = Actor.anonymous()


def validate_actor(actor: str) -> str:
    """Validate actor string against baseline formats and fail closed if invalid."""
    if not isinstance(actor, str):
        raise ValueError("Audit actor must be a non-empty string.")
    clean = actor.strip()
    if _USER_ACTOR_RE.fullmatch(clean):
        uid = int(clean.split(":", 1)[1])
        if 1 <= uid <= _PG_BIGINT_MAX:
            return clean
        raise ValueError(
            f"Invalid audit actor {actor!r}: user ID exceeds PostgreSQL bigint max ({_PG_BIGINT_MAX})."
        )
    if _SYSTEM_ACTOR_RE.fullmatch(clean):
        if len(clean) <= _MAX_ACTOR_LENGTH:
            return clean
        raise ValueError(
            f"Invalid audit actor: system actor exceeds max length ({_MAX_ACTOR_LENGTH})."
        )
    if clean == _ANONYMOUS_ACTOR:
        return clean
    raise ValueError(
        f"Invalid audit actor {actor!r}. Expected 'user:<id>', 'system:<name>', or 'public:anonymous'."
    )


def user_actor(user) -> str:
    """Return `user:<id>` for an authenticated user, or `public:anonymous`."""
    if user is not None and getattr(user, "is_authenticated", False) and user.pk is not None:
        return Actor.user(user)
    return Actor.anonymous()


def system_actor(operation: str) -> str:
    """Alias for `Actor.system(operation)`."""
    return Actor.system(operation)


def get_audit_actor() -> str | None:
    """Return the current Python-context audit actor, or None if unset."""
    return _current_actor.get()


def require_audit_actor() -> str:
    """Return the current validated audit actor, or fail closed if missing."""
    actor = _current_actor.get()
    if not actor:
        raise AuditActorMissingError(
            "Audit actor is required for this operation; wrap execution in audit.audited()."
        )
    return validate_actor(actor)


def _set_pg_local_actor(actor: str) -> None:
    if connection.vendor == "postgresql" and connection.in_atomic_block and not connection.needs_rollback:
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.actor', %s, true)", [actor])


def _capture_pg_actor():
    """Capture current PostgreSQL `app.actor` or return `_NOT_CAPTURED`."""
    if (
        connection.vendor != "postgresql"
        or not connection.in_atomic_block
        or connection.needs_rollback
    ):
        return _NOT_CAPTURED
    with connection.cursor() as cursor:
        cursor.execute("SELECT NULLIF(current_setting('app.actor', true), '')")
        row = cursor.fetchone()
        return row[0] if row else None


def set_actor(actor: str) -> str:
    """Validate and bind `app.actor` transaction-locally (database-only).

    Requires an active PostgreSQL atomic block not marked for rollback, and
    rejects changing the actor while a different ContextVar actor is active.
    """
    clean = validate_actor(actor)
    if not connection.in_atomic_block:
        raise RuntimeError(
            "audit.set_actor() must be called inside transaction.atomic()."
        )
    if connection.vendor != "postgresql":
        raise RuntimeError(
            f"audit.set_actor() requires PostgreSQL (got {connection.vendor!r})."
        )
    if connection.needs_rollback:
        raise RuntimeError(
            "audit.set_actor() cannot run on a connection marked for rollback."
        )
    bound = _current_actor.get()
    if bound is not None and bound != clean:
        raise RuntimeError(
            f"audit.set_actor({clean!r}) cannot override active audited({bound!r}) context."
        )
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('app.actor', %s, true)", [clean])
    return clean


@contextmanager
def audited(actor: str) -> Iterator[str]:
    """Open transaction.atomic(), bind `app.actor` and ContextVar, and restore on exit."""
    clean = validate_actor(actor)
    was_in_atomic = connection.in_atomic_block
    prev_pg_actor = _capture_pg_actor() if was_in_atomic else _NOT_CAPTURED
    token = _current_actor.set(clean)
    try:
        with transaction.atomic():
            _set_pg_local_actor(clean)
            yield clean
    finally:
        _current_actor.reset(token)
        if (
            was_in_atomic
            and connection.vendor == "postgresql"
            and connection.in_atomic_block
            and not connection.needs_rollback
        ):
            target = "" if (prev_pg_actor is _NOT_CAPTURED or prev_pg_actor is None) else prev_pg_actor
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('app.actor', %s, true)", [target])


audit_actor = audited
