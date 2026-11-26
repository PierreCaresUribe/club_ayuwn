import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase
from .tests_render_configuration import RenderConfigurationTests


class RenderStartupTests(SimpleTestCase):
    def setUp(self):
        spec=importlib.util.spec_from_file_location('isolated_render_startup',Path(__file__).parents[1]/'start_render.py')
        self.entry=importlib.util.module_from_spec(spec); spec.loader.exec_module(self.entry)
        fixture=RenderConfigurationTests(); fixture.setUp()
        self.environment={**fixture.env,'DJANGO_SETTINGS_MODULE':'config.settings_render',
            'DATABASE_MIGRATION_URL':fixture.env['DATABASE_URL'].replace('//demo:','//migrator:'),
            'CLUB_INITIAL_ADMIN_PASSWORD':'synthetic-bootstrap'}
        self.old_cwd=Path.cwd()
        self.addCleanup(os.chdir,self.old_cwd)

    @contextlib.contextmanager
    def startup(self):
        self.owner=MagicMock(); self.app=MagicMock()
        def connect(database,**options):
            context=MagicMock()
            context.__enter__.return_value=self.owner if database['USER']=='migrator' else self.app
            return context
        with patch.dict(os.environ,self.environment), patch.object(self.entry.sys,'platform','linux'), \
             patch.object(self.entry,'connect_database',side_effect=connect) as connections, \
             patch.object(self.entry,'validate_runtime_role'),patch.object(self.entry,'grant_runtime_permissions'), \
             patch.object(self.entry,'verify_runtime_connection'),patch.object(self.entry,'run_manage') as manage, \
             patch.object(self.entry.os,'execvpe') as execute,contextlib.redirect_stdout(io.StringIO()):
            yield connections,manage,execute

    def test_build_prepares_database_and_never_starts_web_server(self):
        with self.startup() as (connections,manage,execute):
            self.entry.main(mode='prepare')
            self.assertEqual([call.args[0] for call in manage.call_args_list],['check','migrate','initialize_render_admin'])
            migration=manage.call_args_list[1]
            self.assertIn('lock_timeout=15000',migration.args[2]['PGOPTIONS'])
            self.assertIn('statement_timeout=180000',migration.args[2]['PGOPTIONS'])
            self.assertEqual(migration.kwargs['timeout'],240)
            self.assertEqual(connections.call_args_list[0].args[0]['USER'],'migrator')
            execute.assert_not_called()

    def test_serve_uses_runtime_only_checks_migrations_and_strips_owner_secrets(self):
        with self.startup() as (connections,manage,execute):
            self.entry.main(mode='serve')
            self.assertEqual(connections.call_count,1)
            self.assertEqual(connections.call_args.args[0]['USER'],'demo')
            self.assertEqual(manage.call_args.args[:2],('migrate',['--check','--noinput','--skip-checks']))
            worker=execute.call_args.args[2]
            self.assertNotIn('DATABASE_MIGRATION_URL',worker)
            self.assertNotIn('CLUB_INITIAL_ADMIN_PASSWORD',worker)
            self.assertEqual(worker['DATABASE_URL'],self.environment['DATABASE_URL'])
            self.assertEqual(execute.call_args.args[0],'gunicorn')
            self.owner.execute.assert_not_called()

    def test_unapplied_migrations_stop_serve_before_gunicorn(self):
        with self.startup() as (_,manage,execute):
            manage.side_effect=RuntimeError('migrations not prepared')
            with self.assertRaises(RuntimeError): self.entry.main(mode='serve')
            execute.assert_not_called()

    def test_failed_build_preparation_never_starts_server_and_unlocks(self):
        with self.startup() as (_,manage,execute):
            manage.side_effect=RuntimeError('synthetic failure')
            with self.assertRaises(RuntimeError):self.entry.main(mode='prepare')
            execute.assert_not_called()
            self.assertIn('pg_advisory_unlock',self.owner.execute.call_args.args[0])

    def test_command_output_is_unbuffered_and_has_deadline(self):
        with patch.object(self.entry.subprocess,'run') as run,contextlib.redirect_stdout(io.StringIO()):
            self.entry.run_manage('migrate',['--noinput'],{'DATABASE_URL':'synthetic-private'},timeout=240)
        self.assertEqual(run.call_args.args[0][1:3],['-u','-B'])
        self.assertTrue(run.call_args.kwargs['check'])
        self.assertEqual(run.call_args.kwargs['timeout'],240)
        self.assertEqual(run.call_args.kwargs['env']['PYTHONUNBUFFERED'],'1')

    def test_timeout_and_child_failure_report_phase_without_secret_command(self):
        for error in (subprocess.TimeoutExpired(['synthetic-private'],3),subprocess.CalledProcessError(1,['synthetic-private'])):
            with patch.object(self.entry.subprocess,'run',side_effect=error),contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(RuntimeError) as caught:
                    self.entry.run_manage('migrate',[],{'DATABASE_URL':'synthetic-private'},timeout=3)
            self.assertIn('migrate',str(caught.exception))
            self.assertNotIn('synthetic-private',str(caught.exception))
