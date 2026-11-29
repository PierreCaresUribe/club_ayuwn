from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient
from accounts.models import AccountRegistration, AuthSession, User, UserRole
from .models import Enrollment, Guardianship, Student, StudentAccount, StudentRegistration
from .tests_student_accounts import StudentAccountFixtures


class UnifiedFixtures(StudentAccountFixtures):
    def enroll(self, data=None, actor=None):
        return self.client_for(actor or self.root).post('/api/alumnas/registro/',
            data or self.registration(),format='json')


@override_settings(ACCOUNT_ACTIVATION_URL='https://club-demo.onrender.com/activar/')
class UnifiedStudentRegistrationTests(UnifiedFixtures,TestCase):
    def setUp(self):self.prepare_student()

    def test_one_registration_creates_profile_enrollment_guardian_and_pending_account(self):
        response=self.enroll();self.assertEqual(response.status_code,201)
        student=Student.objects.get(pk=response.data['id'])
        link=StudentAccount.objects.get(student=student)
        self.assertTrue(Enrollment.objects.filter(student=student,status='habilitada').exists())
        self.assertTrue(Guardianship.objects.filter(student=student,guardian=self.guardian,kind='primary').exists())
        self.assertEqual(link.user.role,'student')
        self.assertFalse(link.user.is_active or link.user.has_usable_password() or link.user.is_staff or link.user.is_superuser)
        self.assertEqual((link.user.contact_phone,link.user.contact_address,link.user.run),('','',None))
        self.assertEqual(response.data['account']['id'],link.user_id)
        self.assertIsNotNone(response.data['account']['activation'])
        self.assertEqual(response['Cache-Control'],'no-store')

    def test_retry_returns_same_identity_without_revealing_or_renewing_code(self):
        data=self.registration();first=self.enroll(data);replay=self.enroll(data)
        self.assert_registration_replay(first,replay)
        self.assertEqual(StudentAccount.objects.count(),1)
        self.assertEqual(User.objects.filter(role='student').count(),1)

    def test_account_failure_rolls_back_the_entire_enrollment(self):
        before=(Student.objects.count(),Enrollment.objects.count(),Guardianship.objects.count(),User.objects.count())
        with patch('club.student_accounts.issue_activation_code',side_effect=RuntimeError('Synthetic failure')):
            with self.assertRaises(RuntimeError):self.enroll()
        self.assertEqual(before,(Student.objects.count(),Enrollment.objects.count(),Guardianship.objects.count(),User.objects.count()))
        self.assertFalse(StudentAccount.objects.exists())
        self.assertFalse(StudentRegistration.objects.exists())

    def test_account_audit_failure_also_rolls_back_profile_and_user(self):
        before=(Student.objects.count(),User.objects.count())
        with patch('club.student_accounts.AccountRegistration.objects.create',side_effect=RuntimeError('Synthetic audit failure')):
            with self.assertRaises(RuntimeError):self.enroll()
        self.assertEqual(before,(Student.objects.count(),User.objects.count()))
        self.assertFalse(StudentAccount.objects.exists())

    def test_existing_account_receipt_cannot_be_used_for_another_enrollment(self):
        request_id=uuid4();self.register(request_id=request_id)
        before=(Student.objects.count(),User.objects.count())
        result=self.enroll(self.registration(request_id=str(request_id)))
        self.assertEqual(result.status_code,409)
        self.assertEqual(before,(Student.objects.count(),User.objects.count()))

    def test_old_registration_retry_does_not_silently_create_a_new_account(self):
        data={'display_name':self.student.display_name,'group_id':self.a.pk,'guardian_id':self.guardian.pk,'category':'INICIO'}
        request_id=uuid4()
        StudentRegistration.objects.create(actor=self.root,student=self.student,request_id=request_id,payload=data)
        response=self.enroll({'request_id':str(request_id),**data})
        self.assertEqual(response.status_code,200)
        self.assertIsNone(response.data['account'])
        self.assertFalse(StudentAccount.objects.exists())

    def test_verification_and_admin_permissions_are_required(self):
        self.assertEqual(self.enroll(self.registration(identity_verified=False)).status_code,400)
        for person in (self.teacher,self.guardian):self.assertEqual(self.enroll(actor=person).status_code,403)
        self.assertEqual(APIClient().post('/api/alumnas/registro/',self.registration(),format='json').status_code,401)
        self.assertFalse(StudentAccount.objects.exists())


@override_settings(ACCOUNT_ACTIVATION_URL='https://club-demo.onrender.com/activar/')
class UnifiedStudentRegistrationConcurrencyTests(UnifiedFixtures,TransactionTestCase):
    def setUp(self):self.prepare_student()

    def test_parallel_retries_create_one_profile_and_one_user(self):
        data=self.registration();barrier=Barrier(2)
        def worker():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return self.enroll(data)
            finally:close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:worker(),range(2)))
        self.assertEqual(sorted(r.status_code for r in results),[200,201])
        self.assertEqual(StudentAccount.objects.count(),1)
        self.assertEqual(StudentRegistration.objects.count(),1)
        self.assertEqual(sum(r.data['account']['activation'] is not None for r in results),1)
