"""Database and model constraint tests for accounts."""
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase

from accounts.models import Department, User
from audit.testing import AuditTestCaseMixin
from accounts.tests.factories import (
    make_admin,
    make_citizen,
    make_department,
    make_department_user,
)


class _AuditActorGuardMixin(AuditTestCaseMixin):
    def test_audit_mixin_binds_actor(self) -> None:
        self.assertEqual(self.current_audit_actor(), "system:test")


class DepartmentModelTest(_AuditActorGuardMixin, TestCase):
    def test_department_case_insensitive_name_and_code_uniqueness(self) -> None:
        make_department(name="Water Works", code="WATER")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Department.objects.create(name="water works", code="WATER2")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Department.objects.create(name="Water Dept", code="WATER")


class UserModelConstraintTest(_AuditActorGuardMixin, TestCase):
    def test_valid_roles_and_flags(self) -> None:
        admin = make_admin(username="admin_one")
        dept = make_department(name="Roads", code="RDS")
        dept_user = make_department_user(department=dept, username="dept_one")
        citizen = make_citizen(username="citizen_one")

        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertIsNone(admin.department)
        self.assertFalse(admin.is_staff)
        self.assertFalse(admin.is_superuser)

        self.assertEqual(dept_user.role, User.Role.DEPARTMENT)
        self.assertEqual(dept_user.department_id, dept.pk)
        self.assertFalse(dept_user.is_staff)
        self.assertFalse(dept_user.is_superuser)

        self.assertEqual(citizen.role, User.Role.CITIZEN)
        self.assertIsNone(citizen.department)
        self.assertFalse(citizen.is_staff)
        self.assertFalse(citizen.is_superuser)

    def test_case_insensitive_username_uniqueness(self) -> None:
        make_citizen(username="BhavyaUser")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(username="bhavyauser", password="StrongPass!123")

    def test_create_superuser_disabled(self) -> None:
        with self.assertRaises(NotImplementedError):
            User.objects.create_superuser(username="root", password="StrongPass!123")

    def test_create_user_defaults_rejects_admin_and_forces_flags_false(self) -> None:
        # Default role is CITIZEN and password is hashed, not plaintext
        citizen = User.objects.create_user(
            username="default_cit",
            password="StrongPass!123",
            is_staff=True,
            is_superuser=True,
        )
        self.assertEqual(citizen.role, User.Role.CITIZEN)
        self.assertFalse(citizen.is_staff)
        self.assertFalse(citizen.is_superuser)
        self.assertNotEqual(citizen.password, "StrongPass!123")
        self.assertTrue(citizen.check_password("StrongPass!123"))

        # create_user(role=ADMIN) is rejected
        with self.assertRaises(ValueError):
            User.objects.create_user(
                username="blocked_admin",
                password="StrongPass!123",
                role=User.Role.ADMIN,
            )

        # create_admin forces is_staff=False, is_superuser=False, department=None, hashes password
        admin = User.objects.create_admin(
            username="explicit_admin",
            password="StrongPass!123",
            is_staff=True,
            is_superuser=True,
        )
        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertIsNone(admin.department)
        self.assertFalse(admin.is_staff)
        self.assertFalse(admin.is_superuser)
        self.assertNotEqual(admin.password, "StrongPass!123")
        self.assertTrue(admin.check_password("StrongPass!123"))

    def test_protect_prevents_deleting_department_with_users(self) -> None:
        dept = make_department(name="Power", code="PWR")
        make_department_user(department=dept)
        with self.assertRaises(ProtectedError):
            dept.delete()

    def test_ck_user_role_department_rejects_all_invalid_combinations(self) -> None:
        dept = make_department(name="Gas", code="GAS")

        # 1. DEPARTMENT with NULL department
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    username="bad_dept",
                    password="StrongPass!123",
                    role=User.Role.DEPARTMENT,
                    department=None,
                )

        # 2. ADMIN with non-NULL department (direct create to test DB CHECK constraint)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create(
                    username="bad_admin",
                    password="x",
                    role=User.Role.ADMIN,
                    department=dept,
                )

        # 3. CITIZEN with non-NULL department
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    username="bad_citizen",
                    password="StrongPass!123",
                    role=User.Role.CITIZEN,
                    department=dept,
                )

        # 4. Invalid role value (raw SQL to bypass Django choices if any)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO accounts_user
                        (password, is_superuser, username, first_name, last_name, email,
                         is_staff, is_active, date_joined, role, department_id)
                        VALUES ('x', false, 'bad_role', '', '', '', false, true, NOW(), 'INVALID', NULL)
                        """
                    )

        # 5. NULL role (raw SQL)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO accounts_user
                        (password, is_superuser, username, first_name, last_name, email,
                         is_staff, is_active, date_joined, role, department_id)
                        VALUES ('x', false, 'null_role', '', '', '', false, true, NOW(), NULL, NULL)
                        """
                    )
