"""Tests for the pure-Python resurfacing protection engine."""
from __future__ import annotations

import unittest
from datetime import date, datetime

from core.contracts import (
    DateRange,
    PolicyConfig,
    SectionHistory,
    WorkSnapshot,
    WorkTypeInfo,
)
from core.protection import check_protection


TODAY = date(2089, 1, 1)


def _work_type(*, excavates: bool = False, resurfaces: bool = False) -> WorkTypeInfo:
    return WorkTypeInfo(
        work_type_id=1,
        code="TYPE",
        resurfaces=resurfaces,
        excavates=excavates,
    )


def _work(
    work_id: int | None,
    *,
    section_id: int = 7,
    status: str = "PENDING",
    excavates: bool = False,
    resurfaces: bool = False,
    start: date = date(2090, 6, 1),
    end: date = date(2090, 6, 5),
) -> WorkSnapshot:
    fields: dict[str, object] = {}
    if status in ("APPROVED", "ONGOING", "COMPLETED"):
        fields.update(approved_start=start, approved_end=end)
    if status in ("ONGOING", "COMPLETED"):
        fields["actual_start"] = start
    if status == "COMPLETED":
        fields["actual_end"] = end
    return WorkSnapshot(
        work_id=work_id,
        section_id=section_id,
        department_id=3,
        work_type=_work_type(excavates=excavates, resurfaces=resurfaces),
        status=status,  # type: ignore[arg-type]
        closure_level="NONE",
        requested_start=start,
        requested_end=end,
        **fields,  # type: ignore[arg-type]
    )


class ProtectionTests(unittest.TestCase):
    def test_excavation_candidate_hits_resurfacing_history(self) -> None:
        candidate = _work(1, excavates=True, start=date(2090, 6, 1), end=date(2090, 6, 5))
        result = check_protection(
            candidate,
            works=(),
            section_history=SectionHistory(7, date(2089, 6, 5)),
            policy=PolicyConfig(resurfacing_protection_years=2),
            today=TODAY,
        )
        self.assertEqual(len(result.findings), 1)
        finding = result.findings[0]
        self.assertEqual(finding.direction, "EXCAVATION_ON_RESURFACED")
        self.assertEqual(finding.severity, "HARD")
        self.assertIsNone(finding.other_work_id)
        self.assertIsNone(finding.other_status)
        self.assertEqual(finding.anchor_date, date(2089, 6, 5))
        self.assertEqual(finding.protected_range.start_date, date(2089, 6, 5))
        self.assertEqual(finding.protected_range.end_date, date(2091, 6, 5))
        self.assertEqual(finding.overlap_range, DateRange(date(2090, 6, 1), date(2090, 6, 5)))
        self.assertTrue(finding.is_blocking)
        self.assertTrue(result.is_blocked)
        self.assertFalse(result.has_warnings)

    def test_missing_or_empty_section_history_skips_only_history_check(self) -> None:
        candidate = _work(1, excavates=True)
        for history in (None, SectionHistory(7, None)):
            with self.subTest(history=history):
                result = check_protection(
                    candidate,
                    works=(_work(2, status="PENDING", excavates=True),),
                    section_history=history,
                    policy=PolicyConfig(),
                    today=TODAY,
                )
                self.assertEqual(result.findings, ())

        candidate_with_both_capabilities = _work(
            3, excavates=True, resurfaces=True
        )
        existing_excavation = _work(2, excavates=True)
        for history in (None, SectionHistory(7, None)):
            with self.subTest(history=history, direction="existing work"):
                result = check_protection(
                    candidate_with_both_capabilities,
                    works=(existing_excavation,),
                    section_history=history,
                    policy=PolicyConfig(),
                    today=TODAY,
                )
                self.assertEqual(len(result.findings), 1)
                self.assertEqual(
                    result.findings[0].direction, "RESURFACING_ON_EXCAVATION"
                )

    def test_excavation_candidate_checks_existing_resurfacing_work(self) -> None:
        candidate = _work(
            10, excavates=True, start=date(2090, 6, 7), end=date(2090, 6, 8)
        )
        cases = (
            ("PENDING", "SOFT_WARNING"),
            ("APPROVED", "HARD"),
            ("ONGOING", "HARD"),
        )
        for index, (status, severity) in enumerate(cases, start=1):
            with self.subTest(status=status):
                resurfacing = _work(
                    index,
                    status=status,
                    resurfaces=True,
                    start=date(2090, 6, 4),
                    end=date(2090, 6, 6),
                )
                result = check_protection(
                    candidate,
                    works=(resurfacing,),
                    section_history=None,
                    policy=PolicyConfig(resurfacing_protection_years=1),
                    today=TODAY,
                )
                self.assertEqual(len(result.findings), 1)
                finding = result.findings[0]
                self.assertEqual(finding.direction, "EXCAVATION_ON_RESURFACED")
                self.assertEqual(finding.severity, severity)
                self.assertEqual(finding.other_work_id, index)
                self.assertEqual(finding.other_status, status)
                self.assertEqual(finding.anchor_date, date(2090, 6, 6))
                self.assertEqual(finding.overlap_range, DateRange(date(2090, 6, 7), date(2090, 6, 8)))

    def test_excavation_candidate_ignores_resurfacing_in_another_section(self) -> None:
        candidate = _work(
            10, excavates=True, start=date(2090, 6, 7), end=date(2090, 6, 8)
        )
        other_section_resurfacing = _work(
            1,
            section_id=8,
            resurfaces=True,
            start=date(2090, 6, 4),
            end=date(2090, 6, 6),
        )

        result = check_protection(
            candidate,
            works=(other_section_resurfacing,),
            section_history=None,
            policy=PolicyConfig(resurfacing_protection_years=1),
            today=TODAY,
        )

        self.assertEqual(result.findings, ())

    def test_candidate_ongoing_occupancy_uses_explicit_today(self) -> None:
        candidate = _work(
            10,
            status="ONGOING",
            excavates=True,
            start=date(2090, 6, 1),
            end=date(2090, 6, 2),
        )
        today = date(2090, 6, 5)

        result = check_protection(
            candidate,
            works=(),
            section_history=SectionHistory(7, today),
            policy=PolicyConfig(resurfacing_protection_years=1),
            today=today,
        )

        self.assertEqual(len(result.findings), 1)
        self.assertEqual(result.findings[0].overlap_range, DateRange(today, today))

    def test_existing_ongoing_resurfacing_occupancy_uses_explicit_today(self) -> None:
        candidate = _work(
            10, excavates=True, start=date(2090, 6, 5), end=date(2090, 6, 5)
        )
        resurfacing = _work(
            1,
            status="ONGOING",
            resurfaces=True,
            start=date(2090, 6, 1),
            end=date(2090, 6, 2),
        )
        today = date(2090, 6, 5)

        result = check_protection(
            candidate,
            works=(resurfacing,),
            section_history=None,
            policy=PolicyConfig(resurfacing_protection_years=1),
            today=today,
        )

        self.assertEqual(len(result.findings), 1)
        self.assertEqual(result.findings[0].anchor_date, today)

    def test_zero_protection_years_returns_empty_result_before_checks(self) -> None:
        candidate = _work(
            10, excavates=True, start=date(2090, 6, 5), end=date(2090, 6, 5)
        )

        result = check_protection(
            candidate,
            works=(),
            section_history=SectionHistory(7, date(2090, 6, 5)),
            policy=PolicyConfig(resurfacing_protection_years=0),
            today=TODAY,
        )

        self.assertEqual(result.protection_years, 0)
        self.assertEqual(result.findings, ())
        self.assertFalse(result.is_blocked)
        self.assertFalse(result.has_warnings)

    def test_reverse_direction_checks_excavation_after_candidate_resurfacing(self) -> None:
        candidate = _work(
            10, resurfaces=True, start=date(2090, 6, 1), end=date(2090, 6, 3)
        )
        excavation = _work(
            1,
            status="APPROVED",
            excavates=True,
            start=date(2090, 6, 4),
            end=date(2090, 6, 7),
        )
        result = check_protection(
            candidate,
            works=(excavation,),
            section_history=None,
            policy=PolicyConfig(resurfacing_protection_years=1),
            today=TODAY,
        )
        self.assertEqual(len(result.findings), 1)
        self.assertEqual(result.findings[0].anchor_date, date(2090, 6, 3))
        self.assertEqual(result.findings[0].overlap_range, DateRange(date(2090, 6, 4), date(2090, 6, 7)))

    def test_excavation_before_candidate_resurfacing_is_not_reverse_conflict(self) -> None:
        candidate = _work(
            10, resurfaces=True, start=date(2090, 6, 4), end=date(2090, 6, 6)
        )
        excavation = _work(
            1,
            status="APPROVED",
            excavates=True,
            start=date(2090, 6, 1),
            end=date(2090, 6, 3),
        )
        result = check_protection(
            candidate,
            works=(excavation,),
            section_history=None,
            policy=PolicyConfig(resurfacing_protection_years=1),
            today=TODAY,
        )
        self.assertEqual(result.findings, ())

    def test_history_section_mismatch_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "section_history.section_id"):
            check_protection(
                _work(1, excavates=True),
                works=(),
                section_history=SectionHistory(8, date(2089, 6, 1)),
                policy=PolicyConfig(),
                today=TODAY,
            )

    def test_reverse_direction_severity_by_existing_status(self) -> None:
        candidate = _work(10, resurfaces=True, start=date(2090, 6, 4), end=date(2090, 6, 6))
        cases = (
            ("PENDING", "SOFT_WARNING"),
            ("APPROVED", "HARD"),
            ("ONGOING", "HARD"),
        )
        for index, (status, expected_severity) in enumerate(cases, start=1):
            with self.subTest(status=status):
                excavation = _work(
                    index,
                    status=status,
                    excavates=True,
                    start=date(2090, 6, 6),
                    end=date(2090, 6, 8),
                )
                result = check_protection(
                    candidate,
                    works=(excavation,),
                    section_history=None,
                    policy=PolicyConfig(resurfacing_protection_years=1),
                    today=TODAY,
                )
                self.assertEqual(len(result.findings), 1)
                finding = result.findings[0]
                self.assertEqual(finding.direction, "RESURFACING_ON_EXCAVATION")
                self.assertEqual(finding.severity, expected_severity)
                self.assertEqual(finding.other_work_id, index)
                self.assertEqual(finding.other_status, status)
                self.assertEqual(finding.anchor_date, date(2090, 6, 6))
                self.assertEqual(finding.protected_range.end_date, date(2091, 6, 6))
                self.assertEqual(finding.is_blocking, expected_severity == "HARD")
                self.assertEqual(result.has_warnings, expected_severity == "SOFT_WARNING")

    def test_overdue_ongoing_uses_lifecycle_today(self) -> None:
        candidate = _work(
            10,
            resurfaces=True,
            start=date(2090, 6, 5),
            end=date(2090, 6, 5),
        )
        excavation = _work(
            1,
            status="ONGOING",
            excavates=True,
            start=date(2089, 6, 1),
            end=date(2089, 6, 3),
        )
        result = check_protection(
            candidate,
            works=(excavation,),
            section_history=None,
            policy=PolicyConfig(resurfacing_protection_years=1),
            today=date(2090, 6, 5),
        )
        self.assertEqual(len(result.findings), 1)
        self.assertEqual(result.findings[0].anchor_date, date(2090, 6, 5))
        self.assertEqual(
            result.findings[0].overlap_range,
            DateRange(date(2090, 6, 5), date(2090, 6, 5)),
        )
        self.assertEqual(result.findings[0].protected_range.end_date, date(2091, 6, 5))

    def test_completed_excavation_does_not_produce_reverse_finding(self) -> None:
        result = check_protection(
            _work(10, resurfaces=True, start=date(2090, 6, 4), end=date(2090, 6, 6)),
            works=(_work(1, status="COMPLETED", excavates=True),),
            section_history=None,
            policy=PolicyConfig(),
            today=TODAY,
        )
        self.assertEqual(result.findings, ())

    def test_capability_combinations_are_independent(self) -> None:
        history = SectionHistory(7, date(2089, 6, 1))
        excavator = _work(10, excavates=True, start=date(2090, 1, 1), end=date(2090, 1, 2))
        resurfacer = _work(11, resurfaces=True, start=date(2090, 1, 1), end=date(2090, 1, 2))

        both = _work(12, excavates=True, resurfaces=True, start=date(2090, 1, 1), end=date(2090, 1, 2))
        both_result = check_protection(
            both,
            works=(excavator,),
            section_history=history,
            policy=PolicyConfig(),
            today=TODAY,
        )
        self.assertEqual(
            [f.direction for f in both_result.findings],
            ["EXCAVATION_ON_RESURFACED", "RESURFACING_ON_EXCAVATION"],
        )

        neither = _work(13, start=date(2090, 1, 1), end=date(2090, 1, 2))
        self.assertEqual(
            check_protection(neither, works=(excavator,), section_history=history, policy=PolicyConfig(), today=TODAY).findings,
            (),
        )
        excavation_only = check_protection(
            excavator,
            works=(),
            section_history=history,
            policy=PolicyConfig(),
            today=TODAY,
        )
        self.assertEqual(len(excavation_only.findings), 1)
        self.assertEqual(excavation_only.findings[0].direction, "EXCAVATION_ON_RESURFACED")
        self.assertEqual(
            check_protection(resurfacer, works=(), section_history=None, policy=PolicyConfig(), today=TODAY).findings,
            (),
        )

    def test_forward_direction_window_boundaries_and_outside(self) -> None:
        history = SectionHistory(7, date(2088, 5, 10))
        policy = PolicyConfig(resurfacing_protection_years=2)
        cases = (
            (date(2088, 5, 10), date(2088, 5, 10), True),
            (date(2090, 5, 1), date(2090, 5, 10), True),
            (date(2090, 5, 10), date(2090, 5, 10), True),
            (date(2090, 5, 11), date(2090, 5, 12), False),
            (date(2089, 5, 1), date(2089, 5, 20), True),
        )
        for start, end, expected in cases:
            with self.subTest(start=start, end=end):
                result = check_protection(
                    _work(1, excavates=True, start=start, end=end),
                    works=(),
                    section_history=history,
                    policy=policy,
                    today=TODAY,
                )
                self.assertEqual(bool(result.findings), expected)

    def test_reverse_direction_window_endpoints_are_inclusive(self) -> None:
        candidate = _work(
            10, resurfaces=True, start=date(2088, 5, 9), end=date(2088, 5, 10)
        )
        cases = (
            ("starts_at_window_start", date(2088, 5, 10), date(2088, 5, 10), True),
            ("ends_at_window_end", date(2090, 5, 10), date(2090, 5, 10), True),
            ("one_day_before_window", date(2088, 5, 9), date(2088, 5, 9), False),
            ("one_day_after_window", date(2090, 5, 11), date(2090, 5, 11), False),
        )
        for label, start, end, expected in cases:
            with self.subTest(case=label):
                excavation = _work(1, excavates=True, start=start, end=end)
                result = check_protection(
                    candidate,
                    works=(excavation,),
                    section_history=None,
                    policy=PolicyConfig(resurfacing_protection_years=2),
                    today=TODAY,
                )
                self.assertEqual(bool(result.findings), expected)
                if expected:
                    self.assertEqual(
                        result.findings[0].overlap_range, DateRange(start, end)
                    )

    def test_configured_years_and_zero_year_policy(self) -> None:
        candidate = _work(10, excavates=True, start=date(2092, 1, 3), end=date(2092, 1, 4))
        resurfacing = _work(1, resurfaces=True, start=date(2090, 1, 1), end=date(2090, 1, 2))
        two_years = check_protection(
            candidate,
            works=(resurfacing,),
            section_history=None,
            policy=PolicyConfig(resurfacing_protection_years=2),
            today=TODAY,
        )
        self.assertEqual(two_years.findings, ())
        three_years = check_protection(
            candidate,
            works=(resurfacing,),
            section_history=None,
            policy=PolicyConfig(resurfacing_protection_years=3),
            today=TODAY,
        )
        self.assertEqual(len(three_years.findings), 1)
        self.assertEqual(three_years.protection_years, 3)
        zero = check_protection(
            candidate,
            works=(resurfacing,),
            section_history=None,
            policy=PolicyConfig(resurfacing_protection_years=0),
            today=TODAY,
        )
        self.assertEqual(zero.findings, ())
        self.assertFalse(zero.is_blocked)
        self.assertFalse(zero.has_warnings)

    def test_leap_day_anniversary_clamps_to_february_28(self) -> None:
        result = check_protection(
            _work(1, excavates=True, start=date(2025, 2, 28), end=date(2025, 2, 28)),
            works=(),
            section_history=SectionHistory(7, date(2024, 2, 29)),
            policy=PolicyConfig(resurfacing_protection_years=1),
            today=TODAY,
        )
        self.assertEqual(result.findings[0].protected_range.end_date, date(2025, 2, 28))

    def test_ordinary_anniversary_preserves_month_and_day(self) -> None:
        result = check_protection(
            _work(1, excavates=True, start=date(2091, 7, 9), end=date(2091, 7, 9)),
            works=(),
            section_history=SectionHistory(7, date(2090, 7, 9)),
            policy=PolicyConfig(resurfacing_protection_years=1),
            today=TODAY,
        )
        self.assertEqual(result.findings[0].protected_range.end_date, date(2091, 7, 9))

    def test_candidate_is_not_compared_with_itself(self) -> None:
        candidate = _work(5, excavates=True, resurfaces=True)
        result = check_protection(
            candidate,
            works=(candidate,),
            section_history=None,
            policy=PolicyConfig(),
            today=TODAY,
        )
        self.assertEqual(result.findings, ())

    def test_other_sections_and_unrelated_work_types_are_ignored(self) -> None:
        candidate = _work(10, resurfaces=True)
        other_section = _work(1, section_id=8, excavates=True)
        unrelated = _work(2)
        result = check_protection(
            candidate,
            works=(other_section, unrelated),
            section_history=None,
            policy=PolicyConfig(),
            today=TODAY,
        )
        self.assertEqual(result.findings, ())

    def test_multiple_excavations_create_distinct_sorted_findings(self) -> None:
        candidate = _work(20, resurfaces=True, start=date(2090, 6, 5), end=date(2090, 6, 6))
        works = (
            _work(9, excavates=True, start=date(2090, 6, 6), end=date(2090, 6, 8)),
            _work(2, status="APPROVED", excavates=True, start=date(2090, 6, 6), end=date(2090, 6, 9)),
        )
        result = check_protection(
            candidate,
            works=works,
            section_history=None,
            policy=PolicyConfig(),
            today=TODAY,
        )
        self.assertEqual([finding.other_work_id for finding in result.findings], [2, 9])
        self.assertEqual(len(result.findings), 2)
        self.assertEqual(len({(f.direction, f.other_work_id) for f in result.findings}), 2)
        self.assertEqual(check_protection(candidate, works=tuple(reversed(works)), section_history=None, policy=PolicyConfig(), today=TODAY), result)

    def test_invalid_arguments_and_existing_work_collection(self) -> None:
        candidate = _work(1)
        policy = PolicyConfig()
        with self.assertRaisesRegex(ValueError, "candidate must"):
            check_protection("bad", works=(), section_history=None, policy=policy, today=TODAY)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "works must be a tuple"):
            check_protection(candidate, works=[], section_history=None, policy=policy, today=TODAY)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "only WorkSnapshot"):
            check_protection(candidate, works=("bad",), section_history=None, policy=policy, today=TODAY)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "persisted work_id"):
            check_protection(candidate, works=(_work(None, excavates=True),), section_history=None, policy=policy, today=TODAY)
        with self.assertRaisesRegex(ValueError, "Duplicate work_id"):
            check_protection(candidate, works=(_work(2), _work(2)), section_history=None, policy=policy, today=TODAY)
        with self.assertRaisesRegex(ValueError, "section_history must"):
            check_protection(candidate, works=(), section_history="bad", policy=policy, today=TODAY)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "policy must"):
            check_protection(candidate, works=(), section_history=None, policy="bad", today=TODAY)  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "today must be a date"):
            check_protection(candidate, works=(), section_history=None, policy=policy, today="2090-01-01")  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "today must be a date"):
            check_protection(candidate, works=(), section_history=None, policy=policy, today=datetime(2090, 1, 1))  # type: ignore[arg-type]

    def test_empty_result_has_contract_properties(self) -> None:
        result = check_protection(
            _work(1),
            works=(),
            section_history=None,
            policy=PolicyConfig(),
            today=TODAY,
        )
        self.assertEqual(result.findings, ())
        self.assertFalse(result.is_blocked)
        self.assertFalse(result.has_warnings)


if __name__ == "__main__":
    unittest.main()
