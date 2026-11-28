"""Cross-origin browser boundary; synthetic requests, no provider connections."""
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings
from accounts import tests_render_configuration as render_tests
from config.render_environment import render_environment


class PortalConfigurationTests(SimpleTestCase):
    def setUp(self):
        fixture = render_tests.RenderConfigurationTests()
        fixture.setUp()
        self.env = fixture.env

    def test_no_origin_means_no_browser_grants_and_old_environment_still_works(self):
        self.assertEqual(render_environment(self.env)['CORS_ALLOWED_ORIGINS'], [])

    def test_only_an_exact_https_render_origin_is_accepted(self):
        origin = 'https://club-ayuwn-web.onrender.com'
        self.assertEqual(render_environment({**self.env, 'CLUB_WEB_ORIGIN': origin})['CORS_ALLOWED_ORIGINS'], [origin])
        for value in ('*', 'null', 'http://club-ayuwn-web.onrender.com',
                      origin+'/', origin+'?secret=x', origin+':443', origin+'.evil.invalid',
                      'https://user:password@club-ayuwn-web.onrender.com',
                      'https://*.onrender.com', origin+',https://evil.invalid'):
            with self.subTest(value=value), self.assertRaises(ImproperlyConfigured):
                render_environment({**self.env, 'CLUB_WEB_ORIGIN': value})


@override_settings(
    MIDDLEWARE=['corsheaders.middleware.CorsMiddleware',
                'django.middleware.security.SecurityMiddleware',
                'django.contrib.sessions.middleware.SessionMiddleware',
                'django.contrib.auth.middleware.AuthenticationMiddleware'],
    ALLOWED_HOSTS=['testserver'],
    CORS_ALLOWED_ORIGINS=['https://club-ayuwn-web.onrender.com'],
    CORS_ALLOW_ALL_ORIGINS=False, CORS_ALLOW_CREDENTIALS=False,
    CORS_URLS_REGEX=r'^/api/', CORS_ALLOW_HEADERS=['authorization', 'content-type'],
    CORS_ALLOW_METHODS=['GET', 'HEAD', 'POST', 'PATCH', 'OPTIONS'],
)
class PortalCorsTests(SimpleTestCase):
    origin = 'https://club-ayuwn-web.onrender.com'

    def preflight(self, origin=None, **extra):
        return self.client.options('/api/auth/login/', HTTP_ORIGIN=origin or self.origin,
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST',
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS='authorization, content-type', **extra)

    def test_preflight_allows_explicit_bearer_header_without_cookies(self):
        result = self.preflight()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result['Access-Control-Allow-Origin'], self.origin)
        self.assertIn('authorization', result['Access-Control-Allow-Headers'])
        self.assertNotIn('Access-Control-Allow-Credentials', result)
        self.assertIn('origin', result.get('Vary', '').lower())

    def test_other_origins_never_receive_cors_grants(self):
        for origin in ('https://evil.invalid', 'null', 'http://club-ayuwn-web.onrender.com',
                       self.origin+'.evil.invalid'):
            with self.subTest(origin=origin):
                self.assertNotIn('Access-Control-Allow-Origin', self.preflight(origin))

    def test_cors_does_not_authenticate_or_bypass_permissions(self):
        result = self.client.get('/api/alumnas/', HTTP_ORIGIN=self.origin)
        self.assertEqual(result.status_code, 401)
        self.assertEqual(result['Access-Control-Allow-Origin'], self.origin)

    def test_non_api_routes_do_not_receive_cors_grants(self):
        for path in ('/healthz/', '/admin/login/', '/activar/', '/pagos/flow/retorno/'):
            result = self.client.options(path, HTTP_ORIGIN=self.origin,
                HTTP_ACCESS_CONTROL_REQUEST_METHOD='GET')
            self.assertNotIn('Access-Control-Allow-Origin', result)

    def test_native_requests_without_origin_are_unchanged(self):
        result = self.client.get('/api/alumnas/')
        self.assertEqual(result.status_code, 401)
        self.assertNotIn('Access-Control-Allow-Origin', result)

    @override_settings(CORS_ALLOWED_ORIGINS=[])
    def test_disabled_portal_does_not_grant_any_browser_origin(self):
        self.assertNotIn('Access-Control-Allow-Origin', self.preflight())
