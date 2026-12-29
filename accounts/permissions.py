"""Shared role and department permission helpers for RoadSync."""
from accounts.models import Department, User


def _is_active_user(user) -> bool:
    return bool(
        user is not None
        and getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
    )


def _extract_department_id(department_or_id) -> int | None:
    if isinstance(department_or_id, Department):
        return department_or_id.pk
    if isinstance(department_or_id, bool):
        return None
    if isinstance(department_or_id, int):
        return department_or_id
    return None


def is_admin(user) -> bool:
    """Return True if user is an active RoadSync ADMIN."""
    return _is_active_user(user) and getattr(user, "role", None) == User.Role.ADMIN


def is_department_user(user) -> bool:
    """Return True if user is an active DEPARTMENT user in an active department."""
    if not _is_active_user(user):
        return False
    if getattr(user, "role", None) != User.Role.DEPARTMENT:
        return False
    dept_id = getattr(user, "department_id", None)
    dept = getattr(user, "department", None)
    return bool(dept_id and dept and dept.is_active)


def is_citizen(user) -> bool:
    """Return True if user is an active CITIZEN."""
    return _is_active_user(user) and getattr(user, "role", None) == User.Role.CITIZEN


def belongs_to_department(user, department_or_id) -> bool:
    """Return True if active DEPARTMENT user belongs to the given department."""
    target_id = _extract_department_id(department_or_id)
    if target_id is None or not is_department_user(user):
        return False
    return user.department_id == target_id


def can_access_department_data(user, department_id) -> bool:
    """Allow active ADMINs all departments and active DEPARTMENT users their own."""
    if _extract_department_id(department_id) is None:
        return False
    if is_admin(user):
        return True
    return belongs_to_department(user, department_id)
