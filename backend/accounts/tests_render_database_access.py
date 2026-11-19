import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import psycopg

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.render_database_access import database_pair, runtime_environment, database_failure_reason, safe_sqlstate
from . import tests_render_configuration


class DatabaseSeparationTests(SimpleTestCase):
    def setUp(self):
        base = tests_render_configuration.RenderConfigurationTests()
        base.setUp()
        self.env = {
            **base.env,
            "DATABASE_MIGRATION_URL": base.env["DATABASE_URL"].replace("//demo:", "//migrator:"),
            "CLUB_INITIAL_ADMIN_PASSWORD": "synthetic-bootstrap-secret",
        }

    def test_distinct_logins_share_only_the_intended_database_and_tls_policy(self):
        runtime, migration = database_pair(self.env)
        self.assertEqual(runtime["USER"], "demo")
        self.assertEqual(migration["USER"], "migrator")
        self.assertEqual(runtime["OPTIONS"], migration["OPTIONS"])
        self.assertEqual(runtime["OPTIONS"]["sslmode"], "verify-full")

    def test_migration_connection_is_required_without_runtime_fallback(self):
        for value in (None, "", self.env["DATABASE_URL"]):
            environment = dict(self.env)
            if value is None:
                environment.pop("DATABASE_MIGRATION_URL")
            else:
                environment["DATABASE_MIGRATION_URL"] = value
            with self.subTest(value_is_missing=value is None), self.assertRaises(ImproperlyConfigured) as error:
                database_pair(environment)
            self.assertNotIn("synthetic", str(error.exception))

    def test_rejects_cross_database_and_cross_host_migrations(self):
        for old, new in (("/neondb?", "/another?"), ("ep-demo.", "ep-other.")):
            with self.subTest(change=old), self.assertRaises(ImproperlyConfigured):
                database_pair({**self.env, "DATABASE_MIGRATION_URL": self.env["DATABASE_MIGRATION_URL"].replace(old, new)})

    def test_migration_connection_cannot_downgrade_tls_or_use_pooler(self):
        for old, new in (("sslmode=require", "sslmode=disable"), ("ep-demo.", "ep-demo-pooler.")):
            with self.subTest(change=old), self.assertRaises(ImproperlyConfigured):
                database_pair({**self.env, "DATABASE_MIGRATION_URL": self.env["DATABASE_MIGRATION_URL"].replace(old, new)})

    def test_worker_environment_keeps_runtime_keys_and_removes_bootstrap_secrets(self):
        worker = runtime_environment(self.env)
        self.assertNotIn("DATABASE_MIGRATION_URL", worker)
        self.assertNotIn("CLUB_INITIAL_ADMIN_PASSWORD", worker)
        self.assertEqual(worker["DATABASE_URL"], self.env["DATABASE_URL"])
        self.assertEqual(worker["DJANGO_SECRET_KEY"], self.env["DJANGO_SECRET_KEY"])
        self.assertEqual(worker["JWT_SIGNING_KEY"], self.env["JWT_SIGNING_KEY"])
        self.assertIn("DATABASE_MIGRATION_URL", self.env)

    def test_clean_worker_process_cannot_read_bootstrap_secrets(self):
        environment = runtime_environment({**os.environ, **self.env})
        result = subprocess.run([
            sys.executable, "-B", "-c",
            "import os; assert 'DATABASE_MIGRATION_URL' not in os.environ; "
            "assert 'CLUB_INITIAL_ADMIN_PASSWORD' not in os.environ; "
            "assert os.environ['DATABASE_URL'].startswith('postgresql://demo:')",
        ], env=environment, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, "Worker environment contract failed")

    def test_entry_point_refuses_to_run_on_development_windows(self):
        if sys.platform != "win32":
            return
        import importlib.util
        path = Path(__file__).resolve().parents[1] / "start_render.py"
        spec = importlib.util.spec_from_file_location("render_entry_test", path)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        with patch.dict(os.environ, {**self.env, "DJANGO_SETTINGS_MODULE": "config.settings_render"}):
            with self.assertRaisesRegex(RuntimeError, "Render Linux"):
                entry.main()

    def test_database_errors_are_classified_without_returning_raw_messages(self):
        private = "postgresql://secret-user:private-password@private-host/database"
        cases = (
            (psycopg.OperationalError("certificate verify failed " + private), "TLS_CERTIFICATE_ERROR"),
            (psycopg.errors.InvalidPassword(private), "AUTHENTICATION_FAILED"),
            (psycopg.errors.InsufficientPrivilege(private), "DATABASE_PERMISSION_DENIED"),
            (psycopg.OperationalError("timeout expired " + private), "CONNECTION_TIMEOUT"),
            (psycopg.OperationalError("channel binding required " + private), "CHANNEL_BINDING_FAILED"),
        )
        for error, expected in cases:
            with self.subTest(reason=expected):
                self.assertEqual(database_failure_reason(error), expected)
                self.assertNotIn(private, database_failure_reason(error))

    def test_sqlstate_is_whitelisted_without_echoing_unexpected_values(self):
        self.assertEqual(safe_sqlstate(psycopg.errors.InvalidPassword()), "28P01")
        class Untrusted:
            sqlstate = "unexpected-private-server-message"
        self.assertEqual(safe_sqlstate(Untrusted()), "none")

    def test_startup_failure_identifies_phase_without_leaking_credentials(self):
        import importlib.util
        path = Path(__file__).resolve().parents[1] / "start_render.py"
        spec = importlib.util.spec_from_file_location("render_entry_error_test", path)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        previous_cwd = Path.cwd()
        try:
            with patch.dict(os.environ, {**self.env, "DJANGO_SETTINGS_MODULE": "config.settings_render"}), \
                 patch.object(entry.sys, "platform", "linux"), \
                 patch.object(entry, "connect_database", side_effect=psycopg.OperationalError(
                     "certificate verify failed postgresql://secret:private-password@host/database")):
                with self.assertRaises(RuntimeError) as error:
                    entry.main()
            text = str(error.exception)
            self.assertIn("stage=connect_migration", text)
            self.assertIn("TLS_CERTIFICATE_ERROR", text)
            self.assertNotIn("postgresql", text)
            self.assertNotIn("private-password", text)
        finally:
            os.chdir(previous_cwd)
