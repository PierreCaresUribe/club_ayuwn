"""Docker-only bootstrap and runtime; cloud secrets are never accepted here."""
import json
import os
import sys

import psycopg
from psycopg import sql


def main(mode):
    if os.environ.get('DJANGO_SETTINGS_MODULE') != 'config.settings_demo':
        raise ValueError('Este iniciador requiere el perfil local de la entrega.')
    import django
    django.setup()
    from django.conf import settings
    from django.core.management import call_command
    from config.render_database_access import connect_database, grant_runtime_permissions, verify_runtime_connection
    database = settings.DATABASES['default']
    if not settings.LOCAL_DEMO or database['NAME'] != 'club_ayuwn_demo' or database['HOST'] != 'db':
        raise ValueError('Destino local no permitido.')
    if mode == 'initialize':
        if database['USER'] != 'club_demo_owner':
            raise ValueError('La preparación usa exclusivamente el propietario local.')
        with connect_database(database, autocommit=True) as owner:
            owner.execute('SELECT pg_advisory_lock(%s)', [792420180530])
            try:
                call_command('migrate', interactive=False, verbosity=0)
                from club.university_demo import initialize_content
                result = initialize_content({kind: os.environ[f'DEMO_{kind.upper()}_PASSWORD']
                    for kind in ('admin', 'teacher', 'guardian', 'student')})
                with owner.transaction():
                    if not owner.execute('SELECT 1 FROM pg_roles WHERE rolname=%s', ['club_demo_app']).fetchone():
                        owner.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(
                            sql.Identifier('club_demo_app'), sql.Literal(os.environ['DEMO_RUNTIME_PASSWORD'])))
                    grant_runtime_permissions(owner, 'club_demo_app')
                print(json.dumps(result), flush=True)
            finally:
                owner.execute('SELECT pg_advisory_unlock(%s)', [792420180530])
        return
    if mode != 'serve' or database['USER'] != 'club_demo_app':
        raise ValueError('El servicio solo admite el usuario operativo restringido.')
    with connect_database(database) as app:
        verify_runtime_connection(app, 'club_demo_app')
    call_command('migrate', check=True, interactive=False, skip_checks=True, verbosity=0)
    call_command('collectstatic', interactive=False, verbosity=0)
    os.execvp('gunicorn', ['gunicorn', 'config.wsgi:application', '--bind', '0.0.0.0:8000',
        '--workers', '1', '--threads', '2', '--timeout', '45', '--access-logfile', '-', '--error-logfile', '-'])


if __name__ == '__main__':
    try:
        main(sys.argv[1] if len(sys.argv) == 2 else '')
    except Exception as error:
        # No driver messages, URLs or values from environment in error output.
        print(json.dumps({'status': 'demo_start_failed', 'error': type(error).__name__}), flush=True)
        raise SystemExit(1)
