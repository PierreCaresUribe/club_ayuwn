"""QR decoded independently; links exercise the existing activation API."""
from array import array
from base64 import b64decode
from datetime import timedelta
import json
import re
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
import png
import zxingcpp
from rest_framework.test import APIClient

from .activation_invitation import activation_base_url, build_activation_invitation
from .models import AccountActivation, AccountRegistration, AuthSession, User, UserRole
from .tests_activation_service import PASSWORD_A
from .tokens import ACCESS_TOKEN_LIFETIME, issue_access_token


def read_qr(encoded):
    width, height, rows, info = png.Reader(bytes=b64decode(encoded, validate=True)).asDirect()
    levels = (1 << info['bitdepth']) - 1
    pixels = array('B', (round(value * 255 / levels) for row in rows for value in row))
    result = zxingcpp.read_barcode(memoryview(pixels).cast('B', shape=(height, width)))
    if result is None:
        raise AssertionError('QR could not be decoded independently')
    return result.text


def activation_input(link):
    data = parse_qs(urlsplit(link).fragment, strict_parsing=True)
    return {'username': data['u'][0], 'code': data['c'][0], 'new_password': PASSWORD_A}


@override_settings(ACCOUNT_ACTIVATION_URL='https://club.example/activar/', DEBUG=False)
class InvitationRepresentationTests(SimpleTestCase):
    def test_qr_decodes_to_exact_same_link_and_fragment_contains_invitation(self):
        result = build_activation_invitation('rocio.mella', 'ABCD-EFGH-JKLM')
        self.assertEqual(read_qr(result['qr_png']), result['url'])
        parts = urlsplit(result['url'])
        self.assertEqual(parts.query, '')
        self.assertEqual(parts.path, '/activar/')
        self.assertEqual(activation_input(result['url'])['code'], 'ABCD-EFGH-JKLM')
        self.assertFalse(result['local_only'])

    def test_username_is_encoded_without_injecting_url_fields(self):
        result = build_activation_invitation('rocío+prueba@club.example', 'ABCD-EFGH-JKLM')
        self.assertEqual(activation_input(read_qr(result['qr_png']))['username'], 'rocío+prueba@club.example')
        self.assertEqual(set(parse_qs(urlsplit(result['url']).fragment)), {'v', 'u', 'c'})

    def test_long_username_qr_remains_readable(self):
        result = build_activation_invitation('a' * 150, 'ABCD-EFGH-JKLM')
        self.assertEqual(read_qr(result['qr_png']), result['url'])

    def test_invalid_or_insecure_configuration_is_rejected(self):
        for base in (
            'http://club.example/activar/', 'javascript:alert(1)',
            'https://user:password@club.example/activar/', 'https://club.example/activar/?tracking=yes',
            'https://club.example/activar/#code', 'https://club.example/other/',
            'https://club.example:99999/activar/', ' https://club.example/activar/',
            'https://club.example/acti\nvar/', 'http://10.0.2.2:8000/activar/',
        ):
            with self.subTest(base=base), override_settings(ACCOUNT_ACTIVATION_URL=base):
                with self.assertRaises(ImproperlyConfigured):
                    activation_base_url()

    @override_settings(DEBUG=True)
    def test_development_http_is_limited_to_loopback_and_emulator(self):
        for base in ('http://10.0.2.2:8000/activar/', 'http://127.0.0.1:8000/activar/', 'http://localhost:8000/activar/'):
            with override_settings(ACCOUNT_ACTIVATION_URL=base):
                self.assertTrue(build_activation_invitation('rocio.mella', 'ABCD-EFGH-JKLM')['local_only'])
        with override_settings(ACCOUNT_ACTIVATION_URL='http://example.com/activar/'):
            with self.assertRaises(ImproperlyConfigured):
                activation_base_url()


@override_settings(ACCOUNT_ACTIVATION_URL='https://club.example/activar/')
class InvitationApiTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='elena.vega', role=UserRole.SUPER_ADMIN)
        session = AuthSession.objects.create(user=self.admin, expires_at=timezone.now() + ACCESS_TOKEN_LIFETIME)
        self.admin_client = APIClient()
        self.admin_client.credentials(HTTP_AUTHORIZATION='Bearer ' + issue_access_token(session))
        self.public_client = APIClient()
        self.request_id = str(uuid4())
        self.data = {'first_name': 'Rocio', 'last_name': 'Mella', 'role': UserRole.GUARDIAN, 'contact_phone': '+56912345678', 'request_id': self.request_id}
        self.created = self.admin_client.post('/api/accounts/registro-pendiente/', self.data, format='json').data
        self.invitation = self.created['activation']['invitation']

    def activate(self, link):
        return self.public_client.post('/api/auth/activate/', activation_input(link), format='json')

    def test_link_and_qr_consume_exactly_one_invitation_across_channels(self):
        self.assertEqual(read_qr(self.invitation['qr_png']), self.invitation['url'])
        self.assertEqual(self.activate(self.invitation['url']).status_code, 200)
        reused = self.activate(read_qr(self.invitation['qr_png']))
        self.assertEqual(reused.status_code, 400)
        user = User.objects.get(pk=self.created['id'])
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password(PASSWORD_A))
        self.assertEqual(user.role, UserRole.GUARDIAN)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertEqual(AccountActivation.objects.filter(consumed_at__isnull=False).count(), 1)

    def test_link_rejects_personal_data_with_extra_words_without_consuming_code(self):
        created = self.admin_client.post('/api/accounts/registro-pendiente/', {
            **self.data, 'first_name': 'Gabriela', 'last_name': 'Contreras',
            'request_id': str(uuid4()),
        }, format='json').data
        payload = activation_input(created['activation']['invitation']['url'])
        for password in ('@GabrielaCon2002', '@GabrielaPassword2026', '@gabriela.contrerasContraseña2026'):
            payload['new_password'] = password
            response = self.public_client.post('/api/auth/activate/', payload, format='json')
            self.assertEqual(response.status_code, 400)
            self.assertIn('new_password', response.data)
            self.assertNotIn(password, str(response.data))
        recipient = User.objects.get(pk=created['id'])
        self.assertFalse(recipient.is_active)
        self.assertFalse(recipient.has_usable_password())
        activation = AccountActivation.objects.get(pk=created['activation']['id'])
        self.assertIsNone(activation.consumed_at)
        self.assertEqual(activation.failed_attempts, 0)
        payload['new_password'] = PASSWORD_A
        self.assertEqual(self.public_client.post('/api/auth/activate/', payload, format='json').status_code, 200)

    def test_retry_never_recovers_link_qr_or_code(self):
        response = self.admin_client.post('/api/accounts/registro-pendiente/', self.data, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['activation'])
        for secret in (self.invitation['url'], self.invitation['qr_png'], self.created['activation']['code']):
            self.assertNotIn(secret, json.dumps(response.data))
            self.assertNotIn(secret, json.dumps(AccountRegistration.objects.get(target_id=self.created['id']).payload))

    def test_reissue_invalidates_old_link_and_old_qr(self):
        response = self.admin_client.post(f"/api/accounts/{self.created['id']}/codigo-activacion/", {'request_id': str(uuid4())}, format='json')
        self.assertEqual(response.status_code, 201)
        renewed = response.data['activation']['invitation']
        self.assertNotEqual(renewed['url'], self.invitation['url'])
        self.assertEqual(self.activate(read_qr(self.invitation['qr_png'])).status_code, 400)
        self.assertEqual(self.activate(renewed['url']).status_code, 200)
        self.assertEqual(AccountActivation.objects.count(), 2)

    def test_expired_link_rejected_using_server_time(self):
        activation = AccountActivation.objects.get(pk=self.created['activation']['id'])
        with patch('accounts.activation_service.timezone.now', return_value=activation.expires_at + timedelta(seconds=1)):
            self.assertEqual(self.activate(self.invitation['url']).status_code, 400)
        self.assertFalse(User.objects.get(pk=self.created['id']).is_active)

    def test_opening_page_or_preview_does_not_consume_or_validate_code(self):
        for _ in range(2):
            response = self.public_client.get('/activar/')
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(self.created['username'], response.content.decode())
            self.assertNotIn(self.created['activation']['code'], response.content.decode())
        activation = AccountActivation.objects.get(pk=self.created['activation']['id'])
        self.assertIsNone(activation.consumed_at)
        self.assertEqual(activation.failed_attempts, 0)
        self.assertFalse(User.objects.get(pk=self.created['id']).is_active)

    def test_link_origin_does_not_come_from_request_host(self):
        with override_settings(ALLOWED_HOSTS=['attacker.example']):
            response = self.admin_client.post('/api/accounts/registro-pendiente/', {
                **self.data, 'first_name': 'Paula', 'request_id': str(uuid4()),
            }, format='json', HTTP_HOST='attacker.example')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(urlsplit(response.data['activation']['invitation']['url']).netloc, 'club.example')

    def test_invalid_url_configuration_rolls_back_registration_and_invitation(self):
        before = (User.objects.count(), AccountActivation.objects.count(), AccountRegistration.objects.count())
        with override_settings(ACCOUNT_ACTIVATION_URL='https://attacker.example/?bad=1'):
            with self.assertRaises(ImproperlyConfigured):
                self.admin_client.post('/api/accounts/registro-pendiente/', {
                    **self.data, 'first_name': 'Paula', 'request_id': str(uuid4()),
                }, format='json')
        self.assertEqual(before, (User.objects.count(), AccountActivation.objects.count(), AccountRegistration.objects.count()))


class InvitationPageTests(TestCase):
    def test_visibility_controls_are_explicit_non_submitting_and_hidden_by_default(self):
        from html.parser import HTMLParser

        class Controls(HTMLParser):
            def __init__(self):
                super().__init__()
                self.elements = {}

            def handle_starttag(self, tag, attrs):
                attributes = dict(attrs)
                if attributes.get('id'):
                    self.elements[attributes['id']] = (tag, attributes)

        with self.assertNumQueries(0):
            response = self.client.get('/activar/')
        controls = Controls()
        controls.feed(response.content.decode())
        for field in ('password', 'confirmation'):
            self.assertEqual(controls.elements[field][1]['type'], 'password')
            tag, button = controls.elements['toggle-' + field]
            self.assertEqual(tag, 'button')
            self.assertEqual(button['type'], 'button')
            self.assertEqual(button['aria-controls'], field)
            self.assertEqual(button['aria-pressed'], 'false')
            self.assertTrue(button['aria-label'].startswith('Mostrar '))

    def test_headers_nonce_and_no_external_resources_or_identity_queries(self):
        with self.assertNumQueries(0):
            response = self.client.get('/activar/')
        html = response.content.decode()
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(response['Referrer-Policy'], 'no-referrer')
        self.assertEqual(response['X-Frame-Options'], 'DENY')
        self.assertIn('noindex', response['X-Robots-Tag'])
        nonces = re.findall(r'nonce="([^"]+)"', html)
        self.assertEqual(len(nonces), 2)
        self.assertEqual(len(set(nonces)), 1)
        self.assertIn("script-src 'nonce-" + nonces[0] + "'", response['Content-Security-Policy'])
        self.assertIn("form-action 'none'", response['Content-Security-Policy'])
        self.assertNotIn('src="https:', html)
        self.assertNotIn('localStorage', html)
        self.assertNotIn('sessionStorage', html)
        self.assertNotEqual(nonces, re.findall(r'nonce="([^"]+)"', self.client.get('/activar/').content.decode()))
