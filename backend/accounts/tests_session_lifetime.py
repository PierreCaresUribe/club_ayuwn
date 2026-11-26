"""Exercise real JWT authentication at the session lifetime boundaries."""
from datetime import timedelta
from unittest.mock import patch

import jwt
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import AuthSession, User, UserRole
from .tokens import decode_access_token, issue_access_token


@override_settings(AXES_ENABLED=False)
class SessionLifetimeTests(TestCase):
    def setUp(self):
        self.password = 'Synthetic-login-password-9824!'
        self.person = User.objects.create_user(
            username='session.synthetic', password=self.password,
            role=UserRole.SUPER_ADMIN,
        )
        self.started = timezone.now().replace(microsecond=0)
        with patch('django.utils.timezone.now', return_value=self.started):
            result = APIClient().post('/api/auth/login/', {
                'username': self.person.username, 'password': self.password,
            }, format='json', secure=True)
        self.assertEqual(result.status_code, 200)
        self.token = result.data['access']
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token)

    def request_at(self, minutes, path='/api/accounts/', method='get'):
        now = self.started + timedelta(minutes=minutes)
        with patch('django.utils.timezone.now', return_value=now), patch('jwt.api_jwt.datetime') as clock:
            clock.now.return_value = now
            return getattr(self.client, method)(path, **({'data': {}, 'format': 'json'} if method == 'post' else {}), secure=True)

    def test_login_sets_thirty_minute_token_and_database_session(self):
        claims = decode_access_token(self.token)
        self.assertEqual(claims['exp'] - claims['iat'], 30 * 60)
        self.assertEqual(AuthSession.objects.get().expires_at, self.started + timedelta(minutes=30))

    def test_active_requests_do_not_extend_absolute_expiry(self):
        for minute in (6, 20, 29):
            self.assertEqual(self.request_at(minute).status_code, 200)
        self.assertEqual(AuthSession.objects.get().expires_at, self.started + timedelta(minutes=30))
        self.assertEqual(self.request_at(30).status_code, 401)
        self.assertEqual(self.request_at(31).status_code, 401)

    def test_logout_revokes_before_thirty_minutes(self):
        self.assertEqual(self.request_at(10, '/api/auth/logout/', 'post').status_code, 204)
        self.assertEqual(self.request_at(11).status_code, 401)

    def test_database_revocation_and_disabled_user_still_reject_valid_jwt(self):
        AuthSession.objects.update(revoked_at=self.started)
        self.assertEqual(self.request_at(6).status_code, 401)
        AuthSession.objects.update(revoked_at=None)
        User.objects.filter(pk=self.person.pk).update(is_active=False)
        self.assertEqual(self.request_at(6).status_code, 401)

    def test_earlier_database_expiry_caps_token_and_access(self):
        session = AuthSession.objects.get()
        session.expires_at = self.started + timedelta(minutes=5)
        session.save(update_fields=['expires_at'])
        with patch('django.utils.timezone.now', return_value=self.started):
            shorter = issue_access_token(session)
        self.assertEqual(decode_access_token(shorter)['exp'], int(session.expires_at.timestamp()))
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + shorter)
        self.assertEqual(self.request_at(6).status_code, 401)

    def test_shorter_tokens_issued_before_deploy_are_not_extended(self):
        claims = decode_access_token(self.token)
        claims['exp'] = claims['iat'] + 5 * 60
        from django.conf import settings
        older = jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm='HS256')
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + older)
        self.assertEqual(self.request_at(6).status_code, 401)

    def test_expired_signed_token_can_only_logout(self):
        self.assertEqual(self.request_at(31).status_code, 401)
        self.assertEqual(self.request_at(31, '/api/auth/logout/', 'post').status_code, 204)
        self.assertIsNotNone(AuthSession.objects.get().revoked_at)
