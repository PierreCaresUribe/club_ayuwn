from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase
from pathlib import Path

import certifi

from config.render_environment import render_environment


class RenderConfigurationTests(SimpleTestCase):
    def setUp(self):
        # Synthetic values, never read the developer's .env or contact Neon.
        self.env = {
            'DJANGO_SECRET_KEY': 'test-only-Django-key-do-not-use-in-a-deployment-' * 2,
            'JWT_SIGNING_KEY': 'test-only-independent-JWT-key-do-not-use',
            'RENDER_EXTERNAL_HOSTNAME': 'club-ayuwn-demo.onrender.com',
            'DATABASE_URL': 'postgresql://demo:synthetic%40password@ep-demo.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require',
        }

    def test_profile_uses_only_configured_neon_and_https_origin(self):
        config = render_environment(self.env)
        self.assertFalse(config['DEBUG'])
        self.assertEqual(config['ALLOWED_HOSTS'], ['club-ayuwn-demo.onrender.com'])
        self.assertEqual(config['ACCOUNT_ACTIVATION_URL'], 'https://club-ayuwn-demo.onrender.com/activar/')
        database = config['DATABASES']['default']
        self.assertEqual(database['PASSWORD'], 'synthetic@password')
        self.assertEqual(database['NAME'], 'neondb')
        self.assertEqual(database['OPTIONS']['sslmode'], 'verify-full')
        self.assertEqual(database['OPTIONS']['sslrootcert'], certifi.where())
        self.assertTrue(Path(database['OPTIONS']['sslrootcert']).is_file())
        self.assertEqual(database['OPTIONS']['channel_binding'], 'require')
        self.assertEqual(database['CONN_MAX_AGE'], 0)

    def test_missing_configuration_never_falls_back_to_local_database(self):
        for key in self.env:
            with self.subTest(key=key):
                data = {k: v for k, v in self.env.items() if k != key}
                with self.assertRaises(ImproperlyConfigured):
                    render_environment(data)

    def test_rejects_weak_shared_or_default_keys_without_echoing_them(self):
        for changes in (
            {'DJANGO_SECRET_KEY': 'x' * 64}, {'JWT_SIGNING_KEY': 'short'},
            {'JWT_SIGNING_KEY': self.env['DJANGO_SECRET_KEY']},
            {'DJANGO_SECRET_KEY': 'django-insecure-' + 'unsafe-secret' * 8},
        ):
            with self.subTest(changes=list(changes)):
                with self.assertRaises(ImproperlyConfigured) as error:
                    render_environment({**self.env, **changes})
                for value in changes.values():
                    self.assertNotIn(value, str(error.exception))

    def test_rejects_wildcards_other_domains_and_origin_injection(self):
        for host in ('*', 'localhost', 'club.example', 'https://club.onrender.com', 'club.onrender.com/evil', 'club.onrender.com:8000', '-club.onrender.com'):
            with self.subTest(host=host), self.assertRaises(ImproperlyConfigured):
                render_environment({**self.env, 'RENDER_EXTERNAL_HOSTNAME': host})

    def test_rejects_database_downgrades_pooler_and_arbitrary_options(self):
        base = 'postgresql://demo:synthetic@ep-demo.us-east-2.aws.neon.tech/neondb'
        for value in (
            '', 'postgresql://demo:synthetic@127.0.0.1/club_ayuwn',
            base + '?sslmode=disable', base + '?sslmode=prefer',
            base + '?sslmode=require&sslmode=disable', base + '?channel_binding=disable',
            base + '?options=bad', base + '#secret', base + '/another',
            base.replace('ep-demo.', 'ep-demo-pooler.'),
            base.replace('synthetic@', '@'),
        ):
            with self.subTest(case=value.split('@')[-1]):
                with self.assertRaises(ImproperlyConfigured) as error:
                    render_environment({**self.env, 'DATABASE_URL': value})
                self.assertNotIn('synthetic', str(error.exception))

    def test_local_database_password_and_host_override_are_ignored(self):
        config = render_environment({**self.env, 'DB_PASSWORD': 'local-secret', 'ALLOWED_HOSTS': '*', 'DEBUG': 'True', 'ACCOUNT_ACTIVATION_URL': 'http://attacker.example/activar/'})
        self.assertFalse(config['DEBUG'])
        self.assertNotEqual(config['DATABASES']['default']['PASSWORD'], 'local-secret')
        self.assertEqual(config['ALLOWED_HOSTS'], ['club-ayuwn-demo.onrender.com'])
        self.assertEqual(config['ACCOUNT_ACTIVATION_URL'], 'https://club-ayuwn-demo.onrender.com/activar/')

    def test_health_returns_only_liveness_without_using_database(self):
        response = self.client.get('/healthz/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(self.client.post('/healthz/', {}).status_code, 405)
