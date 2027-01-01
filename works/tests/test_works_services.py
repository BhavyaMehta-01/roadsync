"""Tests for RoadSync Works Milestone 2 department lifecycle services."""
from datetime import date, datetime, timezone as dt_timezone
import unittest
from unittest.mock import patch

from django.db import OperationalError, connections
from django.test import TestCase, TransactionTestCase

import audit
from accounts.tests.factories import make_admin, make_citizen, make_department, make_department_user
from audit.testing import AuditTestCaseMixin
from roads.models import ConfigVersion, Road, RoadSection, WorkType
from works.models import Work
from works.services import (
    WorkServiceError,
    complete_work,
    edit_work,
    start_work,
    submit_work,
    withdraw_work,
)

TODAY = date(2027, 2, 10)


class _WorksServiceBaseMixin:
    def _setup_works_fixtures(self):
        ConfigVersion.objects.update_or_create(
            id=1,
            defaults={
                "version": 1,
                "min_notice_days": 7,
                "resurfacing_protection_years": 2,
                "plan_response_deadline_days": 3,
                "demo_date_override": TODAY,
            },
        )
        dept = make_department(name="Water Supply", code="WAT")
        other_dept = make_department(name="Electricity", code="ELC")
        dept_user = make_department_user(department=dept, username="wat_user")
        other_user = make_department_user(department=other_dept, username="elc_user")
        admin_user = make_admin(username="works_srv_admin")
        citizen_user = make_citizen(username="works_srv_citizen")
        road = Road.objects.create(code="CG-SRV", name="CG Service Road")
        section = RoadSection.objects.create(road=road, code="S-SRV", name="Section 1")
        section_two = RoadSection.objects.create(road=road, code="S-SRV2", name="Section 2")
        work_type = WorkType.objects.create(
            code="PIPE",
            name="Pipe Repair",
            excavates=True,
            resurfaces=False,
        )
        work_type_two = WorkType.objects.create(
            code="RESURF",
            name="Resurfacing",
            excavates=False,
            resurfaces=True,
        )
        return (
            dept,
            other_dept,
            dept_user,
            other_user,
            admin_user,
            citizen_user,
            section,
            section_two,
            work_type,
            work_type_two,
        )


class WorksLifecycleServiceTest(_WorksServiceBaseMixin, AuditTestCaseMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        (
            self.dept,
            self.other_dept,
            self.dept_user,
            self.other_user,
            self.admin_user,
            self.citizen_user,
            self.section,
            self.section_two,
            self.work_type,
            self.work_type_two,
        ) = self._setup_works_fixtures()

    def _submit_valid(self, **overrides) -> Work:
        kwargs = {
            "actor_user": self.dept_user,
            "section_id": self.section.pk,
            "work_type_id": self.work_type.pk,
            "requested_start": date(2027, 2, 20),
            "requested_end": date(2027, 2, 25),
            "closure_level": Work.ClosureLevel.PARTIAL,
            "description": "Replace main valve",
        }
        kwargs.update(overrides)
        return submit_work(**kwargs)

    def test_submit_work_success_short_notice_and_validation(self) -> None:
        w = self._submit_valid()
        self.assertEqual(w.status, Work.Status.PENDING)
        self.assertEqual(w.version, 1)
        self.assertFalse(w.short_notice)
        self.assertEqual(w.department_id, self.dept.pk)
        self.assertEqual(w.created_by_id, self.dept_user.pk)

        short_rej = self._submit_valid(
            requested_start=date(2027, 2, 12),
            requested_end=date(2027, 2, 14),
        )
        self.assertEqual(short_rej.status, Work.Status.REJECTED)
        self.assertTrue(short_rej.short_notice)
        self.assertEqual(short_rej.rejection_source, Work.RejectionSource.SYSTEM)
        self.assertEqual(short_rej.rejection_reason_code, Work.RejectionReasonCode.INSUFFICIENT_NOTICE)
        self.assertIsNone(short_rej.rejected_by_id)

        short_emg = self._submit_valid(
            requested_start=date(2027, 2, 11),
            requested_end=date(2027, 2, 12),
            emergency_requested=True,
            emergency_reason="Burst main flooding street",
        )
        self.assertEqual(short_emg.status, Work.Status.PENDING)
        self.assertTrue(short_emg.short_notice)
        self.assertTrue(short_emg.emergency_requested)
        self.assertIsNotNone(short_emg.emergency_requested_at)

        before_count = Work.objects.count()
        with self.assertRaises(WorkServiceError) as ctx:
            self._submit_valid(
                requested_start=date(2027, 2, 9),
                requested_end=date(2027, 2, 12),
            )
        self.assertEqual(ctx.exception.code, "START_IN_PAST")
        self.assertEqual(Work.objects.count(), before_count)

        # F5: reject datetime and non-bool emergency_requested; reject blank/invalid inputs
        dt_now = datetime(2027, 2, 20, 9, 0, tzinfo=dt_timezone.utc)
        for bad_kwargs in (
            {"description": "   "},
            {"closure_level": "INVALID"},
            {"requested_start": date(2027, 2, 25), "requested_end": date(2027, 2, 20)},
            {"requested_start": dt_now},
            {"requested_end": dt_now},
            {"emergency_requested": "true"},
            {"emergency_requested": 1},
            {"emergency_requested": True, "emergency_reason": "  "},
        ):
            with self.subTest(bad_kwargs=bad_kwargs):
                with self.assertRaises(WorkServiceError) as err:
                    self._submit_valid(**bad_kwargs)
                self.assertEqual(err.exception.code, "VALIDATION_ERROR")

    def test_authorization_and_ownership_hiding_across_operations(self) -> None:
        for bad_user in (self.citizen_user, self.admin_user, None):
            with self.subTest(user=bad_user):
                with self.assertRaises(WorkServiceError) as ctx:
                    self._submit_valid(actor_user=bad_user)
                self.assertEqual(ctx.exception.code, "PERMISSION_DENIED")

        with self.assertRaises(WorkServiceError) as ctx:
            self._submit_valid(department_id=self.other_dept.pk)
        self.assertEqual(ctx.exception.code, "PERMISSION_DENIED")

        work = self._submit_valid()
        # Citizen/admin rejected on edit, withdraw, start, complete
        for bad_user in (self.citizen_user, self.admin_user, None):
            for fn in (
                lambda u=bad_user: edit_work(actor_user=u, work_id=work.pk, expected_version=1, description="X"),
                lambda u=bad_user: withdraw_work(actor_user=u, work_id=work.pk, expected_version=1),
                lambda u=bad_user: start_work(actor_user=u, work_id=work.pk, expected_version=1),
                lambda u=bad_user: complete_work(actor_user=u, work_id=work.pk, expected_version=1),
            ):
                with self.assertRaises(WorkServiceError) as ctx:
                    fn()
                self.assertEqual(ctx.exception.code, "PERMISSION_DENIED")
                self.assertEqual(ctx.exception.http_status, 403)

        # F6: Other department receives identical 404 NOT_FOUND for existing and nonexistent IDs
        for op_name, existing_call, missing_call in (
            (
                "edit",
                lambda: edit_work(actor_user=self.other_user, work_id=work.pk, expected_version=1, description="X"),
                lambda: edit_work(actor_user=self.other_user, work_id=999999, expected_version=1, description="X"),
            ),
            (
                "withdraw",
                lambda: withdraw_work(actor_user=self.other_user, work_id=work.pk, expected_version=1),
                lambda: withdraw_work(actor_user=self.other_user, work_id=999999, expected_version=1),
            ),
            (
                "start",
                lambda: start_work(actor_user=self.other_user, work_id=work.pk, expected_version=1),
                lambda: start_work(actor_user=self.other_user, work_id=999999, expected_version=1),
            ),
            (
                "complete",
                lambda: complete_work(actor_user=self.other_user, work_id=work.pk, expected_version=1),
                lambda: complete_work(actor_user=self.other_user, work_id=999999, expected_version=1),
            ),
        ):
            with self.subTest(op=op_name):
                with self.assertRaises(WorkServiceError) as c1:
                    existing_call()
                with self.assertRaises(WorkServiceError) as c2:
                    missing_call()
                self.assertEqual(c1.exception.code, "NOT_FOUND")
                self.assertEqual(c2.exception.code, "NOT_FOUND")
                self.assertEqual(c1.exception.http_status, 404)
                self.assertEqual(c2.exception.http_status, 404)

    def test_f1_description_only_edits_when_notice_shrinks_or_start_passes(self) -> None:
        # Submitted at TODAY=2027-02-10 with requested_start=2027-02-18 (8 days notice, valid)
        work = self._submit_valid(
            requested_start=date(2027, 2, 18),
            requested_end=date(2027, 2, 22),
        )
        self.assertFalse(work.short_notice)

        # Case 1: Notice window shrinks (TODAY advances to 2027-02-15 -> 3 days < 7)
        ConfigVersion.objects.filter(pk=1).update(demo_date_override=date(2027, 2, 15))
        edited1 = edit_work(
            actor_user=self.dept_user,
            work_id=work.pk,
            expected_version=1,
            description="Updated description inside shrunk notice window",
        )
        self.assertEqual(edited1.version, 2)
        self.assertFalse(edited1.short_notice)

        # Case 2: Requested start date has now passed (TODAY advances to 2027-02-19 > 2027-02-18)
        ConfigVersion.objects.filter(pk=1).update(demo_date_override=date(2027, 2, 19))
        edited2 = edit_work(
            actor_user=self.dept_user,
            work_id=work.pk,
            expected_version=2,
            description="Updated description after start date passed",
        )
        self.assertEqual(edited2.version, 3)

        # Changing requested_start still enforces START_IN_PAST and INSUFFICIENT_NOTICE
        with self.assertRaises(WorkServiceError) as ctx:
            edit_work(
                actor_user=self.dept_user,
                work_id=work.pk,
                expected_version=3,
                requested_start=date(2027, 2, 17),
            )
        self.assertEqual(ctx.exception.code, "START_IN_PAST")

        with self.assertRaises(WorkServiceError) as ctx:
            edit_work(
                actor_user=self.dept_user,
                work_id=work.pk,
                expected_version=3,
                requested_start=date(2027, 2, 20),
            )
        self.assertEqual(ctx.exception.code, "INSUFFICIENT_NOTICE")

    def test_edit_work_type_validation_and_non_pending_state_guards(self) -> None:
        work = self._submit_valid(emergency_requested=True, emergency_reason="Initial")
        edited = edit_work(
            actor_user=self.dept_user,
            work_id=work.pk,
            expected_version=1,
            section_id=self.section_two.pk,
            work_type_id=self.work_type_two.pk,
            closure_level=Work.ClosureLevel.FULL,
            description="Switch to resurfacing",
            emergency_requested=False,
        )
        self.assertEqual(edited.version, 2)
        self.assertEqual(edited.work_type_id, self.work_type_two.pk)
        self.assertFalse(edited.emergency_requested)

        with self.assertRaises(WorkServiceError) as ctx:
            edit_work(
                actor_user=self.dept_user,
                work_id=work.pk,
                expected_version=2,
                work_type_id=999999,
            )
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

        with self.assertRaises(WorkServiceError) as ctx:
            edit_work(
                actor_user=self.dept_user,
                work_id=work.pk,
                expected_version=2,
                emergency_requested="no",
            )
        self.assertEqual(ctx.exception.code, "VALIDATION_ERROR")

        # APPROVED and ONGOING work cannot be edited or withdrawn
        Work.objects.filter(pk=work.pk).update(
            status=Work.Status.APPROVED,
            approved_start=date(2027, 2, 20),
            approved_end=date(2027, 2, 25),
        )
        for status_val in (Work.Status.APPROVED, Work.Status.ONGOING):
            if status_val == Work.Status.ONGOING:
                Work.objects.filter(pk=work.pk).update(
                    status=Work.Status.ONGOING,
                    actual_start=date(2027, 2, 20),
                )
            with self.subTest(status=status_val):
                with self.assertRaises(WorkServiceError) as e1:
                    edit_work(actor_user=self.dept_user, work_id=work.pk, expected_version=2, description="X")
                with self.assertRaises(WorkServiceError) as e2:
                    withdraw_work(actor_user=self.dept_user, work_id=work.pk, expected_version=2)
                self.assertEqual(e1.exception.code, "INVALID_STATE")
                self.assertEqual(e2.exception.code, "INVALID_STATE")

    def test_start_and_complete_work_lifecycle_and_datetime_guards(self) -> None:
        work = self._submit_valid()
        Work.objects.filter(pk=work.pk).update(
            status=Work.Status.APPROVED,
            approved_start=date(2027, 2, 1),
            approved_end=date(2027, 2, 12),
            version=2,
        )

        # F5: datetime rejected on start_work and complete_work
        dt_val = datetime(2027, 2, 10, 9, 0, tzinfo=dt_timezone.utc)
        with self.assertRaises(WorkServiceError) as ctx:
            start_work(actor_user=self.dept_user, work_id=work.pk, expected_version=2, actual_start=dt_val)
        self.assertEqual(ctx.exception.code, "VALIDATION_ERROR")

        # START_IN_FUTURE when explicit actual_start > today
        with self.assertRaises(WorkServiceError) as ctx:
            start_work(actor_user=self.dept_user, work_id=work.pk, expected_version=2, actual_start=date(2027, 2, 11))
        self.assertEqual(ctx.exception.code, "START_IN_FUTURE")

        started = start_work(actor_user=self.dept_user, work_id=work.pk, expected_version=2)
        self.assertEqual(started.status, Work.Status.ONGOING)
        self.assertEqual(started.actual_start, TODAY)
        self.assertEqual(started.version, 3)

        with self.assertRaises(WorkServiceError) as ctx:
            complete_work(actor_user=self.dept_user, work_id=work.pk, expected_version=3, actual_end=dt_val)
        self.assertEqual(ctx.exception.code, "VALIDATION_ERROR")

        with self.assertRaises(WorkServiceError) as ctx:
            complete_work(actor_user=self.dept_user, work_id=work.pk, expected_version=3, actual_end=date(2027, 2, 11))
        self.assertEqual(ctx.exception.code, "END_IN_FUTURE")

        # Same-day completion (actual_end == actual_start == TODAY)
        completed = complete_work(
            actor_user=self.dept_user,
            work_id=work.pk,
            expected_version=3,
            actual_end=TODAY,
            closure_level=Work.ClosureLevel.NONE,
        )
        self.section.refresh_from_db()
        self.assertEqual(completed.status, Work.Status.COMPLETED)
        self.assertEqual(completed.actual_end, TODAY)
        self.assertEqual(completed.version, 4)
        self.assertEqual(self.section.occupancy_version, 1)

    def test_n1_six_regression_guards(self) -> None:
        # 1. Short-notice pending work: turning emergency_requested=False returns INSUFFICIENT_NOTICE
        short_emg = self._submit_valid(
            requested_start=date(2027, 2, 12),
            requested_end=date(2027, 2, 14),
            emergency_requested=True,
            emergency_reason="Urgent repair",
        )
        with self.assertRaises(WorkServiceError) as ctx1:
            edit_work(
                actor_user=self.dept_user,
                work_id=short_emg.pk,
                expected_version=1,
                emergency_requested=False,
            )
        self.assertEqual(ctx1.exception.code, "INSUFFICIENT_NOTICE")

        # 6. Strict boolean validation on edit independently returns VALIDATION_ERROR
        with self.assertRaises(WorkServiceError) as ctx6:
            edit_work(
                actor_user=self.dept_user,
                work_id=short_emg.pk,
                expected_version=1,
                emergency_requested="false",
            )
        self.assertEqual(ctx6.exception.code, "VALIDATION_ERROR")
        self.assertIn("emergency_requested", ctx6.exception.fields)

        # 4. Confirmed-emergency freeze rejects editing emergency fields
        now = datetime(2027, 2, 10, 12, 0, tzinfo=dt_timezone.utc)
        Work.objects.filter(pk=short_emg.pk).update(
            emergency_confirmed=True,
            emergency_confirmed_by=self.admin_user,
            emergency_confirmed_at=now,
        )
        with self.assertRaises(WorkServiceError) as ctx4:
            edit_work(
                actor_user=self.dept_user,
                work_id=short_emg.pk,
                expected_version=1,
                emergency_reason="Tampered reason",
            )
        self.assertEqual(ctx4.exception.code, "EMERGENCY_CONFIRMED_FROZEN")

        # 5. withdraw_work increments work.version
        pending_w = self._submit_valid()
        withdrawn = withdraw_work(
            actor_user=self.dept_user,
            work_id=pending_w.pk,
            expected_version=1,
            cancellation_reason="No longer needed",
        )
        self.assertEqual(withdrawn.status, Work.Status.CANCELLED)
        self.assertEqual(withdrawn.cancellation_kind, Work.CancellationKind.WITHDRAWN_PENDING)
        self.assertEqual(withdrawn.version, 2)

        # 2. start_work after effective approved end returns START_AFTER_APPROVED_END
        appr_w = self._submit_valid()
        Work.objects.filter(pk=appr_w.pk).update(
            status=Work.Status.APPROVED,
            approved_start=date(2027, 2, 1),
            approved_end=date(2027, 2, 5),
            revised_end=date(2027, 2, 9),
        )
        with self.assertRaises(WorkServiceError) as ctx2:
            start_work(actor_user=self.dept_user, work_id=appr_w.pk, expected_version=1)
        self.assertEqual(ctx2.exception.code, "START_AFTER_APPROVED_END")

        # 3. complete_work with actual_end < actual_start returns END_BEFORE_START
        Work.objects.filter(pk=appr_w.pk).update(
            status=Work.Status.ONGOING,
            revised_end=date(2027, 2, 12),
            actual_start=date(2027, 2, 8),
        )
        with self.assertRaises(WorkServiceError) as ctx3:
            complete_work(
                actor_user=self.dept_user,
                work_id=appr_w.pk,
                expected_version=1,
                actual_end=date(2027, 2, 7),
            )
        self.assertEqual(ctx3.exception.code, "END_BEFORE_START")

    def test_n2_strict_input_and_id_validation(self) -> None:
        for bad_notes in (123, ["note"], None):
            with self.subTest(bad_notes=bad_notes):
                with self.assertRaises(WorkServiceError) as ctx:
                    self._submit_valid(internal_notes=bad_notes)
                self.assertEqual(ctx.exception.code, "VALIDATION_ERROR")
                self.assertIn("internal_notes", ctx.exception.fields)

        work = self._submit_valid(internal_notes="Keep these notes")
        with self.assertRaises(WorkServiceError) as ctx:
            edit_work(
                actor_user=self.dept_user,
                work_id=work.pk,
                expected_version=1,
                internal_notes=999,
            )
        self.assertEqual(ctx.exception.code, "VALIDATION_ERROR")
        self.assertIn("internal_notes", ctx.exception.fields)
        work.refresh_from_db()
        self.assertEqual(work.internal_notes, "Keep these notes")

        for bad_reason in (123, ["reason"]):
            with self.subTest(bad_reason=bad_reason):
                with self.assertRaises(WorkServiceError) as ctx:
                    withdraw_work(
                        actor_user=self.dept_user,
                        work_id=work.pk,
                        expected_version=1,
                        cancellation_reason=bad_reason,
                    )
                self.assertEqual(ctx.exception.code, "VALIDATION_ERROR")
                self.assertIn("cancellation_reason", ctx.exception.fields)

        # Malformed IDs and versions independently rejected with VALIDATION_ERROR
        for bad_val in ("abc", 0, -5, True):
            with self.subTest(bad_val=bad_val):
                # submit_work: section_id and department_id
                with self.assertRaises(WorkServiceError) as c_sub_sec:
                    self._submit_valid(section_id=bad_val)
                self.assertEqual(c_sub_sec.exception.code, "VALIDATION_ERROR")
                self.assertIn("section_id", c_sub_sec.exception.fields)

                with self.assertRaises(WorkServiceError) as c_sub_dept:
                    self._submit_valid(department_id=bad_val)
                self.assertEqual(c_sub_dept.exception.code, "VALIDATION_ERROR")
                self.assertIn("department_id", c_sub_dept.exception.fields)

                # edit_work: work_id, expected_version, section_id, work_type_id
                with self.assertRaises(WorkServiceError) as c_ed_id:
                    edit_work(actor_user=self.dept_user, work_id=bad_val, expected_version=1, description="X")
                self.assertEqual(c_ed_id.exception.code, "VALIDATION_ERROR")
                self.assertIn("work_id", c_ed_id.exception.fields)

                with self.assertRaises(WorkServiceError) as c_ed_ver:
                    edit_work(actor_user=self.dept_user, work_id=work.pk, expected_version=bad_val, description="X")
                self.assertEqual(c_ed_ver.exception.code, "VALIDATION_ERROR")
                self.assertIn("expected_version", c_ed_ver.exception.fields)

                with self.assertRaises(WorkServiceError) as c_ed_sec:
                    edit_work(actor_user=self.dept_user, work_id=work.pk, expected_version=1, section_id=bad_val)
                self.assertEqual(c_ed_sec.exception.code, "VALIDATION_ERROR")
                self.assertIn("section_id", c_ed_sec.exception.fields)

                with self.assertRaises(WorkServiceError) as c_ed_wt:
                    edit_work(actor_user=self.dept_user, work_id=work.pk, expected_version=1, work_type_id=bad_val)
                self.assertEqual(c_ed_wt.exception.code, "VALIDATION_ERROR")
                self.assertIn("work_type_id", c_ed_wt.exception.fields)

                # withdraw_work, start_work, complete_work: work_id and expected_version
                for op_name, bad_id_call, bad_ver_call in (
                    (
                        "withdraw",
                        lambda v=bad_val: withdraw_work(actor_user=self.dept_user, work_id=v, expected_version=1),
                        lambda v=bad_val: withdraw_work(actor_user=self.dept_user, work_id=work.pk, expected_version=v),
                    ),
                    (
                        "start",
                        lambda v=bad_val: start_work(actor_user=self.dept_user, work_id=v, expected_version=1),
                        lambda v=bad_val: start_work(actor_user=self.dept_user, work_id=work.pk, expected_version=v),
                    ),
                    (
                        "complete",
                        lambda v=bad_val: complete_work(actor_user=self.dept_user, work_id=v, expected_version=1),
                        lambda v=bad_val: complete_work(actor_user=self.dept_user, work_id=work.pk, expected_version=v),
                    ),
                ):
                    with self.assertRaises(WorkServiceError) as c_id:
                        bad_id_call()
                    self.assertEqual(c_id.exception.code, "VALIDATION_ERROR", msg=op_name)
                    self.assertIn("work_id", c_id.exception.fields, msg=op_name)

                    with self.assertRaises(WorkServiceError) as c_ver:
                        bad_ver_call()
                    self.assertEqual(c_ver.exception.code, "VALIDATION_ERROR", msg=op_name)
                    self.assertIn("expected_version", c_ver.exception.fields, msg=op_name)

    @unittest.skip("Blocked on Hetav's coordination app merge (plan invalidation on edit/withdraw).")
    def test_coordination_plan_supersession_on_pending_edit_and_withdraw(self) -> None:
        pass

    @unittest.skip("Blocked on Hetav's locking.py and Hetvi's Protection PR #14 (resurfacing.on_work_completed).")
    def test_complete_work_locking_and_resurfacing_protection_integration(self) -> None:
        pass


class WorksServicePostgresAuditAndConcurrencyTest(_WorksServiceBaseMixin, TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        AuditTestCaseMixin.truncate_audit_logs()
        self.addCleanup(AuditTestCaseMixin.truncate_audit_logs)
        with audit.audited(audit.Actor.system("test_setup")):
            (
                self.dept,
                _,
                self.dept_user,
                _,
                _,
                _,
                self.section,
                _,
                self.work_type,
                _,
            ) = self._setup_works_fixtures()
        AuditTestCaseMixin.truncate_audit_logs()

    def test_real_concurrent_update_triggers_guarded_zero_row_stale_version(self) -> None:
        work = submit_work(
            actor_user=self.dept_user,
            section_id=self.section.pk,
            work_type_id=self.work_type.pk,
            requested_start=date(2027, 2, 20),
            requested_end=date(2027, 2, 25),
            closure_level=Work.ClosureLevel.PARTIAL,
            description="Concurrency target",
        )

        # Simulate a real committed version bump from another PostgreSQL session
        # after edit_work has passed its initial version check, proving the guarded UPDATE fails.
        from works import services as works_services

        real_has_short_notice = works_services.has_short_notice

        def _bump_on_second_connection(*args, **kwargs):
            with connections["default"].cursor() as cur:
                # Open a separate physical connection via psycopg to commit concurrently
                import psycopg

                db_cfg = connections["default"].settings_dict
                with psycopg.connect(
                    dbname=db_cfg["NAME"],
                    user=db_cfg["USER"],
                    password=db_cfg["PASSWORD"],
                    host=db_cfg["HOST"],
                    port=db_cfg["PORT"],
                ) as conn2:
                    with conn2.cursor() as c2:
                        c2.execute("SELECT set_config('app.actor', 'system:concurrent_peer', true)")
                        c2.execute(
                            "UPDATE works_work SET version = version + 1 WHERE id = %s",
                            [work.pk],
                        )
                    conn2.commit()
            return real_has_short_notice(*args, **kwargs)

        with patch("works.services.has_short_notice", side_effect=_bump_on_second_connection):
            with self.assertRaises(WorkServiceError) as ctx:
                edit_work(
                    actor_user=self.dept_user,
                    work_id=work.pk,
                    expected_version=1,
                    requested_start=date(2027, 2, 21),
                )
        self.assertEqual(ctx.exception.code, "STALE_VERSION")
        self.assertEqual(ctx.exception.http_status, 409)
        work.refresh_from_db()
        self.assertEqual(work.version, 2)
        self.assertEqual(work.requested_start, date(2027, 2, 20))

    def test_lifecycle_writes_audit_rows_and_rolls_back_on_error(self) -> None:
        work = submit_work(
            actor_user=self.dept_user,
            section_id=self.section.pk,
            work_type_id=self.work_type.pk,
            requested_start=date(2027, 2, 10),
            requested_end=date(2027, 2, 15),
            closure_level=Work.ClosureLevel.PARTIAL,
            description="Emergency valve",
            emergency_requested=True,
            emergency_reason="Leak",
        )
        with audit.audited(audit.Actor.system("test_approve")):
            Work.objects.filter(pk=work.pk).update(
                status=Work.Status.APPROVED,
                approved_start=date(2027, 2, 10),
                approved_end=date(2027, 2, 15),
                emergency_confirmed=True,
                emergency_confirmed_by=self.dept_user,
                emergency_confirmed_at=work.emergency_requested_at,
                version=2,
            )

        started = start_work(actor_user=self.dept_user, work_id=work.pk, expected_version=2)
        self.assertEqual(started.version, 3)

        # Simulated mid-transaction failure during RoadSection bump -> Work update must roll back
        with patch("works.services.RoadSection.objects") as mock_qs:
            mock_qs.filter.return_value.update.side_effect = OperationalError("simulated failure")
            with self.assertRaises(OperationalError):
                complete_work(actor_user=self.dept_user, work_id=work.pk, expected_version=3)

        work.refresh_from_db()
        self.section.refresh_from_db()
        self.assertEqual(work.status, Work.Status.ONGOING)
        self.assertEqual(work.version, 3)
        self.assertEqual(self.section.occupancy_version, 0)

        completed = complete_work(actor_user=self.dept_user, work_id=work.pk, expected_version=3)
        self.assertEqual(completed.version, 4)
        self.section.refresh_from_db()
        self.assertEqual(self.section.occupancy_version, 1)

        with connections["default"].cursor() as cur:
            cur.execute(
                "SELECT table_name, operation, record_id, actor "
                "FROM public.audit_log WHERE table_name IN ('works_work', 'roads_roadsection') "
                "ORDER BY id"
            )
            rows = cur.fetchall()
        expected_actor = f"user:{self.dept_user.pk}"
        self.assertIn(("works_work", "INSERT", work.pk, expected_actor), rows)
        self.assertIn(("works_work", "UPDATE", work.pk, expected_actor), rows)
        self.assertIn(("roads_roadsection", "UPDATE", self.section.pk, expected_actor), rows)

    def test_lock_timeout_maps_to_lock_conflict(self) -> None:
        class _FakePgCause(Exception):
            sqlstate = "55P03"

        err = OperationalError("canceling statement due to lock timeout")
        err.__cause__ = _FakePgCause()

        with patch("works.services.Work.objects") as mock_qs:
            mock_qs.filter.return_value.first.side_effect = err
            with self.assertRaises(WorkServiceError) as ctx:
                withdraw_work(actor_user=self.dept_user, work_id=1, expected_version=1)
        self.assertEqual(ctx.exception.code, "LOCK_CONFLICT")
        self.assertEqual(ctx.exception.http_status, 409)
