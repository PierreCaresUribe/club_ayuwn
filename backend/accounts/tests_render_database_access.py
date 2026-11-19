import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.render_database_access import database_pair, runtime_environment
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
