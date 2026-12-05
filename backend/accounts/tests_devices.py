from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
from queue import Queue
from threading import Barrier
import time
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.hashers import make_password
from django.db import close_old_connections, connection, connections
from django.test import TransactionTestCase
from django.utils import timezone
import jwt
from rest_framework.test import APIClient

from club.firebase_client import FirebaseError
from club.training_sessions import SessionConflict
from .device_service import create_challenge, confirm_challenge, eligible_devices
from .models import AuthSession, DeviceChallenge, NotificationDevice, User, UserRole
from .tokens import JWT_ALGORITHM, JWT_AUDIENCE, JWT_ISSUER, issue_access_token

FID = 'c'+'q'*21
CHALLENGE = '/api/notifications/device/challenge/'
CONFIRM = '/api/notifications/device/confirm/'
DISABLE = '/api/notifications/device/disable/'


class DeviceRegistrationTests(TransactionTestCase):
    observed_device_races = 0
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.password = make_password('mares ámbar navegan hacia nuevas orillas')

    def setUp(self):
        self.person = User.objects.create(username='camila.rivera', role=UserRole.GUARDIAN, password=self.password)
        self.other = User.objects.create(username='natalia.araya', role=UserRole.TEACHER, password=self.password)
        self.session = self.new_session(self.person)
        self.other_session = self.new_session(self.other)
        self.api = self.api_for(self.session)

    def new_session(self, user):
        return AuthSession.objects.create(user=user, expires_at=timezone.now()+timedelta(minutes=5))

    def api_for(self, session):
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION='Bearer '+issue_access_token(session))
        return api

    def start(self, session=None, fid=FID):
        return create_challenge(session_id=(session or self.session).pk, request_id=uuid4(), fid=fid)

    def confirm(self, row, nonce, session=None):
        return confirm_challenge(session_id=(session or self.session).pk, request_id=row.pk, nonce=nonce)

    def bind(self, session=None, fid=FID):
        row, nonce = self.start(session, fid)
        self.assertTrue(self.confirm(row, nonce, session))
        return row, nonce

    def test_api_requires_current_login_and_rejects_unknown_fields(self):
        for path, data in ((CHALLENGE, {'fid': FID, 'request_id': str(uuid4())}),
                           (CONFIRM, {'request_id': str(uuid4()), 'nonce': 'n'*43}),
                           (DISABLE, {'fid': FID})):
            self.assertEqual(APIClient().post(path, data, format='json').status_code, 401)
            self.assertEqual(self.api.post(path, {**data, 'user_id': self.other.pk}, format='json').status_code, 400)
        self.assertFalse(DeviceChallenge.objects.exists())

    def test_challenge_commits_before_http_and_code_is_never_in_response_or_database(self):
        sent = []
        def send(fid, identifier, nonce):
            self.assertFalse(connection.in_atomic_block)
            row = DeviceChallenge.objects.get(pk=identifier)
            self.assertNotEqual(row.proof_hash, nonce)
            self.assertEqual(row.proof_hash, hashlib.sha256(nonce.encode()).hexdigest())
            sent.append((identifier, nonce))
        with patch('accounts.device_service.FirebaseClient.from_settings') as factory:
            factory.return_value.send_binding_challenge.side_effect = send
            response = self.api.post(CHALLENGE, {'fid': FID, 'request_id': str(uuid4())}, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(set(response.data), {'request_id', 'status'})
        self.assertNotIn(sent[0][1], response.content.decode())
        self.assertFalse(NotificationDevice.objects.exists())
        confirmed = self.api.post(CONFIRM, {'request_id': str(sent[0][0]), 'nonce': sent[0][1]}, format='json')
        self.assertEqual(confirmed.data, {'registered': True})

    def test_idempotent_start_never_resends_or_renews_challenge(self):
        row, nonce = self.start()
        with patch('accounts.device_service.FirebaseClient.from_settings') as factory:
            response = self.api.post(CHALLENGE, {'fid': FID, 'request_id': str(row.pk)}, format='json')
        self.assertEqual(response.status_code, 202)
        factory.assert_not_called()
        row.refresh_from_db()
        self.assertEqual(row.proof_hash, hashlib.sha256(nonce.encode()).hexdigest())
        self.assertEqual(DeviceChallenge.objects.count(), 1)

    def test_nonce_received_by_other_account_cannot_bind_a_foreign_challenge(self):
        row, nonce = self.start()
        response = self.api_for(self.other_session).post(CONFIRM,
            {'request_id': str(row.pk), 'nonce': nonce}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(NotificationDevice.objects.exists())
        row.refresh_from_db()
        self.assertEqual(row.failed_attempts, 0)

    def test_same_account_different_session_cannot_complete_challenge(self):
        row, nonce = self.start()
        session = self.new_session(self.person)
        self.assertFalse(self.confirm(row, nonce, session))
        self.assertFalse(NotificationDevice.objects.exists())

    def test_five_failed_attempts_are_persisted_and_exhaust_the_challenge(self):
        row, nonce = self.start()
        for _ in range(5):
            response = self.api.post(CONFIRM, {'request_id': str(row.pk), 'nonce': 'x'*43}, format='json')
            self.assertEqual(response.status_code, 400)
        self.assertFalse(self.confirm(row, nonce))
        row.refresh_from_db()
        self.assertEqual(row.failed_attempts, 5)
        self.assertFalse(NotificationDevice.objects.exists())

    def test_expired_challenge_does_not_register(self):
        row, nonce = self.start()
        with patch('accounts.device_service.timezone.now', return_value=row.expires_at):
            self.assertFalse(self.confirm(row, nonce))
        self.assertFalse(NotificationDevice.objects.exists())

    def test_confirm_replay_is_idempotent_without_renewing_consent(self):
        row, nonce = self.bind()
        expiry = NotificationDevice.objects.get(pk=row.pk).expires_at
        self.assertTrue(self.confirm(row, nonce))
        self.assertFalse(self.confirm(row, 'x'*43))
        self.assertEqual(NotificationDevice.objects.count(), 1)
        self.assertEqual(NotificationDevice.objects.get(pk=row.pk).expires_at, expiry)

    def test_knowing_fid_without_possession_does_not_replace_another_account(self):
        previous, _ = self.bind()
        attempt, _ = self.start(self.other_session)
        self.assertFalse(self.confirm(attempt, 'x'*43, self.other_session))
        self.assertEqual(eligible_devices().get().pk, previous.pk)

    def test_new_proof_reassigns_device_but_old_replay_cannot_reactivate_it(self):
        old, old_nonce = self.bind()
        new, nonce = self.start(self.other_session)
        self.assertTrue(self.confirm(new, nonce, self.other_session))
        self.assertFalse(self.confirm(old, old_nonce))
        self.assertEqual(eligible_devices().get().session_id, self.other_session.pk)
        self.assertIsNotNone(NotificationDevice.objects.get(pk=old.pk).revoked_at)

    def test_late_older_challenge_does_not_take_back_a_newer_registration(self):
        old, old_nonce = self.start()
        new, nonce = self.start(self.other_session)
        self.assertTrue(self.confirm(new, nonce, self.other_session))
        with self.assertRaises(SessionConflict): self.confirm(old, old_nonce)
        self.assertEqual(eligible_devices().get().pk, new.pk)

    def test_cannot_remove_another_accounts_device_by_fid(self):
        row, _ = self.bind()
        response = self.api_for(self.other_session).post(DISABLE, {'fid': FID}, format='json')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(eligible_devices().get().pk, row.pk)
        self.assertEqual(self.api.post(DISABLE, {'fid': FID}, format='json').status_code, 204)
        self.assertFalse(eligible_devices().exists())

    def test_disabled_registration_cannot_be_reactivated_by_old_confirmation(self):
        row, nonce = self.bind()
        self.api.post(DISABLE, {'fid': FID}, format='json')
        self.assertFalse(self.confirm(row, nonce))

    def test_account_rate_limit_covers_multiple_sessions(self):
        for _ in range(5): self.start()
        session = self.new_session(self.person)
        with patch('accounts.device_service.FirebaseClient.from_settings') as factory:
            response = self.api_for(session).post(CHALLENGE, {'fid': FID, 'request_id': str(uuid4())}, format='json')
        self.assertEqual(response.status_code, 429)
        factory.assert_not_called()
        self.assertEqual(DeviceChallenge.objects.count(), 5)

    def test_unknown_outcome_stays_pending_and_never_registers_by_itself(self):
        for code in ('send_unconfirmed', 'invalid_response', 'provider_unavailable', 'credentials_invalid'):
            with patch('accounts.device_service.FirebaseClient.from_settings') as factory:
                factory.return_value.send_binding_challenge.side_effect = FirebaseError(code)
                response = self.api.post(CHALLENGE, {'fid': FID, 'request_id': str(uuid4())}, format='json')
            self.assertEqual(response.status_code, 503 if code == 'credentials_invalid' else 202)
            self.assertNotIn(code, str(response.data))
            self.assertFalse(NotificationDevice.objects.exists())

    def test_idempotency_identifier_cannot_be_reused_for_other_fid_or_session(self):
        row, _ = self.start()
        for api, fid in ((self.api, 'd'+'q'*21), (self.api_for(self.other_session), FID)):
            response = api.post(CHALLENGE, {'fid': fid, 'request_id': str(row.pk)}, format='json')
            self.assertEqual(response.status_code, 404)
        self.assertEqual(DeviceChallenge.objects.count(), 1)

    def test_inactive_or_roleless_user_cannot_register_even_with_stale_authenticated_object(self):
        from rest_framework.exceptions import AuthenticationFailed
        for changes in ({'is_active': False}, {'role': ''}):
            User.objects.filter(pk=self.person.pk).update(**changes)
            with self.assertRaises(AuthenticationFailed): self.start()
            User.objects.filter(pk=self.person.pk).update(is_active=True, role=UserRole.GUARDIAN)

    def test_registration_is_available_to_each_active_role(self):
        for role in UserRole.values:
            User.objects.filter(pk=self.person.pk).update(role=role)
            row, nonce = self.start(fid='c'+str(UserRole.values.index(role))*21)
            self.assertTrue(self.confirm(row, nonce))
        self.assertEqual(eligible_devices().count(), len(UserRole.values))

    def test_expired_access_does_not_authorize_registration_or_resource_reads(self):
        from django.conf import settings
        claims = {'sub': str(self.person.pk), 'sid': str(self.session.pk),
            'iat': timezone.now()-timedelta(minutes=6), 'exp': timezone.now()-timedelta(seconds=1),
            'iss': JWT_ISSUER, 'aud': JWT_AUDIENCE}
        token = jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm=JWT_ALGORITHM)
        api = APIClient(); api.credentials(HTTP_AUTHORIZATION='Bearer '+token)
        self.assertEqual(api.post(CHALLENGE, {'fid': FID, 'request_id': str(uuid4())}, format='json').status_code, 401)
        self.assertEqual(api.get('/api/avisos/').status_code, 401)
        self.assertFalse(DeviceChallenge.objects.exists())

    def test_logout_revokes_device_even_after_access_and_session_expire(self):
        from django.conf import settings
        row, _ = self.bind()
        AuthSession.objects.filter(pk=self.session.pk).update(expires_at=timezone.now()-timedelta(seconds=1))
        # Existing consent survives access expiry, without restoring data access.
        self.assertEqual(eligible_devices().get().pk, row.pk)
        claims = {'sub': str(self.person.pk), 'sid': str(self.session.pk),
            'iat': timezone.now()-timedelta(minutes=6), 'exp': timezone.now()-timedelta(seconds=1),
            'iss': JWT_ISSUER, 'aud': JWT_AUDIENCE}
        token = jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm=JWT_ALGORITHM)
        api = APIClient(); api.credentials(HTTP_AUTHORIZATION='Bearer '+token)
        self.assertEqual(api.post('/api/auth/logout/').status_code, 204)
        self.assertFalse(eligible_devices().exists())
        self.assertEqual(api.post('/api/auth/logout/').status_code, 401)

    def test_logout_cannot_revoke_another_users_session_with_forged_subject(self):
        from django.conf import settings
        self.bind()
        claims = {'sub': str(self.other.pk), 'sid': str(self.session.pk), 'iat': timezone.now()-timedelta(minutes=6),
            'exp': timezone.now()-timedelta(seconds=1), 'iss': JWT_ISSUER, 'aud': JWT_AUDIENCE}
        token = jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm=JWT_ALGORITHM)
        api = APIClient(); api.credentials(HTTP_AUTHORIZATION='Bearer '+token)
        self.assertEqual(api.post('/api/auth/logout/').status_code, 401)
        self.assertTrue(eligible_devices().exists())

    def test_logout_still_checks_signature_algorithm_issuer_audience_and_timestamps(self):
        from django.conf import settings
        self.bind()
        claims = {'sub': str(self.person.pk), 'sid': str(self.session.pk),
            'iat': int((timezone.now()-timedelta(minutes=6)).timestamp()),
            'exp': int((timezone.now()-timedelta(seconds=1)).timestamp()),
            'iss': JWT_ISSUER, 'aud': JWT_AUDIENCE}
        tokens = [jwt.encode({**claims, **changes}, settings.JWT_SIGNING_KEY, algorithm=JWT_ALGORITHM)
            for changes in ({'iss': 'other'}, {'aud': 'other'}, {'exp': 'not-a-time'}, {'exp': 0})]
        tokens += [jwt.encode(claims, 'wrong-key-value-for-synthetic-test-only', algorithm=JWT_ALGORITHM),
                   jwt.encode(claims, settings.JWT_SIGNING_KEY, algorithm='HS384')]
        for token in tokens:
            api = APIClient(); api.credentials(HTTP_AUTHORIZATION='Bearer '+token)
            self.assertEqual(api.post('/api/auth/logout/').status_code, 401)
            self.assertTrue(eligible_devices().exists())

    def test_password_recovery_revokes_every_device_of_target_but_not_other_user(self):
        from .recovery_service import issue_recovery, recover_password, RecoveryStatus
        first, _ = self.bind()
        self.bind(self.other_session, fid='d'+'r'*21)
        root = User.objects.create(username='elena.soto', role=UserRole.SUPER_ADMIN, password=self.password)
        code = issue_recovery(actor_id=root.pk, user_id=self.person.pk, request_id=uuid4(), identity_verified=True)
        result = recover_password(username=self.person.username, code=code.code,
            new_password='veleros de cobre cruzan mares violetas')
        self.assertEqual(result.status, RecoveryStatus.COMPLETED)
        self.assertFalse(eligible_devices().filter(pk=first.pk).exists())
        self.assertEqual(eligible_devices().get().session_id, self.other_session.pk)

    def test_expired_registration_and_inactive_account_are_never_delivery_targets(self):
        row, _ = self.bind()
        device = NotificationDevice.objects.get(pk=row.pk)
        with patch('accounts.device_service.timezone.now', return_value=device.expires_at):
            self.assertFalse(eligible_devices().exists())
        User.objects.filter(pk=self.person.pk).update(is_active=False)
        self.assertFalse(eligible_devices().exists())

    def test_concurrent_proofs_use_two_waiting_postgres_backends_and_latest_start_wins(self):
        old, old_nonce = self.start()
        new, nonce = self.start(self.other_session)
        lock_id = int.from_bytes(hashlib.sha256(('device-fid-v1:'+FID).encode()).digest()[:8], 'big', signed=True)
        barrier = Barrier(3); pids = Queue()
        def worker(session_id, row_id, secret):
            close_old_connections()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout='8s'")
                    cursor.execute('SELECT pg_backend_pid()'); pids.put(cursor.fetchone()[0])
                barrier.wait(timeout=5)
                try: return confirm_challenge(session_id=session_id, request_id=row_id, nonce=secret)
                except SessionConflict: return 'conflict'
            finally: connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            with connection.cursor() as cursor: cursor.execute('SELECT pg_advisory_lock(%s)', [lock_id])
            try:
                a = pool.submit(worker, self.session.pk, old.pk, old_nonce)
                b = pool.submit(worker, self.other_session.pk, new.pk, nonce)
                waiting_pids = [pids.get(timeout=5), pids.get(timeout=5)]
                self.assertEqual(len(set(waiting_pids)), 2)
                barrier.wait(timeout=5)
                deadline = time.monotonic()+5
                waiting = 0
                while time.monotonic() < deadline:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT count(*) FROM pg_locks WHERE locktype='advisory' "
                                       'AND NOT granted AND pid=ANY(%s)', [waiting_pids])
                        waiting = cursor.fetchone()[0]
                    if waiting == 2: break
                    time.sleep(.03)
                self.assertEqual(waiting, 2)
                type(self).observed_device_races += 1
            finally:
                with connection.cursor() as cursor: cursor.execute('SELECT pg_advisory_unlock(%s)', [lock_id])
            self.assertIn(a.result(timeout=10), (True, 'conflict'))
            self.assertTrue(b.result(timeout=10))
        self.assertEqual(eligible_devices().get().pk, new.pk)
