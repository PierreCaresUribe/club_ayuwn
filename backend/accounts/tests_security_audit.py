"""Synthetic requests with real JWTs; no live users or payment services."""
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

import jwt
from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.urls import path
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, Throttled
from rest_framework.test import APIClient
from rest_framework.views import APIView

from .models import AccessDenialEvent, AuthSession, User, UserRole
from .tokens import issue_access_token


class RollbackView(APIView):
    def post(self, request):
        with transaction.atomic():
            User.objects.filter(pk=request.user.pk).update(first_name='NO CONSERVAR')
            raise PermissionDenied('Motivo privado que no debe registrarse')


class ThrottledView(APIView):
    def get(self, request, **kwargs):
        raise Throttled(wait=60, detail='Detalle privado')


urlpatterns = [
    path('api/audit-test/rollback/', RollbackView.as_view(), name='audit-rollback'),
    path('api/audit-test/<str:secret>/<uuid:object_id>/', ThrottledView.as_view(), name='audit-throttled'),
    path('healthz/', lambda request: HttpResponse(status=403), name='healthz'),
]


@override_settings(AXES_ENABLED=False)
class AccessDenialAuditTests(TestCase):
    def setUp(self):
        self.guardian = User.objects.create(username='camila.ficticia', role=UserRole.GUARDIAN)
        self.student = User.objects.create(username='antonia.ficticia', role=UserRole.STUDENT)
        self.root = User.objects.create(username='admin.ficticio', role=UserRole.SUPER_ADMIN,
                                        is_staff=True, is_superuser=True)

    def authenticated(self, user=None):
        session = AuthSession.objects.create(user=user or self.guardian,
            expires_at=timezone.now() + timedelta(minutes=30))
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Bearer ' + issue_access_token(session))
        return client, session

    def test_anonymous_denial_has_server_time_and_no_secrets(self):
        before = timezone.now()
        client = APIClient()
        client.cookies['secret_cookie'] = 'sensitive-cookie'
        response = client.get('/api/accounts/?password=sensitive-query',
                              HTTP_X_USER_ID=str(self.root.pk), HTTP_X_REQUEST_ID='sensitive-header')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response['WWW-Authenticate'], 'Bearer')
        event = AccessDenialEvent.objects.get()
        self.assertIsNone(event.actor_id)
        self.assertGreaterEqual(event.occurred_at, before)
        self.assertEqual((event.status, event.method, event.route), (401, 'GET', 'api/accounts/'))
        self.assertNotIn('sensitive', str(event.__dict__))

    def test_valid_guardian_is_attributed_without_granting_admin_access(self):
        client, _ = self.authenticated()
        self.assertEqual(client.get('/api/accounts/').status_code, 403)
        self.assertEqual(AccessDenialEvent.objects.get().actor_id, self.guardian.pk)

    def test_student_scope_rejection_preserves_verified_actor(self):
        client, _ = self.authenticated(self.student)
        self.assertEqual(client.post('/api/avisos/', {'password':'sensitive-body'}, format='json').status_code, 403)
        event = AccessDenialEvent.objects.get()
        self.assertEqual(event.actor_id, self.student.pk)
        self.assertNotIn('sensitive-body', str(event.__dict__))

    def test_forged_signature_cannot_attribute_the_claimed_actor(self):
        client, session = self.authenticated(self.root)
        claims = jwt.decode(issue_access_token(session), options={'verify_signature': False})
        forged = jwt.encode(claims, 'synthetic-untrusted-key-' * 3, algorithm='HS256')
        client.credentials(HTTP_AUTHORIZATION='Bearer ' + forged)
        self.assertEqual(client.get('/api/accounts/', HTTP_X_USER_ID=str(self.root.pk)).status_code, 401)
        self.assertIsNone(AccessDenialEvent.objects.get().actor_id)

    def test_expired_token_is_not_attributed_from_unverified_claims(self):
        client, session = self.authenticated(self.root)
        claims = jwt.decode(issue_access_token(session), options={'verify_signature': False})
        claims.update(iat=int(timezone.now().timestamp())-120, exp=int(timezone.now().timestamp())-60)
        client.credentials(HTTP_AUTHORIZATION='Bearer ' + jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm='HS256'))
        self.assertEqual(client.get('/api/accounts/').status_code, 401)
        self.assertIsNone(AccessDenialEvent.objects.get().actor_id)

    def test_revoked_session_is_not_attributed(self):
        client, session = self.authenticated(self.root)
        session.revoked_at = timezone.now()
        session.save(update_fields=['revoked_at'])
        self.assertEqual(client.get('/api/accounts/').status_code, 401)
        self.assertIsNone(AccessDenialEvent.objects.get().actor_id)

    def test_unavailable_resource_is_logged_as_404_without_asserting_existence(self):
        client, _ = self.authenticated(self.root)
        self.assertEqual(client.get('/api/alumnas/987654321/cuenta/').status_code, 404)
        event = AccessDenialEvent.objects.get()
        self.assertEqual(event.status, 404)
        self.assertEqual(event.resource_refs, {'student_id': '987654321'})
        self.assertEqual(event.route, 'api/alumnas/<int:student_id>/cuenta/')

    def test_success_validation_errors_and_unresolved_paths_are_not_denial_events(self):
        client, _ = self.authenticated(self.root)
        self.assertEqual(client.get('/api/accounts/').status_code, 200)
        self.assertEqual(client.post('/api/accounts/registro-pendiente/', {}, format='json').status_code, 400)
        self.assertEqual(client.get('/api/not-a-real-route/secret-value/').status_code, 404)
        self.assertFalse(AccessDenialEvent.objects.exists())

    @override_settings(ROOT_URLCONF=__name__)
    def test_throttle_stores_only_typed_identifiers_not_arbitrary_path_strings(self):
        client, _ = self.authenticated()
        object_id = uuid4()
        response = client.get(f'/api/audit-test/sensitive-path/{object_id}/?token=sensitive-query')
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response['Retry-After'], '60')
        event = AccessDenialEvent.objects.get()
        self.assertEqual(event.resource_refs, {'object_id': str(object_id)})
        self.assertEqual(event.endpoint, 'audit-throttled')
        self.assertNotIn('sensitive', str(event.__dict__))
        self.assertNotIn('Detalle privado', str(event.__dict__))

    @override_settings(ROOT_URLCONF=__name__)
    def test_denial_survives_rollback_of_the_attempted_operation(self):
        client, _ = self.authenticated()
        self.assertEqual(client.post('/api/audit-test/rollback/', {}, format='json').status_code, 403)
        self.guardian.refresh_from_db()
        self.assertEqual(self.guardian.first_name, '')
        self.assertEqual(AccessDenialEvent.objects.get().actor_id, self.guardian.pk)

    @override_settings(ROOT_URLCONF=__name__)
    def test_health_checks_are_not_written_to_the_audit_table(self):
        self.assertEqual(APIClient().get('/healthz/').status_code, 403)
        self.assertFalse(AccessDenialEvent.objects.exists())

    def test_audit_database_failure_keeps_denial_and_emits_no_exception_secrets(self):
        client, _ = self.authenticated()
        with patch('accounts.security_audit.AccessDenialEvent.objects.create',
                   side_effect=DatabaseError('sensitive SQL password=secret')):
            with self.assertLogs('club.security_audit', level='ERROR') as logs:
                response = client.get('/api/accounts/?token=sensitive-query')
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('sensitive', str(logs.output))
        self.assertNotIn('password', str(logs.output))
        self.assertIn('access_denial_audit_unavailable', str(logs.output))
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            self.assertEqual(cursor.fetchone()[0], 1)

    def test_only_business_super_admin_can_read_the_django_audit_screen(self):
        path = '/admin/accounts/accessdenialevent/'
        client = APIClient()
        client.force_login(self.root)
        self.assertEqual(client.get(path).status_code, 200)
        for role in (UserRole.TEACHER, UserRole.GUARDIAN, UserRole.STUDENT):
            # Even an accidental Django staff/superuser flag does not grant business access.
            user = User.objects.create(username='staff.'+role, role=role, is_staff=True, is_superuser=True)
            client.force_login(user)
            self.assertEqual(client.get(path).status_code, 403)

    def test_admin_cannot_add_edit_or_delete_security_evidence(self):
        event = AccessDenialEvent.objects.create(status=403, method='GET', endpoint='synthetic', route='api/test/')
        client = APIClient()
        client.force_login(self.root)
        prefix = '/admin/accounts/accessdenialevent/'
        for path in (prefix+'add/', prefix+str(event.pk)+'/change/', prefix+str(event.pk)+'/delete/'):
            self.assertEqual(client.post(path, {'status':401}).status_code, 403)
        event.refresh_from_db()
        self.assertEqual(event.status, 403)

    def test_bad_status_cannot_be_inserted(self):
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError), transaction.atomic():
            AccessDenialEvent.objects.create(status=200, method='GET', endpoint='synthetic', route='api/test/')
