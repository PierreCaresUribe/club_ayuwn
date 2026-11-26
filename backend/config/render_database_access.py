"""Privilegios de la base de demostración y secretos exclusivos del arranque."""
import re
import psycopg
from psycopg import sql
from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables

from .render_environment import render_environment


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
        cursor.execute("SELECT to_regclass('public.django_migrations')")
        if cursor.fetchone()[0] is not None:
            cursor.execute(sql.SQL(
                "REVOKE INSERT, UPDATE, DELETE ON TABLE public.django_migrations FROM {}"
            ).format(identifier))
        # Payment evidence and allocations are append-only for the web role.
        for table in ('club_banktransfer', 'club_banktransferevent', 'club_paymentcredit', 'club_chargecancellation', 'club_paymentrefund', 'club_paymentrefundevent', 'accounts_recoveryevent'):
            cursor.execute('SELECT to_regclass(%s)', ['public.'+table])
            if cursor.fetchone()[0] is not None:
                cursor.execute(sql.SQL('REVOKE UPDATE, DELETE ON TABLE {} FROM {}').format(
                    sql.Identifier('public', table), identifier))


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
            "has_table_privilege(current_user, 'public.django_migrations', 'INSERT,UPDATE,DELETE')"
        )
        account_access, migration_write = cursor.fetchone()
        if not account_access or migration_write:
            raise ImproperlyConfigured("Revisa los permisos de datos y el registro de migraciones.")
