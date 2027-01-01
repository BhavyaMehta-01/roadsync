"""Attach PostgreSQL audit triggers to roads tables."""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("roads", "0001_initial"),
        ("audit", "0002_audit_triggers"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE TRIGGER trg_audit_roads_worktype
                AFTER INSERT OR UPDATE OR DELETE ON roads_worktype
                FOR EACH ROW
                EXECUTE FUNCTION public.roadsync_audit_trigger();

            CREATE TRIGGER trg_audit_roads_road
                AFTER INSERT OR UPDATE OR DELETE ON roads_road
                FOR EACH ROW
                EXECUTE FUNCTION public.roadsync_audit_trigger();

            CREATE TRIGGER trg_audit_roads_roadsection
                AFTER INSERT OR UPDATE OR DELETE ON roads_roadsection
                FOR EACH ROW
                EXECUTE FUNCTION public.roadsync_audit_trigger();

            CREATE TRIGGER trg_audit_roads_configversion
                AFTER INSERT OR UPDATE OR DELETE ON roads_configversion
                FOR EACH ROW
                EXECUTE FUNCTION public.roadsync_audit_trigger();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS trg_audit_roads_configversion ON roads_configversion;
            DROP TRIGGER IF EXISTS trg_audit_roads_roadsection ON roads_roadsection;
            DROP TRIGGER IF EXISTS trg_audit_roads_road ON roads_road;
            DROP TRIGGER IF EXISTS trg_audit_roads_worktype ON roads_worktype;
            """,
        ),
    ]
