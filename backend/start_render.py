"""Arranque exclusivo de Render: migraciones serializadas y Gunicorn en Linux."""
import argparse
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


def run_manage(command, arguments, environment, *, timeout):
    print(f'Render: starting {command}.', flush=True)
    try:
        subprocess.run([sys.executable, '-u', '-B', 'manage.py', command, *arguments],
                       env={**environment, 'PYTHONUNBUFFERED':'1'}, check=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'Render: {command} exceeded its time limit; preparation was not confirmed.') from None
    except subprocess.CalledProcessError as error:
        raise RuntimeError(f'Render: {command} failed [exit={error.returncode}].') from None
    print(f'Render: completed {command}.', flush=True)


def main(*, mode='combined'):
    if mode not in {'combined','prepare','serve'}:
        raise ValueError('Unsupported Render startup mode')
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_render")
    if os.environ["DJANGO_SETTINGS_MODULE"] != "config.settings_render":
        raise RuntimeError("Render requires its dedicated settings profile")
    if sys.platform == "win32":
        raise RuntimeError("This entry point runs on Render Linux, not on the development PC")
    os.chdir(Path(__file__).resolve().parent)

    runtime, migration = database_pair(os.environ)
    worker_env = runtime_environment(os.environ)
    if mode == 'serve':
        print('Render: verifying prepared database with the runtime role.', flush=True)
        try:
            with connect_database(runtime, autocommit=True) as app:
                verify_runtime_connection(app, runtime['USER'])
        except psycopg.Error as error:
            raise RuntimeError('Render database verification failed '
                f'[stage=connect_runtime; reason={database_failure_reason(error)}; sqlstate={safe_sqlstate(error)}]') from None
        # --check exits before applying migrations. No migration-owner connection.
        run_manage('migrate', ['--check','--noinput','--skip-checks'], worker_env, timeout=60)
        print('Render: starting Gunicorn.', flush=True)
        os.execvpe('gunicorn', ['gunicorn','config.wsgi:application','--config','gunicorn_render.py'], worker_env)
        return
    migration_env = {**worker_env, "DATABASE_URL": os.environ["DATABASE_MIGRATION_URL"]}
    migration_env['PGAPPNAME'] = 'club-render-migrate'
    migration_env['PGOPTIONS'] = '-c lock_timeout=15000 -c statement_timeout=180000'
    if "CLUB_INITIAL_ADMIN_PASSWORD" in os.environ:
        migration_env["CLUB_INITIAL_ADMIN_PASSWORD"] = os.environ["CLUB_INITIAL_ADMIN_PASSWORD"]
    stage = "connect_migration"
    try:
        with connect_database(migration, autocommit=True) as owner:
            print("Render: migration database connection verified.", flush=True)
            stage = "migration_lock"
            owner.execute("SET statement_timeout='180s'")
            owner.execute("SET lock_timeout='15s'")
            print('Render: acquiring preparation lock.', flush=True)
            owner.execute("SELECT pg_advisory_lock(%s)", [792420180511])
            print('Render: preparation lock acquired.', flush=True)
            try:
                stage = "validate_runtime_role"
                validate_runtime_role(owner, runtime["USER"])
                for command, arguments, environment in (
                    ("check", ["--deploy", "--fail-level", "ERROR"], worker_env),
                    ("migrate", ["--noinput"], migration_env),
                    ("initialize_render_admin", [], migration_env),
                ):
                    stage = command
                    run_manage(command, arguments, environment, timeout=240 if command=='migrate' else 90)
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

    if mode == 'prepare':
        print('Render: database preparation completed. No web server started in build phase.', flush=True)
        return
    print('Render: starting Gunicorn.', flush=True)
    os.execvpe("gunicorn", ["gunicorn", "config.wsgi:application", "--config", "gunicorn_render.py"], worker_env)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--prepare-only', action='store_true')
    modes.add_argument('--serve-only', action='store_true')
    arguments=parser.parse_args()
    main(mode='prepare' if arguments.prepare_only else 'serve' if arguments.serve_only else 'combined')
