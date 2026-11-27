"""Privilegios de la base de demostración y secretos exclusivos del arranque."""
import re
import psycopg
from psycopg import sql
from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables

from .render_environment import render_environment
from .audit_permissions import APPEND_ONLY_TABLES, PERIOD_TABLE, PERIOD_CLOSE_COLUMNS, PERIOD_TRIGGER


@sensitive_variables()
def database_failure_reason(error):
    """Classify errors without logging server messages, URLs or credentials."""
    message = str(error).lower()
    if "certificate" in message or "sslrootcert" in message:
        return "TLS_CERTIFICATE_ERROR"
    if getattr(error, "sqlstate", None) == "28P01" or "password authentication failed" in message:
        return "AUTHENTICATION_FAILED"
    if "channel binding" in message:
        return "CHANNEL_BINDING_FAILED"
    if "timeout" in message or "timed out" in message:
        return "CONNECTION_TIMEOUT"
    if getattr(error, "sqlstate", None) == "42501":
        return "DATABASE_PERMISSION_DENIED"
    if isinstance(error, psycopg.OperationalError):
        return "DATABASE_CONNECTION_FAILED"
    return "DATABASE_OPERATION_FAILED"


def safe_sqlstate(error):
    state = getattr(error, "sqlstate", None)
    return state if isinstance(state, str) and re.fullmatch(r"[0-9A-Z]{5}", state) else "none"


@sensitive_variables()
def database_pair(environ):
    runtime = render_environment(environ)["DATABASES"]["default"]
    migration_url = environ.get("DATABASE_MIGRATION_URL", "")
    if not migration_url:
        raise ImproperlyConfigured("Falta la conexión exclusiva de migraciones de Render.")
    migration = render_environment({**environ, "DATABASE_URL": migration_url})["DATABASES"]["default"]
    if any(runtime[key] != migration[key] for key in ("HOST", "PORT", "NAME")):
        raise ImproperlyConfigured("Ambas conexiones deben apuntar a la misma base y servidor.")
    if runtime["USER"] == migration["USER"]:
        raise ImproperlyConfigured("Migraciones y aplicación requieren usuarios de base diferentes.")
    return runtime, migration


@sensitive_variables()
def runtime_environment(environ):
    # exec replaces the process with this explicit environment. These secrets
    # must not be inherited by Gunicorn or its workers.
    return {key: value for key, value in environ.items() if key not in {
        "DATABASE_MIGRATION_URL", "CLUB_INITIAL_ADMIN_PASSWORD",
    }}


@sensitive_variables()
def connect_database(database, **options):
    return psycopg.connect(
        host=database["HOST"], port=database["PORT"], dbname=database["NAME"],
        user=database["USER"], password=database["PASSWORD"],
        **database.get("OPTIONS", {}), **options,
    )


def validate_runtime_role(connection, role):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT oid, rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, "
            "rolreplication, rolbypassrls FROM pg_roles WHERE rolname = %s", [role],
        )
        row = cursor.fetchone()
        if not row or not row[1] or any(row[2:]):
            raise ImproperlyConfigured("El usuario operativo debe existir y carecer de atributos administrativos.")
        oid = row[0]
        cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = %s)", [oid])
        if cursor.fetchone()[0]:
            raise ImproperlyConfigured("El usuario operativo no debe pertenecer a otros roles.")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datdba = %s) "
            "OR EXISTS (SELECT 1 FROM pg_namespace WHERE nspowner = %s) "
            "OR EXISTS (SELECT 1 FROM pg_class WHERE relowner = %s)", [oid, oid, oid],
        )
        if cursor.fetchone()[0]:
            raise ImproperlyConfigured("El usuario operativo no debe ser propietario de bases, esquemas o tablas.")


def grant_runtime_permissions(connection, role):
    """Run as migration owner, inside one transaction, only in the demo DB."""
    validate_runtime_role(connection, role)
    identifier = sql.Identifier(role)
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database()")
        database = sql.Identifier(cursor.fetchone()[0])
        # PUBLIC grants are inherited by every login, even NOINHERIT roles.
        cursor.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cursor.execute(sql.SQL("REVOKE TEMPORARY ON DATABASE {} FROM PUBLIC").format(database))
        cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON DATABASE {} FROM {}").format(database, identifier))
        cursor.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(database, identifier))
        cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON SCHEMA public FROM {}").format(identifier))
        cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(identifier))
        cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}").format(identifier))
        cursor.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(identifier))
        cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {}").format(identifier))
        cursor.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(identifier))
        cursor.execute(sql.SQL(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
        ).format(identifier))
        cursor.execute(sql.SQL(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {}"
        ).format(identifier))
        # PUBLIC privileges and explicit column grants survive a table-level
        # REVOKE. Remove both before assigning the narrow evidence policy.
        protected = [*APPEND_ONLY_TABLES, PERIOD_TABLE, 'django_migrations']
        cursor.execute('''SELECT c.relname, array_agg(a.attname ORDER BY a.attnum)
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
            WHERE n.nspname='public' AND c.relname=ANY(%s)
            GROUP BY c.relname ORDER BY c.relname''', [protected])
        for table, columns in cursor.fetchall():
            relation = sql.Identifier('public', table)
            cursor.execute(sql.SQL('REVOKE UPDATE, DELETE, TRUNCATE ON TABLE {} FROM {}, PUBLIC').format(
                relation, identifier))
            cursor.execute(sql.SQL('REVOKE UPDATE ({}) ON TABLE {} FROM {}, PUBLIC').format(
                sql.SQL(', ').join(map(sql.Identifier, columns)), relation, identifier))
            if table == 'django_migrations':
                cursor.execute(sql.SQL('REVOKE INSERT ON TABLE {} FROM {}, PUBLIC').format(relation, identifier))
                cursor.execute(sql.SQL('REVOKE INSERT ({}) ON TABLE {} FROM {}, PUBLIC').format(
                    sql.SQL(', ').join(map(sql.Identifier, columns)), relation, identifier))
            if table == PERIOD_TABLE:
                cursor.execute(sql.SQL('GRANT UPDATE ({}) ON TABLE {} TO {}').format(
                    sql.SQL(', ').join(map(sql.Identifier, PERIOD_CLOSE_COLUMNS)), relation, identifier))


def verify_runtime_connection(connection, role):
    validate_runtime_role(connection, role)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_user = %s, "
            "has_database_privilege(current_user, current_database(), 'CREATE'), "
            "has_database_privilege(current_user, current_database(), 'TEMPORARY'), "
            "has_schema_privilege(current_user, 'public', 'CREATE')", [role],
        )
        correct_user, create_schema, temporary, create_table = cursor.fetchone()
        if not correct_user or create_schema or temporary or create_table:
            raise ImproperlyConfigured("La conexión operativa conserva permisos de creación no permitidos.")
        cursor.execute(
            "SELECT has_table_privilege(current_user, 'public.accounts_user', 'SELECT') "
            "AND has_table_privilege(current_user, 'public.accounts_user', 'INSERT') "
            "AND has_table_privilege(current_user, 'public.accounts_user', 'UPDATE') "
            "AND has_table_privilege(current_user, 'public.accounts_user', 'DELETE'), "
            "has_table_privilege(current_user, 'public.django_migrations', 'INSERT,UPDATE,DELETE,TRUNCATE') "
            "OR has_any_column_privilege(current_user, 'public.django_migrations', 'INSERT,UPDATE')"
        )
        account_access, migration_write = cursor.fetchone()
        if not account_access or migration_write:
            raise ImproperlyConfigured("Revisa los permisos de datos y el registro de migraciones.")
        cursor.execute('''SELECT name FROM unnest(%s::text[]) AS evidence(name)
            CROSS JOIN LATERAL (SELECT to_regclass('public.' || name) AS oid) relation
            WHERE CASE WHEN relation.oid IS NULL THEN true ELSE
                NOT has_table_privilege(current_user, relation.oid, 'SELECT')
                OR NOT has_table_privilege(current_user, relation.oid, 'INSERT')
                OR has_table_privilege(current_user, relation.oid, 'UPDATE,DELETE,TRUNCATE')
                OR has_any_column_privilege(current_user, relation.oid, 'UPDATE') END''',
            [list(APPEND_ONLY_TABLES)])
        if cursor.fetchall():
            raise ImproperlyConfigured('Los historiales requieren lectura e inserción, sin modificación ni borrado.')
        cursor.execute('''SELECT
            NOT has_table_privilege(current_user, 'public.club_studentgroupperiod', 'UPDATE,DELETE,TRUNCATE'),
            bool_and(has_column_privilege(current_user, 'public.club_studentgroupperiod', a.attname, 'UPDATE')
                = (a.attname=ANY(%s))),
            EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='public.club_studentgroupperiod'::regclass
                AND tgname=%s AND tgenabled IN ('O','A') AND NOT tgisinternal)
            FROM pg_attribute a WHERE a.attrelid='public.club_studentgroupperiod'::regclass
                AND a.attnum>0 AND NOT a.attisdropped''', [list(PERIOD_CLOSE_COLUMNS), PERIOD_TRIGGER])
        if cursor.fetchone() != (True, True, True):
            raise ImproperlyConfigured('Los períodos de grupo solo pueden registrar su primer cierre autorizado.')
