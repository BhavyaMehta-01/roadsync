"""Create PostgreSQL audit actor validation and generic audit trigger functions."""
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
            CREATE OR REPLACE FUNCTION public.roadsync_validate_audit_actor()
            RETURNS TEXT
            LANGUAGE plpgsql
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_actor TEXT;
                v_digits TEXT;
            BEGIN
                v_actor := NULLIF(pg_catalog.btrim(pg_catalog.current_setting('app.actor', true)), '');
                IF v_actor IS NULL THEN
                    RAISE EXCEPTION 'Audit actor missing: app.actor must be set'
                        USING ERRCODE = 'P0001';
                END IF;

                IF v_actor ~ '^user:[1-9][0-9]*$' THEN
                    v_digits := pg_catalog.substr(v_actor, 6);
                    IF pg_catalog.char_length(v_digits) > 19
                       OR (pg_catalog.char_length(v_digits) = 19 AND v_digits > '9223372036854775807') THEN
                        RAISE EXCEPTION 'Invalid audit actor user ID out of bigint range: %', v_actor
                            USING ERRCODE = 'P0001';
                    END IF;
                    RETURN v_actor;
                END IF;

                IF v_actor ~ '^system:[A-Za-z0-9._-]+$' THEN
                    IF pg_catalog.char_length(v_actor) > 255 THEN
                        RAISE EXCEPTION 'Invalid audit actor length (max 255): %', pg_catalog.left(v_actor, 64)
                            USING ERRCODE = 'P0001';
                    END IF;
                    RETURN v_actor;
                END IF;

                IF v_actor = 'public:anonymous' THEN
                    RETURN v_actor;
                END IF;

                RAISE EXCEPTION 'Invalid audit actor format: %', v_actor
                    USING ERRCODE = 'P0001';
            END;
            $$;

            CREATE OR REPLACE FUNCTION public.roadsync_audit_trigger()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            SET search_path = pg_catalog, public
            AS $$
            DECLARE
                v_actor TEXT;
                v_actor_user_id BIGINT;
                v_old JSONB := NULL;
                v_new JSONB := NULL;
                v_record_id BIGINT;
                v_idx INTEGER;
            BEGIN
                IF TG_OP = 'DELETE' OR TG_OP = 'UPDATE' THEN
                    v_old := pg_catalog.to_jsonb(OLD);
                    FOR v_idx IN 0..(TG_NARGS - 1) LOOP
                        v_old := v_old - TG_ARGV[v_idx];
                    END LOOP;
                END IF;

                IF TG_OP = 'INSERT' OR TG_OP = 'UPDATE' THEN
                    v_new := pg_catalog.to_jsonb(NEW);
                    FOR v_idx IN 0..(TG_NARGS - 1) LOOP
                        v_new := v_new - TG_ARGV[v_idx];
                    END LOOP;
                END IF;

                IF TG_OP = 'UPDATE' AND v_new IS NOT DISTINCT FROM v_old THEN
                    RETURN NEW;
                END IF;

                v_actor := public.roadsync_validate_audit_actor();
                v_actor_user_id := CASE
                    WHEN v_actor LIKE 'user:%' THEN pg_catalog.substr(v_actor, 6)::bigint
                    ELSE NULL
                END;
                v_record_id := CASE
                    WHEN TG_OP = 'DELETE' THEN OLD.id
                    ELSE NEW.id
                END;

                INSERT INTO public.audit_log (
                    table_name,
                    operation,
                    record_id,
                    actor,
                    actor_user_id,
                    old_data,
                    new_data
                )
                VALUES (
                    TG_TABLE_NAME,
                    TG_OP,
                    v_record_id,
                    v_actor,
                    v_actor_user_id,
                    v_old,
                    v_new
                );

                RETURN COALESCE(NEW, OLD);
            END;
            $$;
            """,
            reverse_sql="""
            DROP FUNCTION IF EXISTS public.roadsync_audit_trigger();
            DROP FUNCTION IF EXISTS public.roadsync_validate_audit_actor();
            """,
        ),
    ]
