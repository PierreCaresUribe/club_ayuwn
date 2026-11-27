import json
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .contact_fields import profile_digest
from .models import AccountContactChange, AccountRegistration, User, UserRole


@override_settings(ACCOUNT_ACTIVATION_URL='https://club.example/activar/')
class GuardianContactTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_user(username='elena.vega', role=UserRole.SUPER_ADMIN)
        self.guardian = User.objects.create_user(username='camila.solis', role=UserRole.GUARDIAN)
        self.teacher = User.objects.create_user(username='natalia.ferrada', role=UserRole.TEACHER)
        self.client = APIClient()
        self.client.force_authenticate(self.root)
        self.url = f'/api/accounts/{self.guardian.pk}/contacto/'
        self.data = {'request_id':str(uuid4()), 'revision':0, 'contact_phone':'1234 5678'}

    def save(self, **changes):
        return self.client.post(self.url, {**self.data, **changes}, format='json')

    def test_guardian_phone_normalizes_and_audit_does_not_copy_number(self):
        response = self.save()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['contact_phone'], '+56912345678')
        self.assertEqual(response['Cache-Control'], 'no-store')
        event = AccountContactChange.objects.get()
        self.assertEqual(event.after_digest, profile_digest('+56912345678'))
        self.assertNotIn('12345678', json.dumps(AccountContactChange.objects.values().get(), default=str))
        self.assertEqual(self.client.get(self.url).data['revision'], 1)

    def test_retry_has_one_event_and_changed_payload_cannot_reuse_identifier(self):
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.save(contact_phone='87654321').status_code, 409)
        self.assertEqual(AccountContactChange.objects.count(), 1)

    def test_stale_editor_cannot_overwrite_another_administrative_change(self):
        self.assertEqual(self.save().status_code, 200)
        self.assertEqual(self.save(request_id=str(uuid4()), contact_phone='87654321').status_code, 409)
        self.guardian.refresh_from_db()
        self.assertEqual(self.guardian.contact_phone, '+56912345678')

    def test_unchanged_save_also_binds_identifier(self):
        self.save()
        identifier = str(uuid4())
        self.assertEqual(self.save(request_id=identifier, revision=1).status_code, 200)
        self.assertEqual(self.save(request_id=identifier, revision=1, contact_phone='87654321').status_code, 409)
        self.assertEqual(AccountContactChange.objects.count(), 2)

    def test_phone_not_exposed_in_account_list_or_to_ordinary_roles(self):
        self.save()
        listed = self.client.get('/api/accounts/?role=guardian&page=1')
        self.assertNotIn('contact_phone', listed.content.decode())
        self.assertNotIn('12345678', listed.content.decode())
        for person in (self.guardian, self.teacher):
            self.client.force_authenticate(person)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.save().status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_current_admin_role_rechecked_and_teacher_target_allowed(self):
        teacher_url = f'/api/accounts/{self.teacher.pk}/contacto/'
        self.assertEqual(self.client.get(teacher_url).status_code, 200)
        User.objects.filter(pk=self.root.pk).update(role=UserRole.TEACHER)
        self.assertEqual(self.save().status_code, 403)
        self.assertFalse(AccountContactChange.objects.exists())

    def test_invalid_contact_extra_fields_and_query_parameters_rejected(self):
        for value in ('', '123', '+56abc1234567', '+56912345678/99'):
            self.assertEqual(self.save(contact_phone=value).status_code, 400)
        self.assertEqual(self.save(role=UserRole.SUPER_ADMIN).status_code, 400)
        self.assertEqual(self.client.get(self.url+'?all=true').status_code, 400)
        self.assertFalse(AccountContactChange.objects.exists())

    def test_new_guardian_and_teacher_require_phone(self):
        data = {'request_id':str(uuid4()), 'first_name':'Paula', 'last_name':'Vera', 'role':UserRole.GUARDIAN}
        url = '/api/accounts/registro-pendiente/'
        self.assertEqual(self.client.post(url, data, format='json').status_code, 400)
        created = self.client.post(url, {**data,'contact_phone':'12345678'}, format='json')
        self.assertEqual(created.status_code, 201)
        target = User.objects.get(pk=created.data['id'])
        self.assertEqual(target.contact_phone, '+56912345678')
        self.assertNotIn('12345678', json.dumps(AccountRegistration.objects.get(target=target).payload))
        self.assertEqual(self.client.post(url, {**data,'contact_phone':'87654321'}, format='json').status_code, 409)
        data.update(request_id=str(uuid4()), role=UserRole.TEACHER)
        self.assertEqual(self.client.post(url, data, format='json').status_code, 400)
        data['contact_phone'] = '87654321'
        self.assertEqual(self.client.post(url, data, format='json').status_code, 201)

    def test_database_rejects_phone_storage_on_admin_account(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.filter(pk=self.root.pk).update(contact_phone='+56912345678')

    def test_optional_address_and_run_normalized_without_leaking_to_audit_or_lists(self):
        response = self.save(contact_address='Domicilio ficticio 123', run='06.000.000-k')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['run'], '6000000-K')
        self.assertEqual(response.data['contact_address'], 'Domicilio ficticio 123')
        for source in (AccountContactChange.objects.values().get(), self.client.get('/api/accounts/?role=guardian&page=1').data):
            text = json.dumps(source, default=str)
            self.assertNotIn('6000000-K', text)
            self.assertNotIn('Domicilio ficticio', text)

    def test_bad_run_is_rejected_and_empty_run_clears_optional_field(self):
        self.assertEqual(self.save(run='12345678-0').status_code, 400)
        self.assertFalse(AccountContactChange.objects.exists())
        self.assertEqual(self.save(run='').status_code, 200)
        self.guardian.refresh_from_db()
        self.assertIsNone(self.guardian.run)

    def test_same_person_may_have_teacher_and_guardian_accounts_but_not_duplicate_same_role_run(self):
        self.assertEqual(self.save(run='6000000-K').status_code, 200)
        self.url = f'/api/accounts/{self.teacher.pk}/contacto/'
        self.assertEqual(self.save(request_id=str(uuid4()), run='6000000-K').status_code, 200)
        other = User.objects.create_user(username='paula.vera', role=UserRole.GUARDIAN)
        self.url = f'/api/accounts/{other.pk}/contacto/'
        self.assertEqual(self.save(request_id=str(uuid4()), run='6000000-K').status_code, 400)
        other.refresh_from_db()
        self.assertIsNone(other.run)

    def test_pending_registration_private_details_are_optional_and_bound_to_retries(self):
        data = {'request_id':str(uuid4()), 'first_name':'Paula', 'last_name':'Vera',
                'role':UserRole.TEACHER, 'contact_phone':'12345678', 'run':'6000000-K',
                'contact_address':'Domicilio ficticio docente'}
        url = '/api/accounts/registro-pendiente/'
        created = self.client.post(url, data, format='json')
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.client.post(url, data, format='json').status_code, 200)
        self.assertEqual(self.client.post(url, {**data,'contact_address':'Otra dirección'}, format='json').status_code, 409)
        duplicate = self.client.post(url, {**data,'request_id':str(uuid4())}, format='json')
        self.assertEqual(duplicate.status_code, 400)
        self.assertNotIn('6000000-K', json.dumps(AccountRegistration.objects.get().payload))
