"""Shared test factories for RoadSync accounts."""
from itertools import count

from accounts.models import Department, User
from audit import Actor, audited

_seq = count(1)


def make_department(
    *,
    name: str | None = None,
    code: str | None = None,
    is_active: bool = True,
) -> Department:
    idx = next(_seq)
    with audited(Actor.system("test_factory")):
        return Department.objects.create(
            name=name or f"Department {idx}",
            code=code or f"DEPT{idx}",
            is_active=is_active,
        )


def make_admin(
    *,
    username: str | None = None,
    password: str = "StrongPass!123",
    email: str = "",
    is_active: bool = True,
) -> User:
    idx = next(_seq)
    with audited(Actor.system("test_factory")):
        return User.objects.create_admin(
            username=username or f"admin_{idx}",
            password=password,
            email=email,
            is_active=is_active,
        )


def make_department_user(
    *,
    department: Department | None = None,
    username: str | None = None,
    password: str = "StrongPass!123",
    email: str = "",
    is_active: bool = True,
) -> User:
    idx = next(_seq)
    dept = department if department is not None else make_department()
    with audited(Actor.system("test_factory")):
        return User.objects.create_user(
            username=username or f"deptuser_{idx}",
            email=email,
            password=password,
            role=User.Role.DEPARTMENT,
            department=dept,
            is_active=is_active,
        )


def make_citizen(
    *,
    username: str | None = None,
    password: str = "StrongPass!123",
    email: str = "",
    is_active: bool = True,
) -> User:
    idx = next(_seq)
    with audited(Actor.system("test_factory")):
        return User.objects.create_user(
            username=username or f"citizen_{idx}",
            email=email,
            password=password,
            role=User.Role.CITIZEN,
            is_active=is_active,
        )
