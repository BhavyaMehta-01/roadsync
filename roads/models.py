"""Roads, atomic road sections, work types, and configuration version models."""
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Trim


class WorkType(models.Model):
    """Road-work classification with explicit, independent capability flags."""

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=150)
    excavates = models.BooleanField(null=False)
    resurfaces = models.BooleanField(null=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(code="") & Q(code__regex=r"\S"),
                name="ck_worktype_code_nonblank",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class Road(models.Model):
    """Top-level road record."""

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=150)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower(Trim("name")), name="uq_road_name_lower"),
        ]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class RoadSection(models.Model):
    """Atomic road section for clash detection, protection, and coordination."""

    road = models.ForeignKey(
        Road,
        on_delete=models.PROTECT,
        related_name="sections",
    )
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=150)
    occupancy_version = models.PositiveBigIntegerField(default=0)
    last_resurfaced_date = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["road", "code"],
                name="uq_roadsection_road_code",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.road.code}:{self.code}"


class ConfigVersion(models.Model):
    """System-wide policy configuration and version row (singleton id=1)."""

    version = models.PositiveBigIntegerField(default=1)
    min_notice_days = models.PositiveIntegerField(default=7)
    resurfacing_protection_years = models.PositiveIntegerField(default=2)
    plan_response_deadline_days = models.PositiveIntegerField(default=3)
    demo_date_override = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(id=1),
                name="ck_configversion_singleton_id",
            ),
        ]

    def __str__(self) -> str:
        return f"ConfigVersion v{self.version}"
