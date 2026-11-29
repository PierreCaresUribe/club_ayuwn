"""Synthetic pupils; real JWTs exercise the default-deny account boundary."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from django.db import close_old_connections, IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccountActivation, AccountRegistration, AuthSession, User, UserRole
from accounts.tokens import issue_access_token
from .models import Enrollment, Evaluation, Notice, StudentAccount, TrainingSession
from .tests_attendance import AttendanceFixtures

PASSWORD = 'piedras nubes reman por el lago'


class StudentAccountFixtures(AttendanceFixtures):
    def prepare_student(self):
        self.prepare_attendance()
        self.account_path = f'/api/alumnas/{self.student.pk}/cuenta/'

    def register(self, actor=None, request_id=None, **extra):
        return self.client_for(actor or self.root).post(self.account_path, {
            'request_id':str(request_id or uuid4()), 'identity_verified':True, **extra}, format='json')

    def pupil(self):
        user = User.objects.create_user(username='antonia.rojas.alumna', password=PASSWORD,
            first_name='Antonia',last_name='Rojas',role=UserRole.STUDENT)
        StudentAccount.objects.create(student=self.student,user=user,created_by=self.root)
        session = AuthSession.objects.create(user=user,expires_at=timezone.now()+timedelta(minutes=30))
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION='Bearer '+issue_access_token(session))
        return user,client


@override_settings(AXES_ENABLED=False, ACCOUNT_ACTIVATION_URL='https://club-demo.onrender.com/activar/')
class StudentAccountTests(StudentAccountFixtures, TestCase):
    def setUp(self): self.prepare_student()

    def test_admin_registers_existing_pupil_without_contact_data_or_password(self):
        before = User.objects.count()
        response = self.register()
        self.assertEqual(response.status_code,201)
        user = StudentAccount.objects.get(student=self.student).user
        self.assertEqual((user.role,user.is_active,user.is_staff,user.is_superuser),('student',False,False,False))
        self.assertFalse(user.has_usable_password())
        self.assertEqual((user.contact_phone,user.contact_address,user.run),('','',None))
        self.assertEqual(User.objects.count(),before+1)
        self.assertEqual(response['Cache-Control'],'no-store')
        self.assertTrue(AccountActivation.objects.get(user=user).code_hash.startswith('argon2$argon2id$'))
        receipt=AccountRegistration.objects.get(target=user)
        self.assertNotIn(response.data['activation']['code'],str(receipt.payload))
        self.assertEqual(receipt.payload['student_public_id'],str(self.student.public_id))

    def test_idempotent_retry_never_reveals_code_or_creates_second_account(self):
        request_id=uuid4()
        first=self.register(request_id=request_id)
        replay=self.register(request_id=request_id)
        self.assertEqual((first.status_code,replay.status_code),(201,200))
        self.assertIsNone(replay.data['activation'])
        self.assertEqual(StudentAccount.objects.count(),1)
        self.assertEqual(self.register().status_code,409)

    def test_receipt_cannot_be_reused_for_another_pupil(self):
        request_id=uuid4();self.register(request_id=request_id)
        response=self.client_for(self.root).post(f'/api/alumnas/{self.second.pk}/cuenta/',
            {'request_id':str(request_id),'identity_verified':True},format='json')
        self.assertEqual(response.status_code,409)
        self.assertEqual(StudentAccount.objects.count(),1)

    def test_only_admin_can_create_or_inspect_account(self):
        for person in (self.teacher,self.guardian,self.other):
            self.assertEqual(self.register(actor=person).status_code,403)
            self.assertEqual(self.client_for(person).get(self.account_path).status_code,403)
        self.assertEqual(APIClient().get(self.account_path).status_code,401)
        self.assertFalse(StudentAccount.objects.exists())

    def test_incomplete_name_is_rejected_without_inventing_surname(self):
        self.student.display_name='Antonia';self.student.save(update_fields=['display_name'])
        before=User.objects.count()
        self.assertEqual(self.register().status_code,400)
        self.assertEqual(User.objects.count(),before)

    def test_verification_and_enrollment_are_required_and_fields_are_strict(self):
        self.assertEqual(self.register(identity_verified=False).status_code,400)
        for extra in ({'role':'super_admin'},{'user_id':self.root.pk},{'password':PASSWORD},
                      {'contact_phone':'+56912345678'}):
            self.assertEqual(self.register(**extra).status_code,400)
        Enrollment.objects.filter(student=self.student).update(status='finalizada',ends_at=timezone.now())
        self.assertEqual(self.register().status_code,400)
        self.assertFalse(StudentAccount.objects.exists())

    def test_generic_adult_registration_and_role_assignment_cannot_create_pupil_identity(self):
        response=self.client_for(self.root).post('/api/accounts/registro-pendiente/',{
            'request_id':str(uuid4()),'role':'student','first_name':'Antonia','last_name':'Rojas',
            'contact_phone':'+56912345678'},format='json')
        self.assertEqual(response.status_code,400)
        empty=User.objects.create(username='sin.rol',role='')
        self.assertEqual(self.client_for(self.root).patch(f'/api/accounts/{empty.pk}/role/',{'role':'student'},format='json').status_code,403)

    def test_activation_sets_own_password_and_login_returns_student_role(self):
        response=self.register()
        payload={'username':response.data['username'],'code':response.data['activation']['code'],'new_password':PASSWORD}
        activated=APIClient().post('/api/auth/activate/',payload,format='json')
        self.assertEqual(activated.status_code,200)
        self.assertNotIn('access',activated.data)
        self.assertEqual(APIClient().post('/api/auth/activate/',payload,format='json').status_code,400)
        login=APIClient().post('/api/auth/login/',{'username':payload['username'],'password':PASSWORD},format='json')
        self.assertEqual(login.status_code,200)
        self.assertEqual(login.data['role'],'student')

    def test_profile_does_not_expose_identifiers_contacts_or_financial_data(self):
        user,client=self.pupil()
        self.student.run='12345678-5';self.student.address='Domicilio ficticio privado'
        self.student.save(update_fields=['run','address'])
        result=client.get('/api/alumna/mi-informacion/')
        self.assertEqual(result.status_code,200)
        self.assertEqual(set(result.data['student']),{'display_name','group_name','category_name'})
        self.assertNotIn(self.student.run,str(result.data))
        self.assertNotIn(self.student.address,str(result.data))
        self.assertEqual(result['Cache-Control'],'no-store')

    def test_cannot_choose_another_pupil_via_query_or_path(self):
        _,client=self.pupil()
        self.assertEqual(client.get('/api/alumna/mi-informacion/',{'student_id':self.second.pk}).status_code,400)
        for path in (f'/api/alumnas/{self.second.pk}/',f'/api/alumnas/{self.student.pk}/',
                     '/api/alumnas/','/api/accounts/','/api/avisos/','/api/pagos/historial/',
                     '/api/mensualidades/','/api/ausencias/','/api/entrenamientos/'):
            with self.subTest(path=path):self.assertEqual(client.get(path).status_code,403)

    def test_every_business_write_is_denied_before_input_validation(self):
        _,client=self.pupil()
        paths=('/api/alumna/mi-informacion/',self.account_path,
            f'/api/alumnas/{self.student.pk}/',f'/api/alumnas/{self.student.pk}/evaluaciones/',
            '/api/avisos/','/api/ausencias/','/api/entrenamientos/',
            f'/api/cobros/monthly/{uuid4()}/orden-flow/',
            '/api/auth/logout/invalid/')
        for path in paths:
            for method in ('post','patch','put','delete'):
                with self.subTest(path=path,method=method):
                    self.assertEqual(getattr(client,method)(path,{},format='json').status_code,403 if path!='/api/auth/logout/invalid/' else 404)

    def test_notes_are_own_only_and_show_public_teacher_name(self):
        _,client=self.pupil()
        for student,criterion in ((self.student,'Equilibrio propio'),(self.second,'Evaluación privada ajena')):
            Evaluation.objects.create(student=student,enrollment=Enrollment.objects.get(student=student),
                group=self.a,author=self.teacher,evaluation_date=timezone.localdate(),
                criterion=criterion,grade=Decimal('6.0'),updated_at=timezone.now())
        result=client.get('/api/alumna/mi-informacion/',{'section':'evaluations'})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.data['count'],1)
        self.assertEqual(result.data['results'][0]['title'],'Equilibrio propio')
        self.assertNotIn('Evaluación privada ajena',str(result.data))

    def test_notices_are_general_and_own_group_and_exclude_withdrawn(self):
        _,client=self.pupil()
        for title,group,withdrawn in (('General',None,False),('Propio',self.a,False),('Ajeno',self.b,False),('Retirado',None,True)):
            row=Notice.objects.create(author=self.root,request_id=uuid4(),scope='group' if group else 'general',
                group=group,title=title,body='Contenido ficticio')
            if withdrawn:
                Notice.objects.filter(pk=row.pk).update(withdrawn_at=timezone.now(),
                    withdrawn_by=self.root,withdrawal_reason='Retiro de prueba')
        result=client.get('/api/alumna/mi-informacion/',{'section':'notices'})
        self.assertEqual({row['title'] for row in result.data['results']},{'General','Propio'})
        self.assertTrue(all('Administración' in row['detail'] for row in result.data['results']))
        self.assertNotIn(self.root.username,str(result.data))

    def test_schedule_contains_only_eligible_classes_and_no_roster(self):
        _,client=self.pupil()
        for group in (self.a,self.b):
            TrainingSession.objects.create(group=group,created_by=self.root,
                starts_at=timezone.now()+timedelta(days=1),ends_at=timezone.now()+timedelta(days=1,hours=1))
        result=client.get('/api/alumna/mi-informacion/',{'section':'schedule'})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.data['count'],2)
        self.assertTrue(all(row['title']==self.a.name for row in result.data['results']))
        self.assertNotIn(self.second.display_name,str(result.data))
        self.assertNotIn('records',result.data)

    def test_withdrawal_immediately_denies_existing_jwt_and_new_login(self):
        user,client=self.pupil()
        self.assertEqual(client.get('/api/alumna/mi-informacion/').status_code,200)
        Enrollment.objects.filter(student=self.student).update(status='finalizada',ends_at=timezone.now())
        self.assertEqual(client.get('/api/alumna/mi-informacion/').status_code,403)
        self.assertEqual(APIClient().post('/api/auth/login/',{'username':user.username,'password':PASSWORD},format='json').status_code,401)

    def test_admin_can_disable_and_reissue_activation_for_student(self):
        created=self.register();user=StudentAccount.objects.get().user
        reissue=self.client_for(self.root).post(f'/api/accounts/{user.pk}/codigo-activacion/',{'request_id':str(uuid4())},format='json')
        self.assertEqual(reissue.status_code,201)
        self.assertNotEqual(created.data['activation']['code'],reissue.data['activation']['code'])
        user.set_password(PASSWORD);user.is_active=True;user.save(update_fields=['password','is_active'])
        session=AuthSession.objects.create(user=user,expires_at=timezone.now()+timedelta(minutes=30))
        self.assertEqual(self.client_for(self.root).patch(f'/api/accounts/{user.pk}/access/',{'is_active':False},format='json').status_code,204)
        session.refresh_from_db();self.assertIsNotNone(session.revoked_at)

    def test_real_pupil_logout_revokes_session(self):
        user,client=self.pupil()
        self.assertEqual(client.post('/api/auth/logout/',{},format='json').status_code,204)
        self.assertEqual(client.get('/api/alumna/mi-informacion/').status_code,401)

    def test_identity_link_is_unique_for_both_user_and_pupil(self):
        user,_=self.pupil()
        another=User.objects.create(username='otra.alumna',role=UserRole.STUDENT)
        for student,target in ((self.student,another),(self.second,user)):
            with self.assertRaises(IntegrityError),transaction.atomic():
                StudentAccount.objects.create(student=student,user=target,created_by=self.root)

    def test_pupil_password_recovery_revokes_existing_session(self):
        user,client=self.pupil()
        issued=self.client_for(self.root).post(f'/api/accounts/{user.pk}/recovery/',
            {'request_id':str(uuid4()),'identity_verified':True},format='json')
        self.assertEqual(issued.status_code,201)
        recovered=APIClient().post('/api/auth/recover/',{'username':user.username,
            'code':issued.data['recovery']['code'],'new_password':'nubes ámbar reman sobre lagos verdes'},format='json')
        self.assertEqual(recovered.status_code,200)
        self.assertEqual(client.get('/api/alumna/mi-informacion/').status_code,401)

    def test_other_roles_and_unlinked_student_cannot_use_personal_portal(self):
        for person in (self.root,self.teacher,self.guardian):
            self.assertEqual(self.client_for(person).get('/api/alumna/mi-informacion/').status_code,403)
        user=User.objects.create(username='alumna.sin.vinculo',role=UserRole.STUDENT)
        session=AuthSession.objects.create(user=user,expires_at=timezone.now()+timedelta(minutes=30))
        client=APIClient();client.credentials(HTTP_AUTHORIZATION='Bearer '+issue_access_token(session))
        self.assertEqual(client.get('/api/alumna/mi-informacion/').status_code,403)


@override_settings(ACCOUNT_ACTIVATION_URL='https://club-demo.onrender.com/activar/')
class StudentAccountConcurrencyTests(StudentAccountFixtures,TransactionTestCase):
    def setUp(self):self.prepare_student()

    def test_two_requests_create_only_one_account_and_one_clear_code(self):
        barrier=Barrier(2);request_id=uuid4()
        def worker():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return self.register(request_id=request_id)
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:worker(),range(2)))
        self.assertEqual(sorted(r.status_code for r in results),[200,201])
        self.assertEqual(sum(r.data['activation'] is not None for r in results),1)
        self.assertEqual(StudentAccount.objects.count(),1)
