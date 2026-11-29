"""Four business roles with real JWTs, including the later pupil account."""
from datetime import timedelta
from uuid import uuid4

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccessDenialEvent, AuthSession, User, UserRole
from accounts.tokens import issue_access_token
from .models import Guardianship, StudentAccount
from .tests_flow_payments import PaymentFixtures


@override_settings(AXES_ENABLED=False)
class FourRoleMatrixTests(PaymentFixtures, TestCase):
    def setUp(self):
        self.prepare_payments()
        self.pupil = User.objects.create(username='emilia.rojas.alumna', role=UserRole.STUDENT)
        StudentAccount.objects.create(student=self.student, user=self.pupil, created_by=self.root)
        self.tokens[self.pupil.pk] = issue_access_token(AuthSession.objects.create(user=self.pupil,
            expires_at=timezone.now()+timedelta(minutes=30)))

    def test_account_administration_is_exclusive_to_super_admin(self):
        for person, expected in ((self.root,200),(self.teacher,403),(self.guardian,403),(self.pupil,403)):
            with self.subTest(role=person.role):
                self.assertEqual(self.client_for(person).get('/api/accounts/').status_code, expected)
        self.assertEqual(APIClient().get('/api/accounts/').status_code,401)

    def test_financial_read_endpoints_reject_teacher_and_pupil(self):
        for path in ('/api/mensualidades/','/api/pagos/historial/'):
            for person, expected in ((self.root,200),(self.teacher,403),(self.guardian,200),(self.pupil,403)):
                with self.subTest(path=path,role=person.role):
                    self.assertEqual(self.client_for(person).get(path).status_code,expected)
            self.assertEqual(APIClient().get(path).status_code,401)

    def test_pupil_personal_endpoint_is_exclusive_and_minimizes_data(self):
        for person in (self.root,self.teacher,self.guardian):
            self.assertEqual(self.client_for(person).get('/api/alumna/mi-informacion/').status_code,403)
        response=self.client_for(self.pupil).get('/api/alumna/mi-informacion/')
        self.assertEqual(response.status_code,200)
        self.assertEqual(set(response.data['student']),{'display_name','group_name','category_name'})
        self.assertEqual(response.data['student']['display_name'],self.student.display_name)
        self.assertEqual(APIClient().get('/api/alumna/mi-informacion/').status_code,401)

    def test_list_and_detail_scope_are_rechecked_for_each_role(self):
        for person, expected in ((self.root,{self.student.pk,self.second.pk}),
                                 (self.teacher,{self.student.pk}),(self.guardian,{self.student.pk})):
            response=self.client_for(person).get('/api/alumnas/?page=1')
            self.assertEqual(response.status_code,200)
            self.assertEqual({row['id'] for row in response.data['results']},expected)
            for student in (self.student,self.second):
                result=self.client_for(person).get(f'/api/alumnas/{student.pk}/')
                self.assertEqual(result.status_code,200 if student.pk in expected else 403)
                if student.pk not in expected:
                    self.assertNotIn(student.display_name,str(result.data))
        self.assertEqual(self.client_for(self.pupil).get('/api/alumnas/').status_code,403)

    def test_pupil_cannot_write_in_any_business_module_or_call_flow(self):
        client=self.client_for(self.pupil)
        paths=('/api/avisos/','/api/alumnas/registro/','/api/accounts/registro-pendiente/',
               '/api/tutelas/','/api/entrenamientos/','/api/ausencias/',
               f'/api/cobros/monthly/{self.charge_id}/orden-flow/')
        before=AccessDenialEvent.objects.count()
        for path in paths:
            self.assertEqual(client.post(path,{'request_id':str(uuid4())},format='json',secure=True).status_code,403)
        self.assertEqual(self.gateway.calls,[])
        self.assertEqual(AccessDenialEvent.objects.filter(actor=self.pupil).count(),len(paths))
        self.assertEqual(AccessDenialEvent.objects.count()-before,len(paths))

    def test_current_assignment_and_tutela_revocation_apply_to_existing_tokens(self):
        teacher=self.client_for(self.teacher)
        guardian=self.client_for(self.guardian)
        path=f'/api/alumnas/{self.student.pk}/'
        self.assertEqual(teacher.get(path).status_code,200)
        self.assertEqual(guardian.get(path).status_code,200)
        self.assignment.revoked_at=timezone.now();self.assignment.save(update_fields=['revoked_at'])
        self.link.revoked_at=timezone.now();self.link.save(update_fields=['revoked_at'])
        self.assertEqual(teacher.get(path).status_code,403)
        self.assertEqual(guardian.get(path).status_code,403)
        self.assertEqual(self.client_for(self.pupil).get('/api/alumna/mi-informacion/').status_code,200)

    def test_guardian_consultation_and_payment_faculties_are_independent(self):
        self.link.can_view=False;self.link.can_pay=True
        self.link.save(update_fields=['can_view','can_pay'])
        client=self.client_for(self.guardian)
        self.assertEqual(client.get(f'/api/alumnas/{self.student.pk}/').status_code,403)
        self.assertEqual(client.get('/api/mensualidades/').status_code,200)
        self.link.can_view=True;self.link.can_pay=False
        self.link.save(update_fields=['can_view','can_pay'])
        self.assertEqual(client.get(f'/api/alumnas/{self.student.pk}/').status_code,200)
        result=client.post(f'/api/cobros/monthly/{self.charge_id}/orden-flow/',
            {'request_id':str(uuid4()),'email':'ficticio@example.invalid'},format='json',secure=True)
        self.assertEqual(result.status_code,404)
        self.assertEqual(self.gateway.calls,[])

    def test_shared_pupil_does_not_give_second_guardian_admin_or_pupil_identity(self):
        Guardianship.objects.create(student=self.student, guardian=self.other, kind='secondary',
                                   can_view=True,can_pay=True)
        client=self.client_for(self.other)
        self.assertEqual(client.get(f'/api/alumnas/{self.student.pk}/').status_code,200)
        self.assertEqual(client.get('/api/accounts/').status_code,403)
        self.assertEqual(client.get('/api/alumna/mi-informacion/').status_code,403)
