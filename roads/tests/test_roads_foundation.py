"""Tests for Roads foundation models, mappings, seed data, and audit triggers."""
from datetime import date
import json

from django.core.management import call_command
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.migrations.recorder import MigrationRecorder
from django.test import TestCase, TransactionTestCase

import audit
from audit.testing import AuditTestCaseMixin
from core.contracts import PolicyConfig, SectionHistory, WorkTypeInfo
from roads.core_mapping import (
    config_to_policy,
    section_to_history,
    work_type_to_info,
)
from roads.models import ConfigVersion, Road, RoadSection, WorkType


class RoadsFoundationTest(AuditTestCaseMixin, TestCase):
    def setUp(self) -> None:
        super().setUp()
        # Establish ConfigVersion(id=1) independently in case another app's
        # TransactionTestCase flushed the migration seed on --keepdb runs.
        ConfigVersion.objects.get_or_create(id=1)

    def test_config_version_seed_and_mapping(self) -> None:
        cfg = ConfigVersion.objects.get(pk=1)
        self.assertEqual(cfg.version, 1)
        self.assertEqual(cfg.min_notice_days, 7)
        self.assertEqual(cfg.resurfacing_protection_years, 2)
        self.assertEqual(cfg.plan_response_deadline_days, 3)
        self.assertIsNone(cfg.demo_date_override)

        self.assertEqual(
            config_to_policy(cfg),
            PolicyConfig(
                min_notice_days=7,
                resurfacing_protection_years=2,
                plan_response_deadline_days=3,
            ),
        )

    def test_work_type_all_four_capability_combinations_and_mapping(self) -> None:
        combos = [
            ("MAINT", "Surface Maintenance", False, False),
            ("RESURF", "Road Resurfacing", False, True),
            ("WATER", "Water Trenching", True, False),
            ("RECON", "Full Reconstruction", True, True),
        ]
        for code, name, excavates, resurfaces in combos:
            with self.subTest(code=code, excavates=excavates, resurfaces=resurfaces):
                wt = WorkType.objects.create(
                    code=code,
                    name=name,
                    excavates=excavates,
                    resurfaces=resurfaces,
                )
                mapped = work_type_to_info(wt)
                self.assertEqual(
                    mapped,
                    WorkTypeInfo(
                        work_type_id=wt.pk,
                        code=code,
                        resurfaces=resurfaces,
                        excavates=excavates,
                    ),
                )

    def test_work_type_missing_capabilities_and_blank_code_rejected(self) -> None:
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WorkType.objects.create(code="NO_EXC", name="No Excavates", resurfaces=True)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WorkType.objects.create(code="NO_RES", name="No Resurfaces", excavates=True)

        for bad_code in ("", "   "):
            with self.subTest(code=bad_code):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        WorkType.objects.create(
                            code=bad_code,
                            name="Blank Code",
                            excavates=False,
                            resurfaces=False,
                        )

        WorkType.objects.create(code="DUP", name="First", excavates=True, resurfaces=False)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                WorkType.objects.create(code="DUP", name="Second", excavates=False, resurfaces=True)

    def test_road_and_section_constraints_protect_and_mapping(self) -> None:
        road = Road.objects.create(code="R-01", name="MG Road")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Road.objects.create(code="R-02", name="  mg road  ")

        sec = RoadSection.objects.create(
            road=road,
            code="S-01",
            name="North Segment",
            last_resurfaced_date=date(2026, 2, 1),
        )
        self.assertEqual(sec.occupancy_version, 0)
        self.assertEqual(
            section_to_history(sec),
            SectionHistory(section_id=sec.pk, last_resurfaced_date=date(2026, 2, 1)),
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                RoadSection.objects.create(road=road, code="S-01", name="Duplicate")

        # Same RoadSection code is allowed under a second distinct Road
        road_two = Road.objects.create(code="R-02", name="Brigade Road")
        sec_two = RoadSection.objects.create(
            road=road_two,
            code="S-01",
            name="Brigade North",
        )
        self.assertEqual(sec_two.code, "S-01")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                road.delete()

    def test_config_version_singleton_and_numeric_constraints(self) -> None:
        # Duplicate ConfigVersion insertion with explicit id=2 must fail on ck_configversion_singleton_id (not PK)
        with self.assertRaises(IntegrityError) as insert_ctx:
            with transaction.atomic():
                ConfigVersion.objects.create(id=2, version=2)
        self.assertEqual(
            getattr(insert_ctx.exception.__cause__.diag, "constraint_name", None),
            "ck_configversion_singleton_id",
        )

        # Updating the singleton primary key from id=1 to id=2 must also fail on ck_configversion_singleton_id
        with self.assertRaises(IntegrityError) as update_ctx:
            with transaction.atomic():
                ConfigVersion.objects.filter(pk=1).update(id=2)
        self.assertEqual(
            getattr(update_ctx.exception.__cause__.diag, "constraint_name", None),
            "ck_configversion_singleton_id",
        )

        # Deletion of singleton row rejected by BEFORE DELETE trigger
        with self.assertRaises(DatabaseError) as ctx:
            with transaction.atomic():
                ConfigVersion.objects.filter(pk=1).delete()
        self.assertEqual(getattr(ctx.exception.__cause__, "sqlstate", None), "P0001")

        # Negative numeric values rejected by PositiveBigIntegerField / PositiveIntegerField
        for field in (
            "version",
            "min_notice_days",
            "resurfacing_protection_years",
            "plan_response_deadline_days",
        ):
            with self.subTest(field=field):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        ConfigVersion.objects.filter(pk=1).update(**{field: -1})

        # Zero is permitted for policy day/year fields
        ConfigVersion.objects.filter(pk=1).update(
            min_notice_days=0,
            resurfacing_protection_years=0,
            plan_response_deadline_days=0,
        )
        cfg = ConfigVersion.objects.get(pk=1)
        self.assertEqual(cfg.min_notice_days, 0)
        self.assertEqual(cfg.resurfacing_protection_years, 0)
        self.assertEqual(cfg.plan_response_deadline_days, 0)


class RoadsAuditTriggerPostgresTest(TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        AuditTestCaseMixin.truncate_audit_logs()
        self.addCleanup(AuditTestCaseMixin.truncate_audit_logs)

    def _fetch_audit_rows(self, table_name: str | None = None):
        with connection.cursor() as cur:
            if table_name is None:
                cur.execute(
                    "SELECT table_name, operation, record_id, actor, old_data, new_data "
                    "FROM public.audit_log ORDER BY id"
                )
            else:
                cur.execute(
                    "SELECT table_name, operation, record_id, actor, old_data, new_data "
                    "FROM public.audit_log WHERE table_name = %s ORDER BY id",
                    [table_name],
                )
            return cur.fetchall()

    def test_expected_triggers_exist_in_pg_trigger(self) -> None:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND tgname LIKE 'trg_%roads_%' OR tgname = 'trg_prevent_configversion_delete' "
                "ORDER BY tgname"
            )
            names = [row[0] for row in cur.fetchall()]
        self.assertEqual(
            names,
            [
                "trg_audit_roads_configversion",
                "trg_audit_roads_road",
                "trg_audit_roads_roadsection",
                "trg_audit_roads_worktype",
                "trg_prevent_configversion_delete",
            ],
        )

    def test_roads_writes_fail_closed_without_actor_and_log_insert_update_delete_noop(self) -> None:
        # Establish deterministic empty ConfigVersion state regardless of prior tests or --keepdb
        with connection.cursor() as cur:
            cur.execute("TRUNCATE TABLE public.roads_configversion RESTART IDENTITY")
        AuditTestCaseMixin.truncate_audit_logs()

        with self.assertRaises(DatabaseError) as ctx:
            WorkType.objects.create(
                code="NO_ACT",
                name="No Actor",
                excavates=True,
                resurfaces=False,
            )
        self.assertEqual(getattr(ctx.exception.__cause__, "sqlstate", None), "P0001")

        with audit.audited(audit.Actor.system("roads_test")):
            wt = WorkType.objects.create(
                code="ACT_OK",
                name="Audited Type",
                excavates=True,
                resurfaces=True,
            )
            road = Road.objects.create(code="R-AUD", name="Audit Road")
            sec = RoadSection.objects.create(road=road, code="S-AUD", name="Audit Section")
            cfg = ConfigVersion.objects.create(
                id=1,
                version=1,
                min_notice_days=7,
                resurfacing_protection_years=2,
                plan_response_deadline_days=3,
            )

            WorkType.objects.filter(pk=wt.pk).update(name="Audited Type v2")
            Road.objects.filter(pk=road.pk).update(name="Audit Road v2")
            RoadSection.objects.filter(pk=sec.pk).update(occupancy_version=1)
            ConfigVersion.objects.filter(pk=cfg.pk).update(
                version=2, demo_date_override=date(2027, 1, 15)
            )

        count_before_noop = len(self._fetch_audit_rows())
        # No-op updates without an actor must write 0 audit rows
        WorkType.objects.filter(pk=wt.pk).update(name="Audited Type v2")
        Road.objects.filter(pk=road.pk).update(name="Audit Road v2")
        RoadSection.objects.filter(pk=sec.pk).update(occupancy_version=1)
        ConfigVersion.objects.filter(pk=cfg.pk).update(version=2)
        self.assertEqual(len(self._fetch_audit_rows()), count_before_noop)

        # DELETE auditing on RoadSection, Road, and WorkType
        with audit.audited(audit.Actor.user(9)):
            sec_id, road_id, wt_id = sec.pk, road.pk, wt.pk
            sec.delete()
            road.delete()
            wt.delete()

        all_rows = self._fetch_audit_rows()
        ops = [(r[0], r[1], r[2], r[3]) for r in all_rows]
        self.assertIn(("roads_worktype", "INSERT", wt_id, "system:roads_test"), ops)
        self.assertIn(("roads_worktype", "UPDATE", wt_id, "system:roads_test"), ops)
        self.assertIn(("roads_worktype", "DELETE", wt_id, "user:9"), ops)
        self.assertIn(("roads_road", "INSERT", road_id, "system:roads_test"), ops)
        self.assertIn(("roads_road", "UPDATE", road_id, "system:roads_test"), ops)
        self.assertIn(("roads_road", "DELETE", road_id, "user:9"), ops)
        self.assertIn(("roads_roadsection", "INSERT", sec_id, "system:roads_test"), ops)
        self.assertIn(("roads_roadsection", "UPDATE", sec_id, "system:roads_test"), ops)
        self.assertIn(("roads_roadsection", "DELETE", sec_id, "user:9"), ops)
        self.assertIn(("roads_configversion", "INSERT", 1, "system:roads_test"), ops)
        self.assertIn(("roads_configversion", "UPDATE", 1, "system:roads_test"), ops)

        cfg_insert = [r for r in all_rows if r[0] == "roads_configversion" and r[1] == "INSERT"][0]
        self.assertIsNone(cfg_insert[4])
        cfg_insert_new = json.loads(cfg_insert[5])
        self.assertEqual(cfg_insert_new["id"], 1)
        self.assertEqual(cfg_insert_new["version"], 1)
        self.assertEqual(cfg_insert_new["min_notice_days"], 7)
        self.assertEqual(cfg_insert_new["resurfacing_protection_years"], 2)
        self.assertEqual(cfg_insert_new["plan_response_deadline_days"], 3)

        cfg_update = [r for r in all_rows if r[0] == "roads_configversion" and r[1] == "UPDATE"][0]
        self.assertEqual(json.loads(cfg_update[4])["version"], 1)
        self.assertEqual(json.loads(cfg_update[5])["version"], 2)


class RoadsMigrationReversibilityTest(TransactionTestCase):
    def test_roads_migration_0002_reverse_and_reapply(self) -> None:
        self.addCleanup(call_command, "migrate", verbosity=0)
        call_command("migrate", "roads", "0001", verbosity=0)
        with connection.cursor() as cur:
            tables = set(connection.introspection.table_names(cur))
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND tgname LIKE 'trg_audit_roads_%' "
                "ORDER BY tgname"
            )
            audit_triggers = [row[0] for row in cur.fetchall()]
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND tgname = 'trg_prevent_configversion_delete'"
            )
            delete_triggers = [row[0] for row in cur.fetchall()]
            cur.execute(
                "SELECT proname FROM pg_proc "
                "WHERE proname = 'roadsync_prevent_configversion_delete'"
            )
            delete_procs = [row[0] for row in cur.fetchall()]

        self.assertTrue(
            {"roads_worktype", "roads_road", "roads_roadsection", "roads_configversion"}.issubset(tables)
        )
        self.assertEqual(audit_triggers, [])
        self.assertEqual(delete_triggers, ["trg_prevent_configversion_delete"])
        self.assertEqual(delete_procs, ["roadsync_prevent_configversion_delete"])

        call_command("migrate", "roads", "0002", verbosity=0)
        with connection.cursor() as cur:
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND (tgname LIKE 'trg_%roads_%' OR tgname = 'trg_prevent_configversion_delete') "
                "ORDER BY tgname"
            )
            restored_triggers = [row[0] for row in cur.fetchall()]

        self.assertEqual(
            restored_triggers,
            [
                "trg_audit_roads_configversion",
                "trg_audit_roads_road",
                "trg_audit_roads_roadsection",
                "trg_audit_roads_worktype",
                "trg_prevent_configversion_delete",
            ],
        )
        self.assertEqual(
            list(
                MigrationRecorder.Migration.objects.filter(app="roads")
                .order_by("name")
                .values_list("name", flat=True)
            ),
            ["0001_initial", "0002_audit_triggers"],
        )

    def test_roads_migrations_unapply_and_reapply_cleanly(self) -> None:
        self.addCleanup(call_command, "migrate", verbosity=0)
        call_command("migrate", "roads", "zero", verbosity=0)
        with connection.cursor() as cur:
            tables = set(connection.introspection.table_names(cur))
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND (tgname LIKE 'trg_%roads_%' OR tgname = 'trg_prevent_configversion_delete')"
            )
            remaining_triggers = cur.fetchall()
            cur.execute(
                "SELECT proname FROM pg_proc "
                "WHERE proname = 'roadsync_prevent_configversion_delete'"
            )
            remaining_procs = cur.fetchall()
        self.assertNotIn("roads_configversion", tables)
        self.assertNotIn("roads_worktype", tables)
        self.assertEqual(remaining_triggers, [])
        self.assertEqual(remaining_procs, [])

        # Reapply full migration graph (not just roads)
        call_command("migrate", verbosity=0)
        cfg = ConfigVersion.objects.get(pk=1)
        self.assertEqual(cfg.version, 1)
        self.assertEqual(cfg.min_notice_days, 7)
        self.assertEqual(cfg.resurfacing_protection_years, 2)
        self.assertEqual(cfg.plan_response_deadline_days, 3)

        with connection.cursor() as cur:
            cur.execute(
                "SELECT tgname FROM pg_trigger "
                "WHERE NOT tgisinternal AND (tgname LIKE 'trg_%roads_%' OR tgname = 'trg_prevent_configversion_delete') "
                "ORDER BY tgname"
            )
            restored_triggers = [row[0] for row in cur.fetchall()]
            cur.execute(
                "SELECT proname FROM pg_proc "
                "WHERE proname = 'roadsync_prevent_configversion_delete'"
            )
            restored_procs = [row[0] for row in cur.fetchall()]
        self.assertEqual(
            restored_triggers,
            [
                "trg_audit_roads_configversion",
                "trg_audit_roads_road",
                "trg_audit_roads_roadsection",
                "trg_audit_roads_worktype",
                "trg_prevent_configversion_delete",
            ],
        )
        self.assertEqual(restored_procs, ["roadsync_prevent_configversion_delete"])
