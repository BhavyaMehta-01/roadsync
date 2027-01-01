"""PostgreSQL-backed tests for Works foundation models, CHECK constraints, migrations, and audit triggers."""
from datetime import date, datetime, timezone as dt_timezone
import json

from django.core.management import call_command
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.test import TestCase, TransactionTestCase

import audit
from accounts.tests.factories import make_admin, make_department, make_department_user
from audit.testing import AuditTestCaseMixin
from roads.models import Road, RoadSection, WorkType
from works.models import Work, WorkChangeRequest

T0 = datetime(2027, 1, 10, 9, 0, tzinfo=dt_timezone.utc)
T1 = datetime(2027, 1, 10, 10, 0, tzinfo=dt_timezone.utc)
T_EARLY = datetime(2027, 1, 10, 8, 0, tzinfo=dt_timezone.utc)


def _make_fixtures():
    dept = make_department(name="Water Supply", code="WAT")
    dept_user = make_department_user(department=dept, username="wat_eng")
    admin_user = make_admin(username="works_admin")
    road = Road.objects.create(code="CG-01", name="CG Road")
    section = RoadSection.objects.create(road=road, code="S-01", name="Parimal to Panchvati")
    work_type = WorkType.objects.create(
        code="TRENCH",
        name="Pipe Trenching",
        excavates=True,
        resurfaces=False,
    )
    return dept, dept_user, admin_user, road, section, work_type


def _base_pending_kwargs(dept, dept_user, section, work_type, **overrides):
    data = {
        "department": dept,
        "section": section,
        "work_type": work_type,
        "created_by": dept_user,
        "status": Work.Status.PENDING,
        "closure_level": Work.ClosureLevel.PARTIAL,
        "description": "Repair main water line",
        "submitted_at": T0,
        "requested_start": date(2027, 2, 1),
        "requested_end": date(2027, 2, 5),
    }
    data.update(overrides)
    return data


def _base_approved_kwargs(dept, dept_user, section, work_type, **overrides):
    data = _base_pending_kwargs(
        dept,
        dept_user,
        section,
        work_type,
        status=Work.Status.APPROVED,
        approved_start=date(2027, 2, 1),
        approved_end=date(2027, 2, 5),
    )
    data.update(overrides)
    return data


class WorksConstraintAndModelTest(AuditTestCaseMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.dept, self.dept_user, self.admin_user, self.road, self.section, self.work_type = _make_fixtures()

    def _assert_check_rejected(self, constraint_name: str, fn) -> None:
        with self.assertRaises(IntegrityError) as ctx:
            with transaction.atomic():
                fn()
        self.assertEqual(
            getattr(ctx.exception.__cause__.diag, "constraint_name", None),
            constraint_name,
        )

    def test_valid_work_statuses_and_cancellation_kinds(self) -> None:
        pending = Work.objects.create(**_base_pending_kwargs(self.dept, self.dept_user, self.section, self.work_type))
        self.assertEqual(pending.version, 1)

        approved = Work.objects.create(**_base_approved_kwargs(self.dept, self.dept_user, self.section, self.work_type))
        ongoing = Work.objects.create(
            **_base_approved_kwargs(
                self.dept,
                self.dept_user,
                self.section,
                self.work_type,
                status=Work.Status.ONGOING,
                actual_start=date(2027, 2, 2),
            )
        )
        completed = Work.objects.create(
            **_base_approved_kwargs(
                self.dept,
                self.dept_user,
                self.section,
                self.work_type,
                status=Work.Status.COMPLETED,
                revised_end=date(2027, 2, 8),
                actual_start=date(2027, 2, 7),
                actual_end=date(2027, 2, 8),
            )
        )
        rejected_admin = Work.objects.create(
            **_base_pending_kwargs(
                self.dept,
                self.dept_user,
                self.section,
                self.work_type,
                status=Work.Status.REJECTED,
                rejected_at=T1,
                rejected_by=self.admin_user,
                rejection_source=Work.RejectionSource.ADMIN,
                rejection_reason_code=Work.RejectionReasonCode.ADMIN_DECISION,
                rejection_reason="Conflicts with metro diversion",
            )
        )
        rejected_system = Work.objects.create(
            **_base_pending_kwargs(
                self.dept,
                self.dept_user,
                self.section,
                self.work_type,
                status=Work.Status.REJECTED,
                short_notice=True,
                rejected_at=T1,
                rejected_by=None,
                rejection_source=Work.RejectionSource.SYSTEM,
                rejection_reason_code=Work.RejectionReasonCode.INSUFFICIENT_NOTICE,
                rejection_reason="Submitted inside minimum notice window",
            )
        )
        withdrawn = Work.objects.create(
            **_base_pending_kwargs(
                self.dept,
                self.dept_user,
                self.section,
                self.work_type,
                status=Work.Status.CANCELLED,
                cancellation_kind=Work.CancellationKind.WITHDRAWN_PENDING,
                cancelled_at=T1,
                cancelled_by=self.dept_user,
                cancellation_reason=None,
            )
        )
        cancelled_approved = Work.objects.create(
            **_base_approved_kwargs(
                self.dept,
                self.dept_user,
                self.section,
                self.work_type,
                status=Work.Status.CANCELLED,
                cancellation_kind=Work.CancellationKind.CANCELLED_APPROVED,
                cancelled_at=T1,
                cancelled_by=self.admin_user,
                cancellation_reason="Approved change request",
            )
        )
        self.assertEqual(
            [
                pending.status,
                approved.status,
                ongoing.status,
                completed.status,
                rejected_admin.rejection_source,
                rejected_system.rejection_source,
                withdrawn.cancellation_kind,
                cancelled_approved.cancellation_kind,
            ],
            [
                "PENDING",
                "APPROVED",
                "ONGOING",
                "COMPLETED",
                "ADMIN",
                "SYSTEM",
                "WITHDRAWN_PENDING",
                "CANCELLED_APPROVED",
            ],
        )

    def test_w1_date_order_constraint(self) -> None:
        self._assert_check_rejected(
            "ck_work_date_order",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    requested_start=date(2027, 2, 5),
                    requested_end=date(2027, 2, 1),
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_date_order",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    approved_start=date(2027, 2, 5),
                    approved_end=date(2027, 2, 1),
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_date_order",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.COMPLETED,
                    actual_start=date(2027, 2, 4),
                    actual_end=date(2027, 2, 2),
                )
            ),
        )

    def test_w2_approved_dates_by_status_and_cancellation_kind(self) -> None:
        for bad_status in (Work.Status.APPROVED, Work.Status.ONGOING, Work.Status.COMPLETED):
            with self.subTest(status=bad_status):
                self._assert_check_rejected(
                    "ck_work_approved_dates_by_status",
                    lambda s=bad_status: Work.objects.create(
                        **_base_pending_kwargs(
                            self.dept,
                            self.dept_user,
                            self.section,
                            self.work_type,
                            status=s,
                            approved_start=None,
                            approved_end=None,
                            actual_start=date(2027, 2, 1) if s in (Work.Status.ONGOING, Work.Status.COMPLETED) else None,
                            actual_end=date(2027, 2, 2) if s == Work.Status.COMPLETED else None,
                        )
                    ),
                )

        self._assert_check_rejected(
            "ck_work_approved_dates_by_status",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    approved_start=date(2027, 2, 1),
                    approved_end=None,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_approved_dates_by_status",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.CANCELLED,
                    cancellation_kind=Work.CancellationKind.WITHDRAWN_PENDING,
                    cancelled_at=T1,
                    cancelled_by=self.dept_user,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_approved_dates_by_status",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.CANCELLED,
                    cancellation_kind=Work.CancellationKind.CANCELLED_APPROVED,
                    cancelled_at=T1,
                    cancelled_by=self.admin_user,
                    cancellation_reason="Missing approved dates",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_approved_dates_by_status",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.CANCELLED,
                    cancellation_kind=None,
                    cancelled_at=T1,
                    cancelled_by=self.dept_user,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_approved_dates_by_status",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.CANCELLED,
                    cancellation_kind=None,
                    cancelled_at=T1,
                    cancelled_by=self.admin_user,
                    cancellation_reason="Null kind with approved dates",
                )
            ),
        )

    def test_w3_actual_dates_by_status(self) -> None:
        self._assert_check_rejected(
            "ck_work_actual_dates_by_status",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.ONGOING,
                    actual_start=None,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_actual_dates_by_status",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.COMPLETED,
                    actual_start=date(2027, 2, 1),
                    actual_end=None,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_actual_dates_by_status",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.APPROVED,
                    actual_start=date(2027, 2, 1),
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_actual_dates_by_status",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.ONGOING,
                    actual_start=date(2027, 1, 31),
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_actual_dates_by_status",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.ONGOING,
                    actual_start=date(2027, 2, 6),
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_actual_dates_by_status",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.ONGOING,
                    revised_end=date(2027, 2, 8),
                    actual_start=date(2027, 2, 9),
                )
            ),
        )

    def test_w4_revised_end_constraint(self) -> None:
        self._assert_check_rejected(
            "ck_work_revised_end",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    revised_end=date(2027, 2, 10),
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_revised_end",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    revised_end=date(2027, 2, 5),
                )
            ),
        )

    def test_w5_cancellation_fields_constraint(self) -> None:
        self._assert_check_rejected(
            "ck_work_cancellation_fields",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.CANCELLED,
                    cancellation_kind=Work.CancellationKind.CANCELLED_APPROVED,
                    cancelled_at=T1,
                    cancelled_by=self.admin_user,
                    cancellation_reason="   ",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_cancellation_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.CANCELLED,
                    cancellation_kind=Work.CancellationKind.WITHDRAWN_PENDING,
                    cancelled_at=None,
                    cancelled_by=self.dept_user,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_cancellation_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.CANCELLED,
                    cancellation_kind=Work.CancellationKind.WITHDRAWN_PENDING,
                    cancelled_at=T1,
                    cancelled_by=None,
                )
            ),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Work.objects.create(
                    **_base_pending_kwargs(
                        self.dept,
                        self.dept_user,
                        self.section,
                        self.work_type,
                        status=Work.Status.CANCELLED,
                        cancellation_kind=None,
                        cancelled_at=T1,
                        cancelled_by=self.dept_user,
                        cancellation_reason="Null kind with reason",
                    )
                )
        self._assert_check_rejected(
            "ck_work_cancellation_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    cancellation_reason="Dangling reason",
                )
            ),
        )

    def test_w6_rejection_fields_constraint(self) -> None:
        self._assert_check_rejected(
            "ck_work_rejection_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.REJECTED,
                    rejected_at=T1,
                    rejected_by=None,
                    rejection_source=Work.RejectionSource.ADMIN,
                    rejection_reason_code=Work.RejectionReasonCode.ADMIN_DECISION,
                    rejection_reason="Missing admin actor",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_rejection_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.REJECTED,
                    rejected_at=T1,
                    rejected_by=self.admin_user,
                    rejection_source=Work.RejectionSource.SYSTEM,
                    rejection_reason_code=Work.RejectionReasonCode.INSUFFICIENT_NOTICE,
                    rejection_reason="System must not have rejected_by",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_rejection_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.REJECTED,
                    rejected_at=T1,
                    rejected_by=self.admin_user,
                    rejection_source=Work.RejectionSource.ADMIN,
                    rejection_reason_code=Work.RejectionReasonCode.ADMIN_DECISION,
                    rejection_reason="   ",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_rejection_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.REJECTED,
                    rejected_at=T1,
                    rejected_by=self.admin_user,
                    rejection_source=None,
                    rejection_reason_code=Work.RejectionReasonCode.ADMIN_DECISION,
                    rejection_reason="Null rejection source",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_rejection_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.REJECTED,
                    rejected_at=T1,
                    rejected_by=self.admin_user,
                    rejection_source=Work.RejectionSource.ADMIN,
                    rejection_reason_code=None,
                    rejection_reason="Null rejection reason code",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_rejection_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.REJECTED,
                    rejected_at=T1,
                    rejected_by=None,
                    rejection_source=None,
                    rejection_reason_code=None,
                    rejection_reason="Both source and code null",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_work_rejection_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    rejection_source=Work.RejectionSource.ADMIN,
                )
            ),
        )

    def test_w7_and_w8_emergency_constraints(self) -> None:
        self._assert_check_rejected(
            "ck_emergency_request_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    emergency_requested=True,
                    emergency_requested_at=None,
                    emergency_reason="Burst main",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_emergency_request_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    emergency_requested=True,
                    emergency_requested_at=T0,
                    emergency_reason="   ",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_emergency_request_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    emergency_requested=False,
                    emergency_reason="Stale reason",
                )
            ),
        )
        self._assert_check_rejected(
            "ck_emergency_confirm_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    emergency_requested=False,
                    emergency_confirmed=True,
                    emergency_confirmed_at=T1,
                    emergency_confirmed_by=self.admin_user,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_emergency_confirm_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    emergency_requested=True,
                    emergency_requested_at=T0,
                    emergency_reason="Burst main",
                    emergency_confirmed=True,
                    emergency_confirmed_at=T_EARLY,
                    emergency_confirmed_by=self.admin_user,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_emergency_confirm_fields",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    emergency_requested=True,
                    emergency_requested_at=T0,
                    emergency_reason="Burst main",
                    emergency_confirmed=False,
                    emergency_confirmed_by=self.admin_user,
                )
            ),
        )

    def test_w9_and_w10_short_notice_constraints(self) -> None:
        self._assert_check_rejected(
            "ck_short_notice_requires_emergency",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    short_notice=True,
                    emergency_requested=False,
                )
            ),
        )
        self._assert_check_rejected(
            "ck_short_notice_requires_emergency",
            lambda: Work.objects.create(
                **_base_pending_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    status=Work.Status.REJECTED,
                    short_notice=True,
                    emergency_requested=False,
                    rejected_at=T1,
                    rejected_by=self.admin_user,
                    rejection_source=Work.RejectionSource.ADMIN,
                    rejection_reason_code=Work.RejectionReasonCode.ADMIN_DECISION,
                    rejection_reason="Admin reject on short notice",
                )
            ),
        )
        # Valid unconfirmed short-notice emergency while PENDING (approved_start is NULL)
        pending_emerg = Work.objects.create(
            **_base_pending_kwargs(
                self.dept,
                self.dept_user,
                self.section,
                self.work_type,
                short_notice=True,
                emergency_requested=True,
                emergency_requested_at=T0,
                emergency_reason="Major leak",
            )
        )
        self.assertIsNone(pending_emerg.approved_start)

        # W10: short-notice approval requires emergency_confirmed=True
        self._assert_check_rejected(
            "ck_short_notice_approval_needs_confirmation",
            lambda: Work.objects.create(
                **_base_approved_kwargs(
                    self.dept,
                    self.dept_user,
                    self.section,
                    self.work_type,
                    short_notice=True,
                    emergency_requested=True,
                    emergency_requested_at=T0,
                    emergency_reason="Major leak",
                    emergency_confirmed=False,
                )
            ),
        )

    def test_work_change_request_partial_unique_and_fk_protect(self) -> None:
        work = Work.objects.create(**_base_approved_kwargs(self.dept, self.dept_user, self.section, self.work_type))
        first = WorkChangeRequest.objects.create(
            work=work,
            type=WorkChangeRequest.RequestType.REVISE_END,
            status=WorkChangeRequest.Status.PENDING,
            reason="Need two extra days",
            requested_end=date(2027, 2, 7),
            work_version_at_request=work.version,
            requested_by=self.dept_user,
        )
        self._assert_check_rejected(
            "uq_workchangerequest_one_pending_per_work",
            lambda: WorkChangeRequest.objects.create(
                work=work,
                type=WorkChangeRequest.RequestType.CANCEL_APPROVED,
                status=WorkChangeRequest.Status.PENDING,
                reason="Duplicate pending",
                work_version_at_request=work.version,
                requested_by=self.dept_user,
            ),
        )

        # Terminal change request does not block a later PENDING request
        WorkChangeRequest.objects.filter(pk=first.pk).update(
            status=WorkChangeRequest.Status.REJECTED,
            decided_by=self.admin_user,
            decided_at=T1,
            decision_reason="Not justified",
        )
        second = WorkChangeRequest.objects.create(
            work=work,
            type=WorkChangeRequest.RequestType.CANCEL_APPROVED,
            status=WorkChangeRequest.Status.PENDING,
            reason="Reschedule required",
            work_version_at_request=work.version,
            requested_by=self.dept_user,
        )
        self.assertEqual(second.status, WorkChangeRequest.Status.PENDING)

        # PROTECT blocks deleting referenced objects
        for obj in (work, self.section, self.work_type, self.dept, self.dept_user, self.admin_user):
            with self.subTest(protected=type(obj).__name__):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        obj.delete()


class WorksAuditTriggerPostgresTest(TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        AuditTestCaseMixin.truncate_audit_logs()
        self.addCleanup(AuditTestCaseMixin.truncate_audit_logs)

    def _fetch_audit_rows(self):
        with connection.cursor() as cur:
            cur.execute(
                "SELECT table_name, operation, record_id, actor, old_data, new_data "
                "FROM public.audit_log ORDER BY id"
            )
            return cur.fetchall()

    def test_works_audit_triggers_fail_closed_and_log_crud(self) -> None:
        with audit.audited(audit.Actor.system("works_setup")):
            dept, dept_user, admin_user, _, section, work_type = _make_fixtures()
        AuditTestCaseMixin.truncate_audit_logs()

        # Fail-closed without actor
        with self.assertRaises(DatabaseError) as ctx:
            Work.objects.create(**_base_pending_kwargs(dept, dept_user, section, work_type))
        self.assertEqual(getattr(ctx.exception.__cause__, "sqlstate", None), "P0001")

        with audit.audited(audit.Actor.user(dept_user.pk)):
            work = Work.objects.create(**_base_approved_kwargs(dept, dept_user, section, work_type))
            wcr = WorkChangeRequest.objects.create(
                work=work,
                type=WorkChangeRequest.RequestType.REVISE_END,
                reason="Extend by 2 days",
                requested_end=date(2027, 2, 7),
                work_version_at_request=work.version,
                requested_by=dept_user,
            )
            Work.objects.filter(pk=work.pk).update(description="Updated description", version=2)
            WorkChangeRequest.objects.filter(pk=wcr.pk).update(
                status=WorkChangeRequest.Status.APPROVED,
                decided_by=admin_user,
                decided_at=T1,
                decision_reason="Approved",
            )

        count_before_noop = len(self._fetch_audit_rows())
        Work.objects.filter(pk=work.pk).update(description="Updated description")
        WorkChangeRequest.objects.filter(pk=wcr.pk).update(decision_reason="Approved")
        self.assertEqual(len(self._fetch_audit_rows()), count_before_noop)

        with audit.audited(audit.Actor.system("works_cleanup")):
            wcr_id, work_id = wcr.pk, work.pk
            wcr.delete()
            work.delete()

        rows = self._fetch_audit_rows()
        ops = [(r[0], r[1], r[2], r[3]) for r in rows]
        expected_actor = f"user:{dept_user.pk}"
        self.assertIn(("works_work", "INSERT", work_id, expected_actor), ops)
        self.assertIn(("works_work", "UPDATE", work_id, expected_actor), ops)
        self.assertIn(("works_work", "DELETE", work_id, "system:works_cleanup"), ops)
        self.assertIn(("works_workchangerequest", "INSERT", wcr_id, expected_actor), ops)
        self.assertIn(("works_workchangerequest", "UPDATE", wcr_id, expected_actor), ops)
        self.assertIn(("works_workchangerequest", "DELETE", wcr_id, "system:works_cleanup"), ops)

        work_update = [r for r in rows if r[0] == "works_work" and r[1] == "UPDATE"][0]
        self.assertEqual(json.loads(work_update[4])["version"], 1)
        self.assertEqual(json.loads(work_update[5])["version"], 2)


class WorksMigrationReversibilityTest(TransactionTestCase):
    def test_works_migration_0002_reverse_and_reapply(self) -> None:
        self.addCleanup(call_command, "migrate", verbosity=0)
        call_command("migrate", "works", "0001", verbosity=0)
        with connection.cursor() as cur:
            tables = set(connection.introspection.table_names(cur))
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND tgname LIKE 'trg_audit_works_%' "
                "ORDER BY tgname"
            )
            triggers = [row[0] for row in cur.fetchall()]
        self.assertTrue({"works_work", "works_workchangerequest"}.issubset(tables))
        self.assertEqual(triggers, [])

        call_command("migrate", "works", "0002", verbosity=0)
        with connection.cursor() as cur:
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND tgname LIKE 'trg_audit_works_%' "
                "ORDER BY tgname"
            )
            restored = [row[0] for row in cur.fetchall()]
        self.assertEqual(restored, ["trg_audit_works_work", "trg_audit_works_workchangerequest"])

    def test_works_migrations_unapply_and_reapply_cleanly(self) -> None:
        self.addCleanup(call_command, "migrate", verbosity=0)
        call_command("migrate", "works", "zero", verbosity=0)
        with connection.cursor() as cur:
            tables = set(connection.introspection.table_names(cur))
        self.assertNotIn("works_work", tables)
        self.assertNotIn("works_workchangerequest", tables)

        call_command("migrate", verbosity=0)
        with connection.cursor() as cur:
            tables = set(connection.introspection.table_names(cur))
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND tgname LIKE 'trg_audit_works_%' "
                "ORDER BY tgname"
            )
            restored = [row[0] for row in cur.fetchall()]
        self.assertTrue({"works_work", "works_workchangerequest"}.issubset(tables))
        self.assertEqual(restored, ["trg_audit_works_work", "trg_audit_works_workchangerequest"])
        self.assertEqual(
            list(
                MigrationRecorder.Migration.objects.filter(app="works")
                .order_by("name")
                .values_list("name", flat=True)
            ),
            ["0001_initial", "0002_audit_triggers"],
        )
