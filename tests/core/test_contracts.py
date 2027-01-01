"""Unit tests for shared frozen contracts in `core/contracts.py`."""
from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timezone
import re
import unittest

from core.contracts import (
    ConflictItem,
    DateRange,
    PolicyConfig,
    ProtectionFinding,
    ProtectionResult,
    SectionHistory,
    ValidationResult,
    WorkSnapshot,
    WorkTypeInfo,
)


def _excavation_type() -> WorkTypeInfo:
    return WorkTypeInfo(work_type_id=1, code="EXCAVATION", resurfaces=False, excavates=True)


def _snapshot(**overrides: object) -> WorkSnapshot:
    """Build a PENDING WorkSnapshot; ``overrides`` replace or add any field."""
    fields: dict[str, object] = dict(
        work_id=1,
        section_id=1,
        department_id=1,
        work_type=_excavation_type(),
        status="PENDING",
        closure_level="NONE",
        requested_start=date(2026, 8, 1),
        requested_end=date(2026, 8, 5),
    )
    fields.update(overrides)
    return WorkSnapshot(**fields)  # type: ignore[arg-type]


# Values that are not valid members of any enum-like field. The unhashable ones
# (list, dict) would raise TypeError from a plain set-membership check.
_BAD_ENUM_VALUES = (None, 5, 1.5, [], {}, ["PENDING"], ("PENDING",), b"PENDING", "", "pending")


class ContractsTests(unittest.TestCase):
    def test_work_type_info_validation_and_immutability(self) -> None:
        wt = WorkTypeInfo(work_type_id=2, code="MAINT", resurfaces=False, excavates=False)
        self.assertEqual(wt.code, "MAINT")
        with self.assertRaises(AttributeError):
            wt.excavates = True  # type: ignore[misc]
        for bad_id in (0, -1, True):
            with self.assertRaisesRegex(ValueError, r"work_type_id must be a positive integer"):
                WorkTypeInfo(work_type_id=bad_id, code="X", resurfaces=False, excavates=True)
        with self.assertRaisesRegex(ValueError, r"code must be a non-blank string"):
            WorkTypeInfo(work_type_id=1, code="   ", resurfaces=False, excavates=True)

    def test_date_range_validation_and_hashability(self) -> None:
        same_day = DateRange(date(2026, 5, 1), date(2026, 5, 1))
        self.assertEqual(hash(same_day), hash(DateRange(date(2026, 5, 1), date(2026, 5, 1))))
        with self.assertRaisesRegex(ValueError, r"must be <= end_date"):
            DateRange(date(2026, 5, 5), date(2026, 5, 1))
        with self.assertRaisesRegex(ValueError, r"start_date must be a calendar date"):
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
        with self.assertRaisesRegex(ValueError, r"submitted_at must be a timezone-aware datetime"):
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
        with self.assertRaisesRegex(ValueError, r"PENDING work must not have"):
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
        with self.assertRaisesRegex(ValueError, r"ONGOING actual_start must lie within"):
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
        with self.assertRaisesRegex(ValueError, r"revised_end requires approved_end and revised_end > approved_end"):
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
        with self.assertRaisesRegex(ValueError, r"emergency_confirmed requires emergency_requested"):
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
        with self.assertRaisesRegex(ValueError, r"non-blank emergency_reason"):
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
        with self.assertRaisesRegex(ValueError, r"requested_start must be <= requested_end"):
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
        with self.assertRaisesRegex(ValueError, r"requested_start must be a calendar date"):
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
        # REJECTED with a complete approved window (W2). Both dates are given so
        # only the REJECTED rule (not the CANCELLED half-set rule) can reject it.
        with self.assertRaisesRegex(ValueError, r"REJECTED work must not have"):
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
                approved_end=date(2026, 8, 5),
            )
        # ONGOING with actual_start < approved_start or actual_end set (W3)
        with self.assertRaisesRegex(ValueError, r"ONGOING actual_start must lie within"):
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
        with self.assertRaisesRegex(ValueError, r"actual_start must be <= actual_end"):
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
        with self.assertRaisesRegex(ValueError, r"WITHDRAWN_PENDING work must not have approved dates"):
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
        with self.assertRaisesRegex(ValueError, r"CANCELLED_APPROVED work requires approved_start and approved_end"):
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
        with self.assertRaisesRegex(ValueError, r"section_id must be a positive integer"):
            SectionHistory(section_id=0)

        cfg = PolicyConfig()
        self.assertEqual((cfg.min_notice_days, cfg.resurfacing_protection_years, cfg.plan_response_deadline_days), (7, 2, 3))
        for bad in (-1, True):
            with self.assertRaisesRegex(ValueError, r"min_notice_days must be a non-negative integer"):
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

        with self.assertRaisesRegex(ValueError, r"ACCEPTED outcome must have reason_code=None"):
            ValidationResult(outcome="ACCEPTED", reason_code="START_IN_PAST")
        with self.assertRaisesRegex(ValueError, r"STORED_REJECTED requires reason_code"):
            ValidationResult(outcome="STORED_REJECTED", reason_code="START_IN_PAST", short_notice=True, computed_end=date(2026, 8, 12))
        with self.assertRaisesRegex(ValueError, r"INVALID_NO_RECORD requires a non-None reason_code"):
            ValidationResult(outcome="INVALID_NO_RECORD", reason_code=None)
        with self.assertRaisesRegex(ValueError, r"computed_end must be a calendar date"):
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
        with self.assertRaisesRegex(ValueError, r"must be < work_b_id"):
            ConflictItem(
                section_id=10,
                work_a_id=2,
                work_b_id=2,
                work_a_status="PENDING",
                work_b_status="PENDING",
                overlap_range=overlap,
                need_code="DATE_CLASH_PENDING",
            )
        with self.assertRaisesRegex(ValueError, r"Unsupported need_code"):
            ConflictItem(
                section_id=10,
                work_a_id=1,
                work_b_id=2,
                work_a_status="PENDING",
                work_b_status="PENDING",
                overlap_range=overlap,
                need_code="INVALID_CODE",  # type: ignore[arg-type]
            )

    def test_work_snapshot_status_specific_invalid_combinations(self) -> None:
        d = date
        approved = {"approved_start": d(2026, 8, 1), "approved_end": d(2026, 8, 5)}
        ongoing = {**approved, "actual_start": d(2026, 8, 2)}
        completed = {**ongoing, "actual_end": d(2026, 8, 3)}
        pending_msg = "work must not have approved, actual, or cancellation_kind fields"
        w4_msg = "revised_end requires approved_end and revised_end > approved_end"
        inverted_msg = "approved_start must be <= approved_end"
        no_actual_msg = "APPROVED work must not have actual dates or cancellation_kind"
        cases = (
            # (label, status, extra fields, rule message that must be raised)
            ("PENDING approved_end", "PENDING", {"approved_end": d(2026, 8, 5)}, pending_msg),
            ("PENDING actual_start", "PENDING", {"actual_start": d(2026, 8, 1)}, pending_msg),
            ("PENDING actual_end", "PENDING", {"actual_end": d(2026, 8, 5)}, pending_msg),
            ("PENDING cancellation_kind", "PENDING", {"cancellation_kind": "WITHDRAWN_PENDING"}, pending_msg),
            ("PENDING revised_end", "PENDING", {"revised_end": d(2026, 8, 9)}, w4_msg),
            ("REJECTED approved_end", "REJECTED", {"approved_end": d(2026, 8, 5)}, pending_msg),
            ("REJECTED actual_start", "REJECTED", {"actual_start": d(2026, 8, 1)}, pending_msg),
            ("REJECTED actual_end", "REJECTED", {"actual_end": d(2026, 8, 5)}, pending_msg),
            ("REJECTED cancellation_kind", "REJECTED", {"cancellation_kind": "CANCELLED_APPROVED"}, pending_msg),
            ("REJECTED revised_end", "REJECTED", {"revised_end": d(2026, 8, 9)}, w4_msg),
            ("APPROVED only approved_end", "APPROVED", {"approved_end": d(2026, 8, 5)}, "APPROVED work requires"),
            ("APPROVED only approved_start", "APPROVED", {"approved_start": d(2026, 8, 1)}, "APPROVED work requires"),
            ("APPROVED no approved dates", "APPROVED", {}, "APPROVED work requires"),
            ("APPROVED inverted window", "APPROVED", {"approved_start": d(2026, 8, 6), "approved_end": d(2026, 8, 5)}, inverted_msg),
            ("APPROVED actual_start", "APPROVED", {**approved, "actual_start": d(2026, 8, 2)}, no_actual_msg),
            ("APPROVED actual_end", "APPROVED", {**approved, "actual_end": d(2026, 8, 3)}, no_actual_msg),
            ("APPROVED cancellation_kind", "APPROVED", {**approved, "cancellation_kind": "CANCELLED_APPROVED"}, no_actual_msg),
            ("APPROVED revised_end before approved_end", "APPROVED", {**approved, "revised_end": d(2026, 8, 4)}, w4_msg),
            ("ONGOING no actual_start", "ONGOING", dict(approved), "ONGOING work requires"),
            ("ONGOING no approved_start", "ONGOING", {"approved_end": d(2026, 8, 5), "actual_start": d(2026, 8, 2)}, "ONGOING work requires"),
            ("ONGOING no approved_end", "ONGOING", {"approved_start": d(2026, 8, 1), "actual_start": d(2026, 8, 2)}, "ONGOING work requires"),
            ("ONGOING actual_start after revised end", "ONGOING", {**approved, "revised_end": d(2026, 8, 8), "actual_start": d(2026, 8, 9)}, "ONGOING actual_start must lie within"),
            ("ONGOING actual_end", "ONGOING", {**ongoing, "actual_end": d(2026, 8, 3)}, "ONGOING work must not have actual_end or cancellation_kind"),
            ("ONGOING cancellation_kind", "ONGOING", {**ongoing, "cancellation_kind": "CANCELLED_APPROVED"}, "ONGOING work must not have actual_end or cancellation_kind"),
            ("ONGOING inverted window", "ONGOING", {"approved_start": d(2026, 8, 6), "approved_end": d(2026, 8, 5), "actual_start": d(2026, 8, 5)}, inverted_msg),
            ("COMPLETED no actual_end", "COMPLETED", dict(ongoing), "COMPLETED work requires"),
            ("COMPLETED no actual_start", "COMPLETED", {**approved, "actual_end": d(2026, 8, 3)}, "COMPLETED work requires"),
            ("COMPLETED no approved_start", "COMPLETED", {"approved_end": d(2026, 8, 5), "actual_start": d(2026, 8, 2), "actual_end": d(2026, 8, 3)}, "COMPLETED work requires"),
            ("COMPLETED actual_start before approved_start", "COMPLETED", {**completed, "approved_start": d(2026, 8, 3), "actual_start": d(2026, 8, 2)}, "COMPLETED actual_start must lie within"),
            ("COMPLETED actual_start after revised end", "COMPLETED", {**approved, "revised_end": d(2026, 8, 8), "actual_start": d(2026, 8, 9), "actual_end": d(2026, 8, 10)}, "COMPLETED actual_start must lie within"),
            ("COMPLETED cancellation_kind", "COMPLETED", {**completed, "cancellation_kind": "CANCELLED_APPROVED"}, "COMPLETED work must not have cancellation_kind"),
            ("COMPLETED inverted window", "COMPLETED", {"approved_start": d(2026, 8, 6), "approved_end": d(2026, 8, 5), "actual_start": d(2026, 8, 5), "actual_end": d(2026, 8, 6)}, inverted_msg),
            ("CANCELLED actual_start", "CANCELLED", {"cancellation_kind": "WITHDRAWN_PENDING", "actual_start": d(2026, 8, 1)}, "CANCELLED work must not have actual_start or actual_end"),
            ("CANCELLED actual_end", "CANCELLED", {"cancellation_kind": "WITHDRAWN_PENDING", "actual_end": d(2026, 8, 5)}, "CANCELLED work must not have actual_start or actual_end"),
            ("WITHDRAWN_PENDING approved_end only", "CANCELLED", {"cancellation_kind": "WITHDRAWN_PENDING", "approved_end": d(2026, 8, 5)}, "WITHDRAWN_PENDING work must not have approved dates"),
            ("WITHDRAWN_PENDING revised_end", "CANCELLED", {"cancellation_kind": "WITHDRAWN_PENDING", "revised_end": d(2026, 8, 9)}, w4_msg),
            ("CANCELLED_APPROVED only approved_start", "CANCELLED", {"cancellation_kind": "CANCELLED_APPROVED", "approved_start": d(2026, 8, 1)}, "CANCELLED_APPROVED work requires"),
            ("CANCELLED_APPROVED inverted window", "CANCELLED", {"cancellation_kind": "CANCELLED_APPROVED", "approved_start": d(2026, 8, 6), "approved_end": d(2026, 8, 5)}, inverted_msg),
            ("CANCELLED (no kind) only approved_start", "CANCELLED", {"approved_start": d(2026, 8, 1)}, "must both be set or both None"),
            ("CANCELLED (no kind) only approved_end", "CANCELLED", {"approved_end": d(2026, 8, 5)}, "must both be set or both None"),
            ("CANCELLED (no kind) inverted window", "CANCELLED", {"approved_start": d(2026, 8, 6), "approved_end": d(2026, 8, 5)}, inverted_msg),
        )
        for label, status, fields, message in cases:
            with self.subTest(label):
                with self.assertRaisesRegex(ValueError, re.escape(message)):
                    _snapshot(status=status, **fields)

    def test_work_snapshot_valid_boundary_combinations(self) -> None:
        d = date
        approved = {"approved_start": d(2026, 8, 1), "approved_end": d(2026, 8, 5)}
        cases = (
            ("APPROVED single-day window", "APPROVED", {"approved_start": d(2026, 8, 3), "approved_end": d(2026, 8, 3)}),
            ("APPROVED differs from requested", "APPROVED", {"approved_start": d(2026, 8, 9), "approved_end": d(2026, 8, 12)}),
            ("ONGOING actual_start == approved_start", "ONGOING", {**approved, "actual_start": d(2026, 8, 1)}),
            ("ONGOING actual_start == approved_end", "ONGOING", {**approved, "actual_start": d(2026, 8, 5)}),
            ("ONGOING actual_start inside extension", "ONGOING", {**approved, "revised_end": d(2026, 8, 8), "actual_start": d(2026, 8, 7)}),
            ("COMPLETED actual_start == actual_end", "COMPLETED", {**approved, "actual_start": d(2026, 8, 2), "actual_end": d(2026, 8, 2)}),
            ("COMPLETED overruns approved_end", "COMPLETED", {**approved, "actual_start": d(2026, 8, 2), "actual_end": d(2026, 9, 1)}),
            ("CANCELLED without kind", "CANCELLED", {}),
            ("CANCELLED without kind but approved window", "CANCELLED", dict(approved)),
            ("CANCELLED_APPROVED with revised_end", "CANCELLED", {"cancellation_kind": "CANCELLED_APPROVED", "revised_end": d(2026, 8, 9), **approved}),
        )
        for label, status, fields in cases:
            with self.subTest(label):
                snapshot = _snapshot(status=status, **fields)
                self.assertEqual(snapshot.status, status)

    def test_work_snapshot_identity_and_type_validation(self) -> None:
        for field in ("work_id", "section_id", "department_id"):
            for bad in (True, False, 0, -1, 1.0, "1"):
                with self.subTest(field=field, bad=bad):
                    with self.assertRaisesRegex(ValueError, f"{field} must be a positive integer"):
                        _snapshot(**{field: bad})
        for field in ("section_id", "department_id"):
            with self.subTest(field=field, bad=None):
                with self.assertRaisesRegex(ValueError, f"{field} must be a positive integer"):
                    _snapshot(**{field: None})
        self.assertIsNone(_snapshot(work_id=None).work_id)
        for bad in (None, 1, "EXCAVATION", {"work_type_id": 1}):
            with self.subTest(work_type=bad):
                with self.assertRaisesRegex(ValueError, "work_type must be a WorkTypeInfo instance"):
                    _snapshot(work_type=bad)

    def test_work_snapshot_date_fields_must_be_calendar_dates(self) -> None:
        valid_completed = {
            "status": "COMPLETED",
            "approved_start": date(2026, 8, 1),
            "approved_end": date(2026, 8, 5),
            "revised_end": date(2026, 8, 9),
            "actual_start": date(2026, 8, 2),
            "actual_end": date(2026, 8, 6),
        }
        self.assertEqual(_snapshot(**valid_completed).status, "COMPLETED")
        fields = (
            "requested_start", "requested_end", "approved_start", "approved_end",
            "revised_end", "actual_start", "actual_end",
        )
        for field in fields:
            for bad in (datetime(2026, 8, 3, 0, 0), "2026-08-03", 20260803):
                with self.subTest(field=field, bad=bad):
                    with self.assertRaisesRegex(ValueError, f"{field} must be a calendar date"):
                        _snapshot(**{**valid_completed, field: bad})
        for field in ("requested_start", "requested_end"):
            with self.subTest(field=field, bad=None):
                with self.assertRaisesRegex(ValueError, f"{field} must be a calendar date"):
                    _snapshot(**{field: None})
        for bad in (date(2026, 8, 1), "2026-08-01", datetime(2026, 8, 1, 9, 0)):
            with self.subTest(submitted_at=bad):
                with self.assertRaisesRegex(ValueError, "submitted_at must be a timezone-aware datetime"):
                    _snapshot(submitted_at=bad)

    def test_work_snapshot_emergency_field_validation(self) -> None:
        for bad in (1, 0, None, "yes"):
            with self.subTest(emergency_requested=bad):
                with self.assertRaisesRegex(ValueError, "emergency_requested must be a bool"):
                    _snapshot(emergency_requested=bad, emergency_reason="Burst main")
            with self.subTest(emergency_confirmed=bad):
                with self.assertRaisesRegex(ValueError, "emergency_confirmed must be a bool"):
                    _snapshot(emergency_requested=True, emergency_reason="Burst main", emergency_confirmed=bad)
        for bad_reason in (None, 5, "", "  \t"):
            with self.subTest(emergency_reason=bad_reason):
                with self.assertRaisesRegex(ValueError, "emergency_requested requires a non-blank emergency_reason"):
                    _snapshot(emergency_requested=True, emergency_reason=bad_reason)
        confirmed = _snapshot(emergency_requested=True, emergency_reason="Burst main", emergency_confirmed=True)
        self.assertTrue(confirmed.emergency_confirmed)

    def test_enum_like_fields_raise_value_error_not_type_error(self) -> None:
        overlap = DateRange(date(2026, 6, 3), date(2026, 6, 5))
        for bad in _BAD_ENUM_VALUES:
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "Unsupported status"):
                    _snapshot(status=bad)
                with self.assertRaisesRegex(ValueError, "Unsupported closure_level"):
                    _snapshot(closure_level=bad)
                with self.assertRaisesRegex(ValueError, "Unsupported outcome"):
                    ValidationResult(outcome=bad)  # type: ignore[arg-type]
                for field in ("work_a_status", "work_b_status", "need_code"):
                    kwargs = dict(
                        section_id=10,
                        work_a_id=1,
                        work_b_id=2,
                        work_a_status="PENDING",
                        work_b_status="PENDING",
                        overlap_range=overlap,
                        need_code="DATE_CLASH_PENDING",
                    )
                    kwargs[field] = bad
                    with self.assertRaisesRegex(ValueError, f"Unsupported {field}"):
                        ConflictItem(**kwargs)  # type: ignore[arg-type]
                if bad is not None:
                    with self.assertRaisesRegex(ValueError, "Unsupported cancellation_kind"):
                        _snapshot(status="CANCELLED", cancellation_kind=bad)
                    with self.assertRaisesRegex(ValueError, "Unsupported reason_code"):
                        ValidationResult(outcome="INVALID_NO_RECORD", reason_code=bad)  # type: ignore[arg-type]

    def test_validation_result_message_must_be_string(self) -> None:
        self.assertEqual(ValidationResult(outcome="ACCEPTED").message, "")
        self.assertEqual(ValidationResult(outcome="ACCEPTED", message="Looks fine").message, "Looks fine")
        for bad in (None, 5, b"text", ["text"]):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "message must be a string"):
                    ValidationResult(outcome="ACCEPTED", message=bad)  # type: ignore[arg-type]
                with self.assertRaisesRegex(ValueError, "message must be a string"):
                    ValidationResult(outcome="INVALID_NO_RECORD", reason_code="START_IN_PAST", message=bad)  # type: ignore[arg-type]

    def test_validation_result_outcome_rules_and_field_types(self) -> None:
        end = date(2026, 8, 12)
        cases = (
            ("STORED_REJECTED without short_notice", dict(outcome="STORED_REJECTED", reason_code="INSUFFICIENT_NOTICE", computed_end=end), "requires short_notice=True"),
            ("STORED_REJECTED without computed_end", dict(outcome="STORED_REJECTED", reason_code="INSUFFICIENT_NOTICE", short_notice=True), "requires computed_end"),
            ("INVALID_NO_RECORD with computed_end", dict(outcome="INVALID_NO_RECORD", reason_code="START_IN_PAST", computed_end=end), "must have computed_end=None"),
            ("INVALID_NO_RECORD with short_notice", dict(outcome="INVALID_NO_RECORD", reason_code="START_IN_PAST", short_notice=True), "must have short_notice=False"),
            ("unknown reason_code", dict(outcome="INVALID_NO_RECORD", reason_code="BOGUS"), "Unsupported reason_code"),
            ("non-bool short_notice", dict(outcome="ACCEPTED", short_notice=1), "short_notice must be a bool"),
            ("string computed_end", dict(outcome="ACCEPTED", computed_end="2026-08-12"), "computed_end must be a calendar date"),
        )
        for label, kwargs, message in cases:
            with self.subTest(label):
                with self.assertRaisesRegex(ValueError, re.escape(message)):
                    ValidationResult(**kwargs)  # type: ignore[arg-type]

    def test_conflict_item_id_and_range_validation(self) -> None:
        overlap = DateRange(date(2026, 6, 3), date(2026, 6, 5))
        base = dict(
            section_id=10,
            work_a_id=1,
            work_b_id=2,
            work_a_status="PENDING",
            work_b_status="PENDING",
            overlap_range=overlap,
            need_code="DATE_CLASH_PENDING",
        )
        for field in ("section_id", "work_a_id", "work_b_id"):
            for bad in (True, False, 0, -1, 1.0, "1", None):
                with self.subTest(field=field, bad=bad):
                    with self.assertRaisesRegex(ValueError, f"{field} must be a positive integer"):
                        ConflictItem(**{**base, field: bad})  # type: ignore[arg-type]
        for bad in (None, (date(2026, 6, 3), date(2026, 6, 5)), "2026-06-03"):
            with self.subTest(overlap_range=bad):
                with self.assertRaisesRegex(ValueError, "overlap_range must be a DateRange instance"):
                    ConflictItem(**{**base, "overlap_range": bad})  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "must be < work_b_id"):
            ConflictItem(**{**base, "work_a_id": 3, "work_b_id": 2})  # type: ignore[arg-type]

    def test_supporting_contract_type_validation(self) -> None:
        for bad in (1, None, "x"):
            with self.subTest(resurfaces=bad):
                with self.assertRaisesRegex(ValueError, "resurfaces must be a bool"):
                    WorkTypeInfo(work_type_id=1, code="X", resurfaces=bad, excavates=True)  # type: ignore[arg-type]
            with self.subTest(excavates=bad):
                with self.assertRaisesRegex(ValueError, "excavates must be a bool"):
                    WorkTypeInfo(work_type_id=1, code="X", resurfaces=False, excavates=bad)  # type: ignore[arg-type]
        for bad in (5, None):
            with self.subTest(code=bad):
                with self.assertRaisesRegex(ValueError, "code must be a non-blank string"):
                    WorkTypeInfo(work_type_id=1, code=bad, resurfaces=False, excavates=True)  # type: ignore[arg-type]
        for bad in (date(2025, 1, 1).isoformat(), datetime(2025, 1, 1, 0, 0), 2025):
            with self.subTest(last_resurfaced_date=bad):
                with self.assertRaisesRegex(ValueError, "last_resurfaced_date must be a calendar date"):
                    SectionHistory(section_id=1, last_resurfaced_date=bad)  # type: ignore[arg-type]
        for bad in (True, -1, 1.0, "1", None):
            with self.subTest(section_id=bad):
                with self.assertRaisesRegex(ValueError, "section_id must be a positive integer"):
                    SectionHistory(section_id=bad)  # type: ignore[arg-type]
        for field in ("min_notice_days", "resurfacing_protection_years", "plan_response_deadline_days"):
            for bad in (-1, True, 1.5, "1", None):
                with self.subTest(field=field, bad=bad):
                    with self.assertRaisesRegex(ValueError, f"{field} must be a non-negative integer"):
                        PolicyConfig(**{field: bad})  # type: ignore[arg-type]
            self.assertEqual(getattr(PolicyConfig(**{field: 0}), field), 0)
        for start, end in (("a", date(2026, 1, 2)), (date(2026, 1, 1), "b"), (None, date(2026, 1, 2)), (date(2026, 1, 1), datetime(2026, 1, 2, 0, 0))):
            with self.subTest(start=start, end=end):
                with self.assertRaisesRegex(ValueError, "must be a calendar date"):
                    DateRange(start, end)  # type: ignore[arg-type]

    def test_protection_finding_valid_and_derived_properties(self) -> None:
        anchor = date(2026, 3, 1)
        protected = DateRange(anchor, date(2028, 3, 1))
        overlap = DateRange(date(2026, 6, 1), date(2026, 6, 5))

        history_finding = ProtectionFinding(
            direction="EXCAVATION_ON_RESURFACED",
            severity="HARD",
            other_work_id=None,
            other_status=None,
            anchor_date=anchor,
            protected_range=protected,
            overlap_range=overlap,
            message="Within 2-year resurfacing protection window",
        )
        self.assertTrue(history_finding.is_blocking)

        soft_finding = ProtectionFinding(
            direction="EXCAVATION_ON_RESURFACED",
            severity="SOFT_WARNING",
            other_work_id=12,
            other_status="PENDING",
            anchor_date=anchor,
            protected_range=protected,
            overlap_range=overlap,
        )
        self.assertFalse(soft_finding.is_blocking)

        reverse_hard = ProtectionFinding(
            direction="RESURFACING_ON_EXCAVATION",
            severity="HARD",
            other_work_id=7,
            other_status="APPROVED",
            anchor_date=anchor,
            protected_range=protected,
            overlap_range=overlap,
        )
        self.assertTrue(reverse_hard.is_blocking)

        reverse_soft = ProtectionFinding(
            direction="RESURFACING_ON_EXCAVATION",
            severity="SOFT_WARNING",
            other_work_id=8,
            other_status="PENDING",
            anchor_date=anchor,
            protected_range=protected,
            overlap_range=overlap,
        )
        self.assertFalse(reverse_soft.is_blocking)

    def test_protection_finding_rejects_invalid_invariants(self) -> None:
        anchor = date(2026, 3, 1)
        protected = DateRange(anchor, date(2028, 3, 1))
        overlap = DateRange(date(2026, 6, 1), date(2026, 6, 5))

        # Invalid history combinations
        with self.assertRaisesRegex(ValueError, "History finding"):
            ProtectionFinding(
                direction="EXCAVATION_ON_RESURFACED",
                severity="SOFT_WARNING",
                other_work_id=None,
                other_status=None,
                anchor_date=anchor,
                protected_range=protected,
                overlap_range=overlap,
            )
        with self.assertRaisesRegex(ValueError, "History finding"):
            ProtectionFinding(
                direction="RESURFACING_ON_EXCAVATION",
                severity="HARD",
                other_work_id=None,
                other_status=None,
                anchor_date=anchor,
                protected_range=protected,
                overlap_range=overlap,
            )

        # Mismatched other_work_id / other_status
        with self.assertRaisesRegex(ValueError, "both be None or both be present"):
            ProtectionFinding(
                direction="EXCAVATION_ON_RESURFACED",
                severity="HARD",
                other_work_id=1,
                other_status=None,
                anchor_date=anchor,
                protected_range=protected,
                overlap_range=overlap,
            )
        with self.assertRaisesRegex(ValueError, "both be None or both be present"):
            ProtectionFinding(
                direction="EXCAVATION_ON_RESURFACED",
                severity="HARD",
                other_work_id=None,
                other_status="APPROVED",
                anchor_date=anchor,
                protected_range=protected,
                overlap_range=overlap,
            )

        # Invalid anchor_date != protected_range.start_date
        with self.assertRaisesRegex(ValueError, "must equal anchor_date"):
            ProtectionFinding(
                direction="EXCAVATION_ON_RESURFACED",
                severity="HARD",
                other_work_id=1,
                other_status="APPROVED",
                anchor_date=date(2026, 3, 2),
                protected_range=protected,
                overlap_range=overlap,
            )

        # overlap_range outside protected_range
        with self.assertRaisesRegex(ValueError, "contained within protected_range"):
            ProtectionFinding(
                direction="EXCAVATION_ON_RESURFACED",
                severity="HARD",
                other_work_id=1,
                other_status="APPROVED",
                anchor_date=anchor,
                protected_range=protected,
                overlap_range=DateRange(date(2028, 3, 1), date(2028, 3, 2)),
            )

    def test_protection_result_combinations_and_invariants(self) -> None:
        anchor = date(2026, 3, 1)
        protected = DateRange(anchor, date(2028, 3, 1))
        overlap = DateRange(date(2026, 6, 1), date(2026, 6, 5))

        hist = ProtectionFinding(
            direction="EXCAVATION_ON_RESURFACED",
            severity="HARD",
            other_work_id=None,
            other_status=None,
            anchor_date=anchor,
            protected_range=protected,
            overlap_range=overlap,
        )
        soft = ProtectionFinding(
            direction="EXCAVATION_ON_RESURFACED",
            severity="SOFT_WARNING",
            other_work_id=5,
            other_status="PENDING",
            anchor_date=anchor,
            protected_range=protected,
            overlap_range=overlap,
        )
        rev_hard = ProtectionFinding(
            direction="RESURFACING_ON_EXCAVATION",
            severity="HARD",
            other_work_id=2,
            other_status="APPROVED",
            anchor_date=anchor,
            protected_range=protected,
            overlap_range=overlap,
        )

        # Empty result (including protection_years=0)
        empty = ProtectionResult(protection_years=0)
        self.assertFalse(empty.is_blocked)
        self.assertFalse(empty.has_warnings)

        # Warning-only
        warn_only = ProtectionResult(protection_years=2, findings=(soft,))
        self.assertFalse(warn_only.is_blocked)
        self.assertTrue(warn_only.has_warnings)

        # Hard-only
        hard_only = ProtectionResult(protection_years=2, findings=(hist,))
        self.assertTrue(hard_only.is_blocked)
        self.assertFalse(hard_only.has_warnings)

        # Mixed sorted (direction, history first, then other_work_id)
        mixed = ProtectionResult(protection_years=2, findings=(hist, soft, rev_hard))
        self.assertTrue(mixed.is_blocked)
        self.assertTrue(mixed.has_warnings)

        # Invalid protection_years including bool
        for bad_years in (-1, True, "2", None):
            with self.assertRaisesRegex(ValueError, "protection_years must be a non-negative integer"):
                ProtectionResult(protection_years=bad_years)  # type: ignore[arg-type]

        # Zero years with non-empty findings rejected
        with self.assertRaisesRegex(ValueError, "empty when protection_years == 0"):
            ProtectionResult(protection_years=0, findings=(hist,))

        # Duplicate (direction, other_work_id) rejected
        with self.assertRaisesRegex(ValueError, "unique per"):
            ProtectionResult(protection_years=2, findings=(hist, hist))

        # Unsorted findings rejected
        with self.assertRaisesRegex(ValueError, "sorted deterministically"):
            ProtectionResult(protection_years=2, findings=(soft, hist))
        with self.assertRaisesRegex(ValueError, "sorted deterministically"):
            ProtectionResult(protection_years=2, findings=(rev_hard, hist))

    def test_protection_finding_and_result_hardened_validation(self) -> None:
        anchor = date(2026, 3, 1)
        protected = DateRange(anchor, date(2028, 3, 1))
        overlap = DateRange(date(2026, 6, 1), date(2026, 6, 5))

        base_kwargs = {
            "direction": "EXCAVATION_ON_RESURFACED",
            "severity": "HARD",
            "other_work_id": 10,
            "other_status": "APPROVED",
            "anchor_date": anchor,
            "protected_range": protected,
            "overlap_range": overlap,
        }

        # No severity-to-status coupling at dataclass level
        for status, sev in (("PENDING", "HARD"), ("APPROVED", "SOFT_WARNING"), ("ONGOING", "SOFT_WARNING")):
            with self.subTest(status=status, severity=sev):
                finding = ProtectionFinding(**{**base_kwargs, "other_status": status, "severity": sev})
                self.assertEqual(finding.other_status, status)
                self.assertEqual(finding.severity, sev)

        # Invalid direction / severity / other_status / other_work_id / dates / ranges / message
        invalid_cases = [
            ("direction", None),
            ("direction", ""),
            ("direction", "OTHER"),
            ("direction", []),
            ("direction", {}),
            ("severity", None),
            ("severity", ""),
            ("severity", "EXEMPT"),
            ("severity", []),
            ("severity", {}),
            ("other_status", "COMPLETED"),
            ("other_status", "REJECTED"),
            ("other_status", "CANCELLED"),
            ("other_status", "OTHER"),
            ("other_status", []),
            ("other_work_id", True),
            ("other_work_id", False),
            ("other_work_id", 0),
            ("other_work_id", -1),
            ("other_work_id", "1"),
            ("other_work_id", 1.5),
            ("other_work_id", []),
            ("anchor_date", None),
            ("anchor_date", "2026-03-01"),
            ("anchor_date", datetime(2026, 3, 1, 0, 0)),
            ("anchor_date", 2026),
            ("protected_range", None),
            ("protected_range", (anchor, date(2028, 3, 1))),
            ("protected_range", "range"),
            ("overlap_range", None),
            ("overlap_range", (date(2026, 6, 1), date(2026, 6, 5))),
            ("overlap_range", 123),
            ("message", None),
            ("message", 123),
            ("message", []),
        ]
        for field, bad_val in invalid_cases:
            with self.subTest(field=field, bad_val=bad_val):
                with self.assertRaises(ValueError):
                    ProtectionFinding(**{**base_kwargs, field: bad_val})

        # Containment boundary equality & single-day endpoints allowed
        for valid_overlap in (
            protected,
            DateRange(anchor, anchor),
            DateRange(date(2028, 3, 1), date(2028, 3, 1)),
        ):
            with self.subTest(valid_overlap=valid_overlap):
                f = ProtectionFinding(**{**base_kwargs, "overlap_range": valid_overlap})
                self.assertEqual(f.overlap_range, valid_overlap)

        # Overlap starting before or ending after protected_range rejected
        for bad_overlap in (
            DateRange(date(2026, 2, 28), date(2026, 3, 5)),
            DateRange(date(2028, 2, 28), date(2028, 3, 2)),
        ):
            with self.subTest(bad_overlap=bad_overlap):
                with self.assertRaisesRegex(ValueError, "contained within protected_range"):
                    ProtectionFinding(**{**base_kwargs, "overlap_range": bad_overlap})

        # Same work ID in both directions allowed; duplicate (direction, other_work_id) even with different severity rejected
        f_fwd = ProtectionFinding(**base_kwargs)
        f_rev = ProtectionFinding(**{**base_kwargs, "direction": "RESURFACING_ON_EXCAVATION"})
        res_both = ProtectionResult(protection_years=2, findings=(f_fwd, f_rev))
        self.assertTrue(res_both.is_blocked)

        f_fwd_soft = ProtectionFinding(**{**base_kwargs, "severity": "SOFT_WARNING"})
        with self.assertRaisesRegex(ValueError, "unique per"):
            ProtectionResult(protection_years=2, findings=(f_fwd, f_fwd_soft))

        # ProtectionResult invalid types & ordering
        for bad_years in (True, False, -1, 2.0, "2", None):
            with self.subTest(protection_years=bad_years):
                with self.assertRaises(ValueError):
                    ProtectionResult(protection_years=bad_years)  # type: ignore[arg-type]

        for bad_findings in ([f_fwd], None, ("not-a-finding",), (123,)):
            with self.subTest(findings=bad_findings):
                with self.assertRaises(ValueError):
                    ProtectionResult(protection_years=2, findings=bad_findings)  # type: ignore[arg-type]

        f_fwd_12 = ProtectionFinding(**{**base_kwargs, "other_work_id": 12})
        with self.assertRaisesRegex(ValueError, "sorted deterministically"):
            ProtectionResult(protection_years=2, findings=(f_fwd_12, f_fwd))

        # Dataclass behaviour: frozen, keyword-only, replace() re-validates
        with self.assertRaises(FrozenInstanceError):
            f_fwd.severity = "SOFT_WARNING"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            res_both.protection_years = 1  # type: ignore[misc]
        with self.assertRaises(TypeError):
            ProtectionFinding(  # type: ignore[misc]
                "EXCAVATION_ON_RESURFACED",
                "HARD",
                10,
                "APPROVED",
                anchor,
                protected,
                overlap,
            )
        with self.assertRaises(ValueError):
            replace(f_fwd, other_status="COMPLETED")
        with self.assertRaises(ValueError):
            replace(res_both, protection_years=0)
