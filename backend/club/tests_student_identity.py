import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.models import User, UserRole
from .identity_validation import name_key, normalize_phone, normalize_run
from .models import Enrollment, Student, StudentChange, StudentRegistration
from .tests_student_categories import CategoryFixtures
from .tests_student_reentry import ReentryFixtures


class IdentityValidationTests(SimpleTestCase):
    def test_run_normalizes_format_case_and_leading_zero(self):
        for value in ('12.345.678-5', '12345678-5', '123456785'):
            self.assertEqual(normalize_run(value), '12345678-5')
        self.assertEqual(normalize_run('06.000.000-k'), '6000000-K')
        self.assertEqual(normalize_run('10.000.004-0'), '10000004-0')
        self.assertIsNone(normalize_run(''))
        self.assertIsNone(normalize_run(None))

    def test_invalid_run_format_or_dv_is_rejected(self):
        for value in ('12..345.678-5', '12345678-0', '0-0', '12.345.678-55', 'text', '１２３４５６７８-5'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_run(value)

    def test_phone_validation_and_name_comparison(self):
        self.assertEqual(normalize_phone('+56 (9) 1234-5678'), '+56912345678')
        for value in ('', '123', '+56abc1234567', '1234567890123456', '123/456789'):
            with self.assertRaises(ValueError): normalize_phone(value)
        self.assertEqual(name_key('Solís, Emilia ROJAS'), name_key('Emília Rojas Solis'))


class StudentIdentityTests(CategoryFixtures, TestCase):
    def setUp(self): self.people()

    def test_new_registration_requires_birth_and_full_name_without_partial_writes(self):
        for field in ('birth_date', 'display_name', 'group_id', 'guardian_id', 'category'):
            data=self.registration(); data.pop(field)
            self.assertEqual(self.register(data).status_code, 400)
        self.assertEqual(self.register(self.registration(display_name='Emilia')).status_code, 400)
        self.assertEqual(Student.objects.count(), 2)
        self.assertFalse(StudentRegistration.objects.exists())

    def test_address_and_run_optional_and_uuid_automatic(self):
        result=self.register()
        self.assertEqual(result.status_code, 201)
        student=Student.objects.get(pk=result.data['id'])
        self.assertEqual(student.birth_date.isoformat(), '2014-06-10')
        self.assertEqual(student.contact_phone, '')
        self.assertIsNone(student.run)
        self.assertEqual(student.address, '')
        self.assertIsNotNone(student.public_id)
        self.assertEqual(Student.objects.values('public_id').distinct().count(), 3)

    def test_run_uniqueness_cannot_be_overridden_and_response_keeps_json_types(self):
        first=self.register(self.registration(run='12.345.678-5'))
        duplicate=self.register(self.registration(display_name='Otra Alumna Ficticia', run='123456785', duplicate_review_reason='Diferente persona'))
        self.assertEqual(duplicate.status_code, 409)
        body=duplicate.json()
        self.assertIs(body['can_override'], False)
        self.assertIsInstance(body['candidates'][0]['id'], int)
        self.assertEqual(body['candidates'][0]['id'], first.data['id'])
        self.assertNotIn('run', body['candidates'][0])
        self.assertEqual(Student.objects.get(pk=first.data['id']).run, '12345678-5')

    def test_database_rejects_duplicate_canonical_run(self):
        Student.objects.filter(pk=self.student.pk).update(run='12345678-5')
        with self.assertRaises(IntegrityError), transaction.atomic():
            Student.objects.create(display_name='Otra Alumna', run='12345678-5')

    def test_future_birth_and_bad_run_are_rejected(self):
        for changes in ({'birth_date': (timezone.localdate()+timedelta(days=1)).isoformat()},
                        {'run': '12345678-0'}):
            self.assertEqual(self.register(self.registration(**changes)).status_code, 400)

    def test_possible_name_matches_stop_creation_and_offer_existing_ficha(self):
        result=self.register(self.registration(display_name='Solís Emilia ROJAS'))
        self.assertEqual(result.status_code, 409)
        self.assertIs(result.json()['can_override'], True)
        self.assertEqual(result.json()['candidates'][0]['id'], self.student.pk)
        self.assertEqual(Student.objects.count(), 2)

    def test_homonym_requires_recorded_human_review_and_is_not_merged(self):
        reason='Homónima; identidad revisada por Administración'
        result=self.register(self.registration(display_name='Emilia Rojas Solís', birth_date='2012-04-05', duplicate_review_reason=reason))
        self.assertEqual(result.status_code, 201)
        new=Student.objects.get(pk=result.data['id'])
        self.assertNotEqual(new.public_id, self.student.public_id)
        event=StudentChange.objects.get(student=new)
        self.assertEqual(event.changes['profile']['reason'], reason)

    def test_legacy_incomplete_profile_is_explicit_and_can_be_completed_without_new_uuid(self):
        Student.objects.filter(pk=self.student.pk).update(birth_date=None, contact_phone='')
        client=self.client_for(self.root)
        detail=client.get(f'/api/alumnas/{self.student.pk}/').data
        self.assertFalse(detail['profile_complete'])
        self.assertIsNone(detail['profile']['birth_date'])
        self.assertEqual(client.patch(f'/api/alumnas/{self.student.pk}/', {'revision': 0, 'display_name': 'Emilia Rojas Solís'}, format='json').status_code, 400)
        result=client.patch(f'/api/alumnas/{self.student.pk}/', {'revision': 0, 'birth_date': '2014-06-10', 'contact_phone': '+56 9 1234 5678'}, format='json')
        self.assertEqual(result.status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(str(self.student.public_id), detail['public_id'])
        self.assertEqual(self.student.contact_phone, '')
        self.assertNotIn('contact_phone', client.get(f'/api/alumnas/{self.student.pk}/').data['profile'])
        self.assertEqual(Enrollment.objects.filter(student=self.student).count(), 1)

    def test_private_profile_not_in_guardian_teacher_detail_or_public_lists(self):
        Student.objects.filter(pk=self.student.pk).update(run='6000000-K', address='Domicilio ficticio de prueba')
        for person in (self.teacher, self.guardian):
            detail=self.client_for(person).get(f'/api/alumnas/{self.student.pk}/').json()
            for key in ('profile','birth_date','contact_phone','address','run','identity_name_key'):
                self.assertNotIn(key, detail)
        listed=self.client_for(self.root).get('/api/alumnas/?page=1').json()['results']
        self.assertTrue(all('profile' not in item and 'run' not in item for item in listed))

    def test_profile_edits_validate_run_conflicts_and_do_not_log_private_values(self):
        Student.objects.filter(pk=self.second.pk).update(run='12345678-5')
        client=self.client_for(self.root)
        path=f'/api/alumnas/{self.student.pk}/'
        self.assertEqual(client.patch(path, {'revision':0,'run':'12.345.678-5'},format='json').status_code,409)
        self.assertEqual(client.patch(path, {'revision':0,'run':'6.000.000-K','contact_phone':'+56987654321'},format='json').status_code,200)
        history=json.dumps(list(StudentChange.objects.filter(student=self.student).values_list('changes',flat=True)))
        self.assertNotIn('6000000-K',history)
        self.assertNotIn('+56987654321',history)

    def test_receipts_store_keyed_digest_not_a_second_copy_of_private_fields(self):
        data=self.registration(run='6000000-K')
        first=self.register(data)
        receipt=StudentRegistration.objects.get()
        self.assertEqual(len(receipt.payload_digest),64)
        for key in ('birth_date','contact_phone','address','run'):
            self.assertNotIn(key,receipt.payload)
        self.assert_registration_replay(first,self.register(data))
        self.assertEqual(self.register({**data,'birth_date':'2011-02-03'}).status_code,409)
        # Exact legacy-shaped receipt lookup is read-only and remains compatible with the demo operator.
        self.assert_registration_replay(first,self.register({'request_id':data['request_id'],**receipt.payload}))

    def test_legacy_phone_is_ignored_and_not_copied_to_guardian(self):
        result=self.register(self.registration(run='',address='',contact_phone='+56 (9) 1234-5678'))
        student=Student.objects.get(pk=result.data['id'])
        self.assertIsNone(student.run)
        self.assertEqual(student.contact_phone, '')
        self.guardian.refresh_from_db()
        self.assertEqual(self.guardian.contact_phone, '')


class LegacyReentryIdentityTests(ReentryFixtures, TestCase):
    def setUp(self): self.prepare()

    def test_reentry_completes_legacy_profile_before_new_enrollment(self):
        Student.objects.filter(pk=self.student.pk).update(birth_date=None,contact_phone='')
        self.assertEqual(self.reenter().status_code,400)
        result=self.reenter(self.reentry_data(birth_date='2014-06-10',contact_phone='+56900000000'))
        self.assertEqual(result.status_code,200)
        self.student.refresh_from_db()
        self.assertIsNotNone(self.student.birth_date)
        self.assertEqual(Enrollment.objects.filter(student=self.student).count(),2)


@override_settings(ACCOUNT_ACTIVATION_URL='https://club-demo.onrender.com/activar/')
class IdentityConcurrencyTests(CategoryFixtures, TransactionTestCase):
    def setUp(self):
        self.people()
        self.root2=User.objects.create(username='administracion.concurrente',role=UserRole.SUPER_ADMIN,password='!')

    def together(self, first, second):
        barrier=Barrier(2)
        def run(item):
            actor,data=item
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                client=APIClient(); client.force_authenticate(user=actor)
                return client.post('/api/alumnas/registro/',data,format='json').status_code
            finally: connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run,((self.root,first),(self.root2,second))))

    def test_concurrent_same_run_cannot_create_two_students(self):
        first=self.registration(run='12345678-5')
        second=self.registration(run='12.345.678-5',display_name='Otra Alumna Ficticia')
        self.assertEqual(sorted(self.together(first,second)),[201,409])
        self.assertEqual(Student.objects.filter(run='12345678-5').count(),1)

    def test_name_review_cannot_be_skipped_by_simultaneous_requests(self):
        self.assertEqual(sorted(self.together(self.registration(),self.registration())),[201,409])
        self.assertEqual(Student.objects.filter(display_name='Julieta Fuentes Contreras').count(),1)
