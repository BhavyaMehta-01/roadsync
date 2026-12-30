"""Tests for RoadSyncAuthBackend and accounts.permissions."""
from django.contrib.auth import authenticate, get_user
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, TestCase

from audit import Actor, audited

from accounts.permissions import (
    belongs_to_department,
    can_access_department_data,
    is_admin,
    is_citizen,
    is_department_user,
)
from accounts.tests.factories import (
    make_admin,
    make_citizen,
    make_department,
    make_department_user,
)


class AuthenticationBackendTest(TestCase):
    def setUp(self) -> None:
        self.factory = RequestFactory()

    def test_ordinary_and_active_department_login(self) -> None:
        citizen = make_citizen(username="cit_login", password="StrongPass!123")
        dept = make_department(name="Telecom", code="TEL", is_active=True)
        dept_user = make_department_user(
            department=dept, username="dept_login", password="StrongPass!123"
        )

        self.assertEqual(
            authenticate(username="cit_login", password="StrongPass!123"), citizen
        )
        self.assertEqual(
            authenticate(username="dept_login", password="StrongPass!123"), dept_user
        )

    def test_inactive_department_blocks_login_and_invalidates_session(self) -> None:
        dept = make_department(name="Sewer", code="SWR", is_active=True)
        dept_user = make_department_user(
            department=dept, username="sewer_user", password="StrongPass!123"
        )

        # Active department -> login and session lookup succeed
        self.assertTrue(self.client.login(username="sewer_user", password="StrongPass!123"))
        session_id = self.client.session.session_key
        req = self.factory.get("/")
        req.session = SessionStore(session_key=session_id)
        self.assertEqual(get_user(req), dept_user)

        # Deactivate department -> next request's get_user returns AnonymousUser & new login fails
        dept.is_active = False
        with audited(Actor.system("test")):
            dept.save(update_fields=["is_active"])

        req2 = self.factory.get("/")
        req2.session = SessionStore(session_key=session_id)
        self.assertTrue(get_user(req2).is_anonymous)
        self.assertIsNone(authenticate(username="sewer_user", password="StrongPass!123"))


class PermissionsHelpersTest(TestCase):
    def test_role_and_department_helpers(self) -> None:
        dept_a = make_department(name="Dept A", code="DA", is_active=True)
        dept_b = make_department(name="Dept B", code="DB", is_active=True)
        dept_inactive = make_department(name="Dept C", code="DC", is_active=False)

        admin = make_admin()
        inactive_admin = make_admin(is_active=False)
        user_a = make_department_user(department=dept_a)
        user_inactive_dept = make_department_user(department=dept_inactive)
        citizen = make_citizen()

        self.assertTrue(is_admin(admin))
        self.assertFalse(is_admin(inactive_admin))
        self.assertFalse(is_admin(user_a))
        self.assertFalse(is_admin(AnonymousUser()))
        self.assertFalse(is_admin(None))

        self.assertTrue(is_department_user(user_a))
        self.assertFalse(is_department_user(user_inactive_dept))
        self.assertFalse(is_department_user(citizen))

        self.assertTrue(is_citizen(citizen))
        self.assertFalse(is_citizen(admin))

        self.assertTrue(belongs_to_department(user_a, dept_a))
        self.assertTrue(belongs_to_department(user_a, dept_a.pk))
        self.assertFalse(belongs_to_department(user_a, dept_b.pk))
        self.assertFalse(belongs_to_department(user_a, "invalid"))
        self.assertFalse(belongs_to_department(user_a, True))
        self.assertFalse(belongs_to_department(user_inactive_dept, dept_inactive.pk))

        self.assertTrue(can_access_department_data(admin, dept_a.pk))
        self.assertTrue(can_access_department_data(admin, dept_b.pk))
        self.assertTrue(can_access_department_data(user_a, dept_a.pk))
        self.assertFalse(can_access_department_data(user_a, dept_b.pk))
        self.assertFalse(can_access_department_data(citizen, dept_a.pk))
        self.assertFalse(can_access_department_data(AnonymousUser(), dept_a.pk))
        self.assertFalse(can_access_department_data(admin, None))
