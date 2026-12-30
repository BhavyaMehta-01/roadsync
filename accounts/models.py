"""Custom User and Department models for RoadSync."""
from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower


class Department(models.Model):
    """Government or utility department participating in RoadSync."""

    name = models.CharField(max_length=150)
    code = models.CharField(max_length=32, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), name="uq_department_name_lower"),
        ]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class UserManager(BaseUserManager):
    """Custom manager enforcing RoadSync role-based user creation."""

    use_in_migrations = True

    def _create_user(
        self,
        username: str,
        email: str | None = None,
        password: str | None = None,
        *,
        role: str | None = None,
        department: Department | None = None,
        **extra_fields,
    ) -> "User":
        if not username:
            raise ValueError("The username must be set.")
        if role is None:
            role = User.Role.CITIZEN
        extra_fields["is_staff"] = False
        extra_fields["is_superuser"] = False

        username = self.model.normalize_username(username)
        email = self.normalize_email(email) if email else ""
        user = self.model(
            username=username,
            email=email,
            role=role,
            department=department,
            **extra_fields,
        )
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(
        self,
        username: str,
        email: str | None = None,
        password: str | None = None,
        *,
        role: str | None = None,
        department: Department | None = None,
        **extra_fields,
    ) -> "User":
        """Create a CITIZEN or DEPARTMENT user; rejects ADMIN role."""
        if role is None:
            role = User.Role.CITIZEN
        if role == User.Role.ADMIN:
            raise ValueError(
                "ADMIN users cannot be created via create_user(); use create_admin() or bootstrap_admin."
            )
        if role not in (User.Role.CITIZEN, User.Role.DEPARTMENT):
            raise ValueError(f"Unsupported role for create_user(): {role!r}")
        return self._create_user(
            username,
            email,
            password,
            role=role,
            department=department,
            **extra_fields,
        )

    def create_admin(
        self,
        username: str,
        password: str | None = None,
        email: str | None = None,
        **extra_fields,
    ) -> "User":
        """Create an ADMIN user with no department and staff/superuser flags forced False.

        Note: This restricts the normal manager API; direct model instantiation
        followed by .save() or objects.create() is not prevented by this method.
        """
        extra_fields.pop("department", None)
        return self._create_user(
            username,
            email,
            password,
            role=User.Role.ADMIN,
            department=None,
            **extra_fields,
        )

    def create_superuser(
        self,
        username: str,
        email: str | None = None,
        password: str | None = None,
        **extra_fields,
    ) -> "User":
        """Disable Django's createsuperuser in favor of bootstrap_admin."""
        raise NotImplementedError(
            "Standard createsuperuser is disabled. Use 'python manage.py bootstrap_admin' instead."
        )


class User(AbstractUser):
    """RoadSync user with explicit role and optional department link."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        DEPARTMENT = "DEPARTMENT", "Department"
        CITIZEN = "CITIZEN", "Citizen"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.CITIZEN,
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="users",
    )

    objects = UserManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("username"), name="uq_user_username_lower"),
            models.CheckConstraint(
                condition=(
                    Q(role="DEPARTMENT", department__isnull=False)
                    | Q(role__in=["ADMIN", "CITIZEN"], department__isnull=True)
                ),
                name="ck_user_role_department",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"
