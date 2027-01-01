"""Attach PostgreSQL audit triggers to works tables."""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("works", "0001_initial"),
        ("audit", "0002_audit_triggers"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE TRIGGER trg_audit_works_work
                AFTER INSERT OR UPDATE OR DELETE ON works_work
                FOR EACH ROW
                EXECUTE FUNCTION public.roadsync_audit_trigger();

            CREATE TRIGGER trg_audit_works_workchangerequest
                AFTER INSERT OR UPDATE OR DELETE ON works_workchangerequest
                FOR EACH ROW
                EXECUTE FUNCTION public.roadsync_audit_trigger();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS trg_audit_works_workchangerequest ON works_workchangerequest;
            DROP TRIGGER IF EXISTS trg_audit_works_work ON works_work;
            """,
        ),
    ]
