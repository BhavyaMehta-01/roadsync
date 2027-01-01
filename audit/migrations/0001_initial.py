"""Create the audit_log PostgreSQL table."""
from django.db import migrations


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE TABLE audit_log (
                id BIGSERIAL PRIMARY KEY,
                table_name VARCHAR(63) NOT NULL,
                operation VARCHAR(10) NOT NULL CHECK (operation IN ('INSERT', 'UPDATE', 'DELETE')),
                record_id BIGINT NOT NULL,
                actor VARCHAR(255) NOT NULL,
                actor_user_id BIGINT NULL,
                old_data JSONB NULL,
                new_data JSONB NULL,
                changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            CREATE INDEX idx_audit_log_table_record ON audit_log (table_name, record_id);
            CREATE INDEX idx_audit_log_changed_at ON audit_log (changed_at);
            """,
            reverse_sql="""
            DROP TABLE IF EXISTS audit_log;
            """,
        ),
    ]
