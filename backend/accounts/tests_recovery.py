from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import authenticate
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings, Client
from rest_framework.exceptions import PermissionDenied, NotFound
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory

from .activation_limit import consume_activation_request
from .activation_service import issue_activation_code
from .models import User, UserRole, AuthSession, PasswordRecovery, RecoveryEvent
from .recovery_service import issue_recovery, recover_password, RecoveryStatus
from .tests_activation_service import PASSWORD_A, PASSWORD_B
from .tokens import issue_access_token
from .views import LoginView


class RecoveryFixtures:
    def prepare(self):
        self.root=User.objects.create_user(username='elena.vega',password=PASSWORD_A,role=UserRole.SUPER_ADMIN)
        self.person=User.objects.create_user(username='rocio.mella',first_name='Rocío',last_name='Mella',password=PASSWORD_A,role=UserRole.GUARDIAN)
        self.teacher=User.objects.create_user(username='catalina.prado',password=PASSWORD_A,role=UserRole.TEACHER)

    def issue(self,**changes):
        return issue_recovery(**{'actor_id':self.root.pk,'user_id':self.person.pk,'request_id':uuid4(),'identity_verified':True,**changes})

    def reset(self,code,**changes):
        return recover_password(**{'username':self.person.username,'code':code,'new_password':PASSWORD_B,**changes})

    def authenticated(self,user):
        client=APIClient(); client.force_authenticate(user); return client

    def issue_api(self,client=None,**changes):
        return (client or self.authenticated(self.root)).post(f'/api/accounts/{self.person.pk}/recovery/',
            {'request_id':str(uuid4()),'identity_verified':True,**changes},format='json',secure=True)

    def consume_api(self,code,**changes):
        return APIClient().post('/api/auth/recover/',{'username':self.person.username,'code':code,'new_password':PASSWORD_B,**changes},format='json',secure=True)


class RecoveryTests(RecoveryFixtures,TestCase):
    def setUp(self): self.prepare()

    def test_personal_data_with_extra_words_rejected_without_changing_password_or_session(self):
        self.person.first_name = 'Gabriela'
        self.person.last_name = 'Contreras'
        self.person.save(update_fields=['first_name', 'last_name'])
        session = AuthSession.objects.create(user=self.person, expires_at=timezone.now()+timedelta(minutes=5))
        issued = self.issue()
        for password in ('@GabrielaCon2002', '@GabrielaPassword2026', '@rocio.mellaContraseña2026'):
            response = self.consume_api(issued.code, new_password=password)
            self.assertEqual(response.status_code, 400)
            self.assertIn('new_password', response.data)
            self.assertNotIn(password, str(response.data))
        self.person.refresh_from_db()
        self.assertTrue(self.person.check_password(PASSWORD_A))
        session.refresh_from_db()
        self.assertIsNone(session.revoked_at)
        recovery = PasswordRecovery.objects.get(pk=issued.id)
        self.assertIsNone(recovery.consumed_at)
        self.assertEqual(recovery.failed_attempts, 0)
        self.assertEqual(self.consume_api(issued.code).status_code, 200)

    def test_issue_stores_only_hash_with_thirty_minutes_five_attempts_and_audit(self):
        issued=self.issue(); row=PasswordRecovery.objects.get()
        self.assertTrue(row.code_hash.startswith('argon2$argon2id$')); self.assertNotIn(issued.code,repr(issued))
        self.assertNotIn(issued.code,row.code_hash)
        self.assertLessEqual(row.expires_at-row.created_at,timedelta(minutes=30))
        self.assertGreater(row.expires_at-row.created_at,timedelta(minutes=29))
        self.assertEqual((row.failed_attempts,row.issued_by_id),(0,self.root.pk))
        self.assertEqual(row.events.get().action,'issued'); self.person.refresh_from_db()
        self.assertTrue(self.person.check_password(PASSWORD_A))

    def test_requires_verified_identity_active_admin_and_usable_active_target(self):
        for changes in ({'identity_verified':False},{'actor_id':self.teacher.pk}):
            with self.assertRaises(PermissionDenied): self.issue(**changes)
        for attrs in ({'is_active':False},{'password':'!'},{'role':''}):
            original={k:getattr(self.person,k) for k in attrs}
            User.objects.filter(pk=self.person.pk).update(**attrs)
            with self.assertRaises(NotFound): self.issue()
            User.objects.filter(pk=self.person.pk).update(**original)
        self.assertFalse(PasswordRecovery.objects.exists())

    def test_completed_changes_only_password_revokes_all_target_sessions_and_audits(self):
        sessions=[AuthSession.objects.create(user=u,expires_at=timezone.now()+timedelta(minutes=5)) for u in (self.person,self.person,self.teacher)]
        before=User.objects.values().get(pk=self.person.pk); issued=self.issue()
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.COMPLETED)
        self.person.refresh_from_db(); self.assertTrue(self.person.check_password(PASSWORD_B))
        after=User.objects.values().get(pk=self.person.pk)
        self.assertEqual({k:v for k,v in before.items() if k!='password'},{k:v for k,v in after.items() if k!='password'})
        self.assertEqual(AuthSession.objects.filter(user=self.person,revoked_at__isnull=True).count(),0)
        self.assertTrue(AuthSession.objects.filter(pk=sessions[-1].pk,revoked_at__isnull=True).exists())
        self.assertEqual(RecoveryEvent.objects.filter(action='completed',actor=self.person).count(),1)
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.INVALID)

    def test_wrong_unknown_expired_reused_share_generic_api_result_and_no_secrets(self):
        issued=self.issue(); wrong=self.consume_api('AAAA-BBBB-CCCC')
        unknown=self.consume_api(issued.code,username='persona.inexistente')
        self.assertEqual(wrong.data,unknown.data)
        with patch('accounts.recovery_service.timezone.now',return_value=issued.expires_at): expired=self.consume_api(issued.code)
        self.assertEqual(expired.data,wrong.data)
        self.assertNotIn(issued.code,str(wrong.data)); self.assertNotIn(PASSWORD_B,str(wrong.data))

    def test_fifth_wrong_code_invalidates_even_correct_code_until_explicit_reissue(self):
        issued=self.issue()
        for _ in range(5):self.assertEqual(self.reset('AAAA-BBBB-CCCC').status,RecoveryStatus.INVALID)
        row=PasswordRecovery.objects.get(); self.assertEqual(row.failed_attempts,5); self.assertIsNotNone(row.revoked_at)
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.INVALID)
        self.assertEqual(self.reset(self.issue().code).status,RecoveryStatus.COMPLETED)

    def test_reissue_revokes_previous_and_same_receipt_never_discloses_code_again(self):
        identifier=uuid4(); first=self.issue(request_id=identifier)
        replay=self.issue(request_id=identifier); self.assertIsNone(replay.code)
        self.assertEqual(replay.expires_at,first.expires_at); self.assertEqual(PasswordRecovery.objects.count(),1)
        second=self.issue(); self.assertEqual(self.reset(first.code).status,RecoveryStatus.INVALID)
        self.assertEqual(self.reset(second.code).status,RecoveryStatus.COMPLETED)

    def test_codes_are_independent_of_first_activation_and_do_not_reactivate_disabled_account(self):
        issued=self.issue(); User.objects.filter(pk=self.person.pk).update(is_active=False)
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.INVALID)
        User.objects.filter(pk=self.person.pk).update(is_active=True)
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.INVALID)
        self.person.refresh_from_db(); self.assertTrue(self.person.check_password(PASSWORD_A))

    def test_password_strength_rejection_preserves_valid_code_and_wrong_code_hides_password_errors(self):
        issued=self.issue()
        for password in ('123456789012345',self.person.username+'1234567890'):
            result=self.reset(issued.code,new_password=password)
            self.assertEqual(result.status,RecoveryStatus.PASSWORD_REJECTED)
        self.assertEqual(self.reset('AAAA-BBBB-CCCC',new_password='short').status,RecoveryStatus.INVALID)
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.COMPLETED)

    def test_expiry_during_password_hash_never_changes_password_or_revokes_existing_session(self):
        issued=self.issue(); session=AuthSession.objects.create(user=self.person,expires_at=timezone.now()+timedelta(minutes=5))
        original=User.set_password
        # Advance server time after hashing; the client cannot supply this clock.
        current=timezone.now(); counter=[False]
        def hash_then_expire(user,value):original(user,value); counter[0]=True
        def clock():return issued.expires_at if counter[0] else current
        with patch.object(User,'set_password',hash_then_expire), patch('accounts.recovery_service.timezone.now',side_effect=clock):
            self.assertEqual(self.reset(issued.code).status,RecoveryStatus.INVALID)
        self.person.refresh_from_db(); session.refresh_from_db()
        self.assertTrue(self.person.check_password(PASSWORD_A)); self.assertIsNone(session.revoked_at)

    def test_audit_failure_rolls_back_password_consumption_and_session_revocation(self):
        issued=self.issue(); session=AuthSession.objects.create(user=self.person,expires_at=timezone.now()+timedelta(minutes=5))
        with patch('accounts.recovery_service.RecoveryEvent.objects.create',side_effect=RuntimeError('test')):
            with self.assertRaises(RuntimeError):self.reset(issued.code)
        self.person.refresh_from_db(); session.refresh_from_db()
        self.assertTrue(self.person.check_password(PASSWORD_A)); self.assertIsNone(session.revoked_at)
        self.assertIsNone(PasswordRecovery.objects.get().consumed_at)

    def test_deactivation_revokes_code_and_reenable_does_not_restore_it(self):
        issued=self.issue(); client=self.authenticated(self.root)
        self.assertEqual(client.patch(f'/api/accounts/{self.person.pk}/access/',{'is_active':False},format='json',secure=True).status_code,204)
        self.assertIsNotNone(PasswordRecovery.objects.get().revoked_at)
        client.patch(f'/api/accounts/{self.person.pk}/access/',{'is_active':True},format='json',secure=True)
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.INVALID)

    def test_root_account_preserves_flags_and_role_when_recovered(self):
        User.objects.filter(pk=self.root.pk).update(is_staff=True,is_superuser=True)
        issued=self.issue(user_id=self.root.pk)
        self.assertEqual(self.reset(issued.code,username=self.root.username).status,RecoveryStatus.COMPLETED)
        self.root.refresh_from_db(); self.assertEqual(self.root.role,UserRole.SUPER_ADMIN)
        self.assertTrue(self.root.is_staff and self.root.is_superuser)

    def test_recovery_also_invalidates_existing_django_admin_browser_session(self):
        User.objects.filter(pk=self.root.pk).update(is_staff=True,is_superuser=True)
        self.root.refresh_from_db(); browser=Client()
        browser.force_login(self.root,backend='django.contrib.auth.backends.ModelBackend')
        self.assertEqual(browser.get('/admin/').status_code,200)
        issued=self.issue(user_id=self.root.pk)
        self.assertEqual(self.reset(issued.code,username=self.root.username).status,RecoveryStatus.COMPLETED)
        self.assertEqual(browser.get('/admin/').status_code,302)

    def test_code_for_another_account_and_first_activation_code_cannot_reset_password(self):
        issued=self.issue()
        self.assertEqual(self.reset(issued.code,username=self.teacher.username).status,RecoveryStatus.INVALID)
        pending=User.objects.create_user(username='martina.pardo',role=UserRole.GUARDIAN,is_active=False)
        activation=issue_activation_code(actor_id=self.root.pk,user_id=pending.pk)
        self.assertEqual(self.reset(activation.code,username=pending.username).status,RecoveryStatus.INVALID)
        pending.refresh_from_db(); self.assertFalse(pending.is_active); self.assertFalse(pending.has_usable_password())
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.COMPLETED)

    def test_issue_api_permissions_strict_fields_and_no_store(self):
        for person in (self.person,self.teacher):self.assertEqual(self.issue_api(self.authenticated(person)).status_code,403)
        self.assertEqual(self.issue_api(APIClient()).status_code,401)
        for changes in ({'identity_verified':False},{'identity_verified':False,'run':'11111111-1'},
                        {'issued_by_id':self.root.pk},{'expires_at':'2099-01-01'},{'code':'AAAA-BBBB-CCCC'}):
            self.assertIn(self.issue_api(**changes).status_code,(400,403))
        result=self.issue_api(); self.assertEqual(result.status_code,201)
        self.assertEqual(result['Cache-Control'],'no-store'); self.assertEqual(result.data['recovery']['max_attempts'],5)

    def test_public_recovery_never_logs_in_and_old_jwt_is_denied(self):
        old=AuthSession.objects.create(user=self.person,expires_at=timezone.now()+timedelta(minutes=5))
        token=issue_access_token(old); issued=self.issue()
        result=self.consume_api(issued.code); self.assertEqual(result.status_code,200)
        self.assertNotIn('access',result.data); self.assertEqual(result['Cache-Control'],'no-store')
        client=APIClient();client.credentials(HTTP_AUTHORIZATION='Bearer '+token)
        self.assertEqual(client.get('/api/mensualidades/',secure=True).status_code,401)
        factory=APIRequestFactory()
        for password,expected in ((PASSWORD_A,401),(PASSWORD_B,200)):
            self.assertEqual(LoginView.as_view()(factory.post('/api/auth/login/',{'username':self.person.username,'password':password},format='json')).status_code,expected)

    def test_ip_limit_is_separate_and_does_not_lock_password_login(self):
        issued=self.issue()
        with override_settings(ACCOUNT_RECOVERY_REQUEST_LIMIT=2):
            for _ in range(2):self.consume_api('AAAA-BBBB-CCCC')
            limited=self.consume_api(issued.code); self.assertEqual(limited.status_code,429)
            self.assertIn('Retry-After',limited)
            self.assertEqual(consume_activation_request('127.0.0.1'),0)
        self.person.refresh_from_db(); self.assertTrue(self.person.is_active)

    def test_success_clears_only_targets_login_lockout(self):
        issued=self.issue(); factory=APIRequestFactory()
        for _ in range(5):LoginView.as_view()(factory.post('/api/auth/login/',{'username':self.person.username,'password':'wrong'},format='json'))
        self.assertEqual(self.reset(issued.code).status,RecoveryStatus.COMPLETED)
        result=LoginView.as_view()(factory.post('/api/auth/login/',{'username':self.person.username,'password':PASSWORD_B},format='json'))
        self.assertEqual(result.status_code,200)


class RecoveryConcurrencyTests(RecoveryFixtures,TransactionTestCase):
    def setUp(self):self.prepare()

    def parallel(self,action):
        barrier=Barrier(2)
        def run():
            close_old_connections()
            try:barrier.wait(timeout=10);return action()
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            one=pool.submit(run);two=pool.submit(run)
            return one.result(timeout=30),two.result(timeout=30)

    def test_two_correct_consumptions_complete_once(self):
        issued=self.issue(); results=self.parallel(lambda:self.reset(issued.code).status)
        self.assertEqual(sorted(results),['completed','invalid'])
        self.assertEqual(RecoveryEvent.objects.filter(action='completed').count(),1)

    def test_parallel_wrong_codes_do_not_lose_attempts(self):
        issued=self.issue();self.parallel(lambda:self.reset('AAAA-BBBB-CCCC').status)
        self.assertEqual(PasswordRecovery.objects.get().failed_attempts,2)

    def test_same_issue_receipt_returns_clear_code_once(self):
        identifier=uuid4(); results=self.parallel(lambda:self.issue(request_id=identifier).code)
        self.assertEqual(sum(code is not None for code in results),1)
        self.assertEqual(PasswordRecovery.objects.count(),1)

    def test_reset_waits_for_old_login_and_revokes_the_session_it_created(self):
        issued=self.issue(); entered=Event(); release=Event(); original_auth=authenticate
        def delayed(*args,**kwargs):
            result=original_auth(*args,**kwargs); entered.set(); self.assertTrue(release.wait(10)); return result
        def login():
            close_old_connections()
            try:
                request=APIRequestFactory().post('/api/auth/login/',{'username':self.person.username,'password':PASSWORD_A},format='json')
                return LoginView.as_view()(request).status_code
            finally:close_old_connections()
        def reset():
            close_old_connections()
            try:return self.reset(issued.code).status
            finally:close_old_connections()
        with patch('accounts.views.authenticate',side_effect=delayed),ThreadPoolExecutor(max_workers=2) as pool:
            left=pool.submit(login); self.assertTrue(entered.wait(10)); right=pool.submit(reset)
            release.set(); self.assertEqual(left.result(timeout=20),200)
            self.assertEqual(right.result(timeout=20),RecoveryStatus.COMPLETED)
        self.assertFalse(AuthSession.objects.filter(user=self.person,revoked_at__isnull=True).exists())
