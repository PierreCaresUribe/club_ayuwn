"""Arranque exclusivo de Render: migraciones serializadas y Gunicorn en Linux."""
import os
import subprocess
import sys
from pathlib import Path

import psycopg

from config.render_database_access import (
    connect_database, database_pair, grant_runtime_permissions,
    runtime_environment, validate_runtime_role, verify_runtime_connection,
    database_failure_reason, safe_sqlstate,
)


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_render")
    if os.environ["DJANGO_SETTINGS_MODULE"] != "config.settings_render":
        raise RuntimeError("Render requires its dedicated settings profile")
    if sys.platform == "win32":
        raise RuntimeError("This entry point runs on Render Linux, not on the development PC")
    os.chdir(Path(__file__).resolve().parent)

    runtime, migration = database_pair(os.environ)
    worker_env = runtime_environment(os.environ)
    migration_env = {**worker_env, "DATABASE_URL": os.environ["DATABASE_MIGRATION_URL"]}
    if "CLUB_INITIAL_ADMIN_PASSWORD" in os.environ:
        migration_env["CLUB_INITIAL_ADMIN_PASSWORD"] = os.environ["CLUB_INITIAL_ADMIN_PASSWORD"]
    stage = "connect_migration"
    try:
        with connect_database(migration, autocommit=True) as owner:
            print("Render: migration database connection verified.", flush=True)
            stage = "migration_lock"
            owner.execute("SELECT pg_advisory_lock(%s)", [792420180511])
            try:
                stage = "validate_runtime_role"
                validate_runtime_role(owner, runtime["USER"])
                for command, arguments, environment in (
                    ("check", ["--deploy", "--fail-level", "ERROR"], worker_env),
                    ("migrate", ["--noinput"], migration_env),
                    ("initialize_render_admin", [], migration_env),
                ):
                    stage = command
                    subprocess.run([sys.executable, "-B", "manage.py", command, *arguments], env=environment, check=True)
                stage = "grant_runtime_permissions"
                with owner.transaction():
                    grant_runtime_permissions(owner, runtime["USER"])
                stage = "connect_runtime"
                with connect_database(runtime) as app:
                    stage = "verify_runtime_permissions"
                    verify_runtime_connection(app, runtime["USER"])
            finally:
                owner.execute("SELECT pg_advisory_unlock(%s)", [792420180511])
    except psycopg.Error as error:
        raise RuntimeError(
            "Render database initialization failed "
            f"[stage={stage}; reason={database_failure_reason(error)}; sqlstate={safe_sqlstate(error)}]"
        ) from None

    os.execvpe("gunicorn", ["gunicorn", "config.wsgi:application", "--config", "gunicorn_render.py"], worker_env)


if __name__ == "__main__":
    main()
