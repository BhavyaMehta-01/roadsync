"""Works and WorkChangeRequest models for RoadSync."""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Work(models.Model):
    """Road-work request and lifecycle record."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        ONGOING = "ONGOING", "Ongoing"
        COMPLETED = "COMPLETED", "Completed"
        REJECTED = "REJECTED", "Rejected"
        CANCELLED = "CANCELLED", "Cancelled"

    class ClosureLevel(models.TextChoices):
        NONE = "NONE", "None"
        PARTIAL = "PARTIAL", "Partial"
        FULL = "FULL", "Full"

    class CancellationKind(models.TextChoices):
        WITHDRAWN_PENDING = "WITHDRAWN_PENDING", "Withdrawn Pending"
        CANCELLED_APPROVED = "CANCELLED_APPROVED", "Cancelled Approved"

    class RejectionSource(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        SYSTEM = "SYSTEM", "System"

    class RejectionReasonCode(models.TextChoices):
        ADMIN_DECISION = "ADMIN_DECISION", "Admin Decision"
        INSUFFICIENT_NOTICE = "INSUFFICIENT_NOTICE", "Insufficient Notice"

    department = models.ForeignKey(
        "accounts.Department",
        on_delete=models.PROTECT,
        related_name="works",
    )
    section = models.ForeignKey(
        "roads.RoadSection",
        on_delete=models.PROTECT,
        related_name="works",
    )
    work_type = models.ForeignKey(
        "roads.WorkType",
        on_delete=models.PROTECT,
        related_name="works",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_works",
    )

    status = models.CharField(max_length=20, choices=Status.choices)
    closure_level = models.CharField(max_length=16, choices=ClosureLevel.choices)
    description = models.TextField()
    internal_notes = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(default=timezone.now)
    short_notice = models.BooleanField(default=False)
    version = models.PositiveBigIntegerField(default=1)

    requested_start = models.DateField()
    requested_end = models.DateField()
    approved_start = models.DateField(null=True, blank=True)
    approved_end = models.DateField(null=True, blank=True)
    revised_end = models.DateField(null=True, blank=True)
    actual_start = models.DateField(null=True, blank=True)
    actual_end = models.DateField(null=True, blank=True)

    cancellation_kind = models.CharField(
        max_length=32,
        choices=CancellationKind.choices,
        null=True,
        blank=True,
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cancelled_works",
    )
    cancellation_reason = models.TextField(null=True, blank=True)

    rejected_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rejected_works",
    )
    rejection_source = models.CharField(
        max_length=16,
        choices=RejectionSource.choices,
        null=True,
        blank=True,
    )
    rejection_reason_code = models.CharField(
        max_length=32,
        choices=RejectionReasonCode.choices,
        null=True,
        blank=True,
    )
    rejection_reason = models.TextField(null=True, blank=True)

    emergency_requested = models.BooleanField(default=False)
    emergency_requested_at = models.DateTimeField(null=True, blank=True)
    emergency_reason = models.TextField(null=True, blank=True)
    emergency_confirmed = models.BooleanField(default=False)
    emergency_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="confirmed_emergency_works",
    )
    emergency_confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["section", "status"], name="idx_work_section_status"),
            models.Index(fields=["department", "status"], name="idx_work_dept_status"),
        ]

    def __str__(self) -> str:
        return f"Work#{self.pk} ({self.status})"


class WorkChangeRequest(models.Model):
    """Change request for an approved work (cancel or extend end date)."""

    class RequestType(models.TextChoices):
        CANCEL_APPROVED = "CANCEL_APPROVED", "Cancel Approved"
        REVISE_END = "REVISE_END", "Revise End"

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"

    work = models.ForeignKey(
        Work,
        on_delete=models.PROTECT,
        related_name="change_requests",
    )
    type = models.CharField(max_length=32, choices=RequestType.choices)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    reason = models.TextField()
    requested_end = models.DateField(null=True, blank=True)
    work_version_at_request = models.PositiveBigIntegerField()

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_work_changes",
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="decided_work_changes",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["work", "status"], name="idx_wcr_work_status"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["work"],
                condition=Q(status="PENDING"),
                name="uq_workchangerequest_one_pending_per_work",
            ),
        ]

    def __str__(self) -> str:
        return f"WorkChangeRequest#{self.pk} ({self.type}, {self.status})"
