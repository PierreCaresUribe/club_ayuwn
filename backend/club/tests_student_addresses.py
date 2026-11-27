from django.test import TestCase
from accounts.models import User, UserRole
from .models import Student, Guardianship, StudentChange
from .tests_student_categories import CategoryFixtures
from .tests_student_reentry import ReentryFixtures


class StudentAddressTests(CategoryFixtures, TestCase):
    def setUp(self):
        self.people()
        self.guardian.contact_address = 'Domicilio ficticio del apoderado'
        self.guardian.run = '6000000-K'
        self.guardian.save(update_fields=['contact_address', 'run'])

    def test_registration_can_use_guardian_address_without_copying_run_or_address(self):
        result = self.register(self.registration(address_mode='guardian', address='No confiar en dirección enviada'))
        self.assertEqual(result.status_code, 201)
        student = Student.objects.get(pk=result.data['id'])
        self.assertEqual(student.address_mode, 'guardian')
        self.assertEqual(student.address, '')
        self.assertIsNone(student.run)
        detail = self.client_for(self.root).get(f'/api/alumnas/{student.pk}/').data['profile']
        self.assertEqual(detail['address'], self.guardian.contact_address)
        self.assertIsNone(detail['run'])

    def test_default_does_not_assume_shared_home_and_custom_address_is_independent(self):
        data = self.registration()
        data.pop('address', None)
        result = self.register(data)
        self.assertEqual(Student.objects.get(pk=result.data['id']).address_mode, 'none')
        result = self.register(self.registration(display_name='Julieta Vera Soto', address_mode='custom', address='Otro domicilio ficticio'))
        student = Student.objects.get(pk=result.data['id'])
        self.assertEqual(student.address_mode, 'custom')
        self.assertEqual(student.address, 'Otro domicilio ficticio')

    def test_missing_guardian_address_or_empty_custom_address_rejected_without_partial_writes(self):
        User.objects.filter(pk=self.guardian.pk).update(contact_address='')
        for changes in ({'address_mode':'guardian'}, {'address_mode':'custom', 'address':''}, {'address_mode':'invalid'}):
            self.assertEqual(self.register(self.registration(**changes)).status_code, 400)
        self.assertEqual(Student.objects.count(), 2)

    def test_edit_none_removes_address_and_existing_typed_address_can_be_preserved(self):
        client = self.client_for(self.root)
        url = f'/api/alumnas/{self.student.pk}/'
        result = client.patch(url, {'revision':0, 'address_mode':'custom', 'address':'Dirección ficticia diferente'}, format='json')
        self.assertEqual(result.status_code, 200)
        result = client.patch(url, {'revision':result.data['revision'], 'address_mode':'none', 'address':'valor oculto que no debe persistir'}, format='json')
        self.assertEqual(result.status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.address, '')
        self.assertEqual(self.student.address_mode, 'none')
        self.assertNotIn('Dirección ficticia diferente', str(list(StudentChange.objects.values('changes'))))

    def test_shared_mode_reads_only_current_primary_not_secondary_or_revoked_link(self):
        client = self.client_for(self.root)
        url = f'/api/alumnas/{self.student.pk}/'
        self.assertEqual(client.patch(url, {'revision':0,'address_mode':'guardian'}, format='json').status_code, 200)
        other = User.objects.create_user(username='paula.vera',role=UserRole.GUARDIAN, contact_address='Domicilio secundario ficticio')
        Guardianship.objects.create(student=self.student, guardian=other, kind='secondary', can_view=True)
        self.assertEqual(client.get(url).data['profile']['address'], self.guardian.contact_address)
        self.guardian.contact_address = 'Nuevo domicilio principal ficticio'
        self.guardian.save(update_fields=['contact_address'])
        self.assertEqual(client.get(url).data['profile']['address'], self.guardian.contact_address)
        from django.utils import timezone
        Guardianship.objects.filter(student=self.student,kind='primary').update(revoked_at=timezone.now())
        self.assertEqual(client.get(url).data['profile']['address'], '')

    def test_teacher_and_guardian_cannot_obtain_or_modify_private_address(self):
        url = f'/api/alumnas/{self.student.pk}/'
        for person in (self.guardian, self.teacher):
            client = self.client_for(person)
            self.assertNotIn('profile', client.get(url).data)
            self.assertEqual(client.patch(url, {'revision':0,'address_mode':'guardian'}, format='json').status_code, 403)


class ReentryAddressTests(ReentryFixtures, TestCase):
    def setUp(self):
        self.prepare()

    def test_reentry_uses_newly_selected_guardian_address(self):
        self.other.contact_address = 'Domicilio del nuevo apoderado ficticio'
        self.other.save(update_fields=['contact_address'])
        result = self.reenter(self.reentry_data(guardian_id=self.other.pk, address_mode='guardian'))
        self.assertEqual(result.status_code, 200)
        profile = self.client_for(self.root).get(f'/api/alumnas/{self.student.pk}/').data['profile']
        self.assertEqual(profile['address_mode'], 'guardian')
        self.assertEqual(profile['address'], self.other.contact_address)
