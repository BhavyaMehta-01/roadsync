"""Explicit ORM-to-core mapping helpers for `roads` models."""
from core.contracts import PolicyConfig, SectionHistory, WorkTypeInfo
from roads.models import ConfigVersion, RoadSection, WorkType


def work_type_to_info(work_type: WorkType) -> WorkTypeInfo:
    """Map a persisted WorkType to pure-Python WorkTypeInfo without flag inference."""
    return WorkTypeInfo(
        work_type_id=work_type.pk,
        code=work_type.code,
        resurfaces=work_type.resurfaces,
        excavates=work_type.excavates,
    )


def section_to_history(section: RoadSection) -> SectionHistory:
    """Map a persisted RoadSection to pure-Python SectionHistory."""
    return SectionHistory(
        section_id=section.pk,
        last_resurfaced_date=section.last_resurfaced_date,
    )


def config_to_policy(config: ConfigVersion) -> PolicyConfig:
    """Map a ConfigVersion row to pure-Python PolicyConfig."""
    return PolicyConfig(
        min_notice_days=config.min_notice_days,
        resurfacing_protection_years=config.resurfacing_protection_years,
        plan_response_deadline_days=config.plan_response_deadline_days,
    )
