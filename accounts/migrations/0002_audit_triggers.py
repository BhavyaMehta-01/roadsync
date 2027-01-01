"""Attach PostgreSQL audit triggers to accounts_user and accounts_department."""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
        ("audit", "0002_audit_triggers"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE TRIGGER trg_audit_accounts_user
                AFTER INSERT OR UPDATE OR DELETE ON accounts_user
                FOR EACH ROW
                EXECUTE FUNCTION roadsync_audit_trigger('password', 'last_login');

            CREATE TRIGGER trg_audit_accounts_department
                AFTER INSERT OR UPDATE OR DELETE ON accounts_department
                FOR EACH ROW
                EXECUTE FUNCTION roadsync_audit_trigger();
            """,
            reverse_sql="""
            DROP TRIGGER IF EXISTS trg_audit_accounts_department ON accounts_department;
            DROP TRIGGER IF EXISTS trg_audit_accounts_user ON accounts_user;
            """,
        ),
    ]
