"""Unit tests for shared frozen contracts in `core/contracts.py`."""
from datetime import date, datetime, timezone
import unittest

from core.contracts import (
    ConflictItem,
    DateRange,
    PolicyConfig,
    SectionHistory,
    ValidationResult,
    WorkSnapshot,
    WorkTypeInfo,
)


def _excavation_type() -> WorkTypeInfo:
    return WorkTypeInfo(work_type_id=1, code="EXCAVATION", resurfaces=False, excavates=True)


class ContractsTests(unittest.TestCase):
    def test_work_type_info_validation_and_immutability(self) -> None:
        wt = WorkTypeInfo(work_type_id=2, code="MAINT", resurfaces=False, excavates=False)
        self.assertEqual(wt.code, "MAINT")
        with self.assertRaises(AttributeError):
            wt.excavates = True  # type: ignore[misc]
        for bad_id in (0, -1, True):
            with self.assertRaises(ValueError):
                WorkTypeInfo(work_type_id=bad_id, code="X", resurfaces=False, excavates=True)
        with self.assertRaises(ValueError):
            WorkTypeInfo(work_type_id=1, code="   ", resurfaces=False, excavates=True)

    def test_date_range_validation_and_hashability(self) -> None:
        same_day = DateRange(date(2026, 5, 1), date(2026, 5, 1))
        self.assertEqual(hash(same_day), hash(DateRange(date(2026, 5, 1), date(2026, 5, 1))))
        with self.assertRaises(ValueError):
            DateRange(date(2026, 5, 5), date(2026, 5, 1))
        with self.assertRaises(ValueError):
            DateRange(datetime(2026, 5, 1, 0, 0), date(2026, 5, 2))  # type: ignore[arg-type]

    def test_work_snapshot_valid_statuses(self) -> None:
        wt = _excavation_type()
        pending = WorkSnapshot(
            work_id=None,
            section_id=1,
            department_id=1,
            work_type=wt,
            status="PENDING",
            closure_level="PARTIAL",
            requested_start=date(2026, 8, 10),
            requested_end=date(2026, 8, 12),
            submitted_at=datetime(2026, 8, 1, 9, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(pending.status, "PENDING")

        ongoing = WorkSnapshot(
            work_id=10,
            section_id=1,
            department_id=2,
            work_type=wt,
            status="ONGOING",
            closure_level="FULL",
            requested_start=date(2026, 8, 1),
            requested_end=date(2026, 8, 5),
            approved_start=date(2026, 8, 1),
            approved_end=date(2026, 8, 5),
            revised_end=date(2026, 8, 7),
            actual_start=date(2026, 8, 2),
        )
        self.assertEqual(ongoing.revised_end, date(2026, 8, 7))

        completed = WorkSnapshot(
            work_id=11,
            section_id=1,
            department_id=2,
            work_type=wt,
            status="COMPLETED",
            closure_level="NONE",
            requested_start=date(2026, 8, 1),
            requested_end=date(2026, 8, 5),
            approved_start=date(2026, 8, 1),
            approved_end=date(2026, 8, 5),
            actual_start=date(2026, 8, 1),
            actual_end=date(2026, 8, 6),
        )
        self.assertEqual(completed.actual_end, date(2026, 8, 6))

        cancelled_approved = WorkSnapshot(
            work_id=12,
            section_id=1,
            department_id=2,
            work_type=wt,
            status="CANCELLED",
            closure_level="NONE",
            requested_start=date(2026, 8, 1),
            requested_end=date(2026, 8, 5),
            approved_start=date(2026, 8, 1),
            approved_end=date(2026, 8, 5),
            cancellation_kind="CANCELLED_APPROVED",
        )
        self.assertEqual(cancelled_approved.cancellation_kind, "CANCELLED_APPROVED")

    def test_work_snapshot_rejects_invalid_invariants(self) -> None:
        wt = _excavation_type()
        # Naive submitted_at
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=1,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="PENDING",
                closure_level="NONE",
                requested_start=date(2026, 8, 10),
                requested_end=date(2026, 8, 12),
                submitted_at=datetime(2026, 8, 1, 9, 0),
            )
        # PENDING with approved_start
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=1,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="PENDING",
                closure_level="NONE",
                requested_start=date(2026, 8, 10),
                requested_end=date(2026, 8, 12),
                approved_start=date(2026, 8, 10),
            )
        # ONGOING with actual_start > effective_end (W3)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=2,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="ONGOING",
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                approved_start=date(2026, 8, 1),
                approved_end=date(2026, 8, 5),
                actual_start=date(2026, 8, 6),
            )
        # revised_end <= approved_end (W4)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=3,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="APPROVED",
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                approved_start=date(2026, 8, 1),
                approved_end=date(2026, 8, 5),
                revised_end=date(2026, 8, 5),
            )
        # emergency_confirmed without emergency_requested (W8)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=4,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="PENDING",
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                emergency_confirmed=True,
            )
        # emergency_requested with blank reason (W7)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=5,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="PENDING",
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                emergency_requested=True,
                emergency_reason="   ",
            )
        # requested_start > requested_end (W1)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=6,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="PENDING",
                closure_level="NONE",
                requested_start=date(2026, 8, 10),
                requested_end=date(2026, 8, 5),
            )
        # datetime passed where calendar date is required
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=7,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="PENDING",
                closure_level="NONE",
                requested_start=datetime(2026, 8, 1, 9, 0),  # type: ignore[arg-type]
                requested_end=date(2026, 8, 5),
            )
        # REJECTED with approved_start (W2)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=8,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="REJECTED",
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                approved_start=date(2026, 8, 1),
            )
        # ONGOING with actual_start < approved_start or actual_end set (W3)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=9,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="ONGOING",
                closure_level="NONE",
                requested_start=date(2026, 8, 2),
                requested_end=date(2026, 8, 5),
                approved_start=date(2026, 8, 2),
                approved_end=date(2026, 8, 5),
                actual_start=date(2026, 8, 1),
            )
        # COMPLETED with actual_start > actual_end (W3)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=10,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="COMPLETED",
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                approved_start=date(2026, 8, 1),
                approved_end=date(2026, 8, 5),
                actual_start=date(2026, 8, 4),
                actual_end=date(2026, 8, 3),
            )
        # CANCELLED WITHDRAWN_PENDING with approved dates (W2/W5)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=11,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="CANCELLED",
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                approved_start=date(2026, 8, 1),
                approved_end=date(2026, 8, 5),
                cancellation_kind="WITHDRAWN_PENDING",
            )
        # CANCELLED CANCELLED_APPROVED missing approved dates (W2/W5)
        with self.assertRaises(ValueError):
            WorkSnapshot(
                work_id=12,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="CANCELLED",
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                cancellation_kind="CANCELLED_APPROVED",
            )

    def test_section_history_and_policy_config(self) -> None:
        sh = SectionHistory(section_id=3, last_resurfaced_date=date(2025, 1, 1))
        self.assertEqual(sh.section_id, 3)
        with self.assertRaises(ValueError):
            SectionHistory(section_id=0)

        cfg = PolicyConfig()
        self.assertEqual((cfg.min_notice_days, cfg.resurfacing_protection_years, cfg.plan_response_deadline_days), (7, 2, 3))
        for bad in (-1, True):
            with self.assertRaises(ValueError):
                PolicyConfig(min_notice_days=bad)

    def test_validation_result_outcomes(self) -> None:
        ok = ValidationResult(outcome="ACCEPTED", computed_end=date(2026, 8, 12))
        self.assertIsNone(ok.reason_code)

        stored = ValidationResult(
            outcome="STORED_REJECTED",
            reason_code="INSUFFICIENT_NOTICE",
            computed_end=date(2026, 8, 12),
            short_notice=True,
        )
        self.assertTrue(stored.short_notice)

        invalid = ValidationResult(outcome="INVALID_NO_RECORD", reason_code="START_IN_PAST")
        self.assertEqual(invalid.reason_code, "START_IN_PAST")

        with self.assertRaises(ValueError):
            ValidationResult(outcome="ACCEPTED", reason_code="START_IN_PAST")
        with self.assertRaises(ValueError):
            ValidationResult(outcome="STORED_REJECTED", reason_code="START_IN_PAST", short_notice=True, computed_end=date(2026, 8, 12))
        with self.assertRaises(ValueError):
            ValidationResult(outcome="INVALID_NO_RECORD", reason_code=None)
        with self.assertRaises(ValueError):
            ValidationResult(outcome="ACCEPTED", computed_end=datetime(2026, 8, 12, 0, 0))  # type: ignore[arg-type]

    def test_conflict_item_validation(self) -> None:
        overlap = DateRange(date(2026, 6, 3), date(2026, 6, 5))
        item = ConflictItem(
            section_id=10,
            work_a_id=1,
            work_b_id=2,
            work_a_status="PENDING",
            work_b_status="APPROVED",
            overlap_range=overlap,
            need_code="DATE_CLASH_APPROVED",
        )
        self.assertEqual(item.need_code, "DATE_CLASH_APPROVED")
        with self.assertRaises(ValueError):
            ConflictItem(
                section_id=10,
                work_a_id=2,
                work_b_id=2,
                work_a_status="PENDING",
                work_b_status="PENDING",
                overlap_range=overlap,
                need_code="DATE_CLASH_PENDING",
            )
        with self.assertRaises(ValueError):
            ConflictItem(
                section_id=10,
                work_a_id=1,
                work_b_id=2,
                work_a_status="PENDING",
                work_b_status="PENDING",
                overlap_range=overlap,
                need_code="INVALID_CODE",  # type: ignore[arg-type]
            )
