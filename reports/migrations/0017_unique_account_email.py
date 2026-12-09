from django.db import migrations, models
from django.db.models.functions import Lower, Trim


def add_email_guard(apps, schema_editor):
    # Protect new assignments while allowing accounts to keep existing addresses.
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute("""
            CREATE FUNCTION reports_guard_account_email() RETURNS trigger
            LANGUAGE plpgsql VOLATILE AS $$
            DECLARE
                email_key text := LOWER(TRIM(NEW.email));
            BEGIN
                IF email_key = '' OR (TG_OP = 'UPDATE' AND email_key = LOWER(TRIM(OLD.email))) THEN
                    RETURN NEW;
                END IF;

                PERFORM pg_advisory_xact_lock(hashtextextended('reports_user.email:' || email_key, 0));
                IF EXISTS (SELECT 1 FROM reports_user WHERE LOWER(TRIM(email)) = email_key) THEN
                    RAISE unique_violation USING
                        CONSTRAINT = 'reports_user_unique_email',
                        MESSAGE = 'This email address is already in use.';
                END IF;
                RETURN NEW;
            END;
            $$
        """)
        schema_editor.execute("""
            CREATE TRIGGER reports_guard_account_email
            BEFORE INSERT OR UPDATE OF email ON reports_user
            FOR EACH ROW EXECUTE FUNCTION reports_guard_account_email()
        """)
    elif schema_editor.connection.vendor == 'sqlite':
        schema_editor.execute("""
            CREATE TRIGGER reports_guard_account_email_insert
            BEFORE INSERT ON reports_user
            WHEN TRIM(NEW.email) <> ''
            BEGIN
                SELECT RAISE(ABORT, 'reports_user_unique_email') WHERE EXISTS (
                    SELECT 1 FROM reports_user WHERE LOWER(TRIM(email)) = LOWER(TRIM(NEW.email))
                );
            END
        """)
        schema_editor.execute("""
            CREATE TRIGGER reports_guard_account_email_update
            BEFORE UPDATE OF email ON reports_user
            WHEN TRIM(NEW.email) <> '' AND LOWER(TRIM(NEW.email)) <> LOWER(TRIM(OLD.email))
            BEGIN
                SELECT RAISE(ABORT, 'reports_user_unique_email') WHERE EXISTS (
                    SELECT 1 FROM reports_user WHERE LOWER(TRIM(email)) = LOWER(TRIM(NEW.email))
                );
            END
        """)


def remove_email_guard(apps, schema_editor):
    if schema_editor.connection.vendor == 'postgresql':
        schema_editor.execute('DROP TRIGGER reports_guard_account_email ON reports_user')
        schema_editor.execute('DROP FUNCTION reports_guard_account_email()')
    elif schema_editor.connection.vendor == 'sqlite':
        schema_editor.execute('DROP TRIGGER reports_guard_account_email_insert')
        schema_editor.execute('DROP TRIGGER reports_guard_account_email_update')


class Migration(migrations.Migration):
    dependencies = [('reports', '0016_report_validator_name')]

    operations = [
        migrations.AddIndex(
            model_name='user',
            index=models.Index(Lower(Trim('email')), name='reports_user_email_lookup'),
        ),
        migrations.RunPython(add_email_guard, remove_email_guard),
    ]
