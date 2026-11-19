"""Arranque exclusivo de Render: migraciones serializadas y Gunicorn en Linux."""
import os
import subprocess
import sys
from pathlib import Path

import psycopg

from config.render_database_access import (
    connect_database, database_pair, grant_runtime_permissions,
    runtime_environment, validate_runtime_role, verify_runtime_connection,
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
    try:
        with connect_database(migration, autocommit=True) as owner:
            owner.execute("SELECT pg_advisory_lock(%s)", [792420180511])
            try:
                validate_runtime_role(owner, runtime["USER"])
                for command, arguments, environment in (
                    ("check", ["--deploy", "--fail-level", "ERROR"], worker_env),
                    ("migrate", ["--noinput"], migration_env),
                    ("initialize_render_admin", [], migration_env),
                ):
                    subprocess.run([sys.executable, "-B", "manage.py", command, *arguments], env=environment, check=True)
                with owner.transaction():
                    grant_runtime_permissions(owner, runtime["USER"])
                with connect_database(runtime) as app:
                    verify_runtime_connection(app, runtime["USER"])
            finally:
                owner.execute("SELECT pg_advisory_unlock(%s)", [792420180511])
    except psycopg.Error:
        raise RuntimeError("Render database initialization failed; check TLS, credentials and permissions") from None

    os.execvpe("gunicorn", ["gunicorn", "config.wsgi:application", "--config", "gunicorn_render.py"], worker_env)


if __name__ == "__main__":
    main()
