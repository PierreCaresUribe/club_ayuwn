"""Synthetic links created through the API; real JWTs, no live gateway."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from accounts.models import AuthSession, User, UserRole
from accounts.tokens import issue_access_token
from .models import Enrollment, Guardianship, GuardianshipChange, StudentAccount
from .tests_flow_payments import PaymentFixtures


class ManagementFixtures(PaymentFixtures):
    def prepare_management(self):
        self.prepare_payments()
        self.path = f'/api/alumnas/{self.student.pk}/tutela-principal/'

    def add(self, **changes):
        return self.client_for(self.root).post('/api/tutelas/', {
            'student_id': self.student.pk, 'guardian_id': self.other.pk,
            'kind': 'secondary', 'authorization_confirmed': True,
            'expected_primary_id': self.link.pk, **changes,
        }, format='json')

    def edit(self, link, **changes):
        revision = (GuardianshipChange.objects.filter(guardianship_id=link)
                    .order_by('-pk').values_list('pk', flat=True).first() or 0)
        return self.client_for(self.root).patch(f'/api/tutelas/{link}/', {
            'expected_revision': revision, **changes,
        }, format='json')


class GuardianshipManagementTests(ManagementFixtures, TestCase):
    def setUp(self):
        self.prepare_management()

    def test_add_defaults_deny_and_preserves_primary(self):
        response = self.add()
        self.assertEqual(response.status_code, 201)
        link = Guardianship.objects.get(pk=response.data['id'])
        self.assertEqual((link.kind, link.can_view, link.can_justify_absence, link.can_pay),
                         ('secondary', False, False, False))
        self.link.refresh_from_db()
        self.assertIsNone(self.link.revoked_at)
        event = GuardianshipChange.objects.get(guardianship=link)
        self.assertEqual(event.actor, self.root)
        self.assertTrue(event.changes['authorization_confirmed'])
        response = self.client_for(self.root).get(self.path)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(response.data['secondary_guardianships'][0]['id'], link.pk)
        self.assertNotIn(self.other.pk, [p['id'] for p in response.data['guardians']])

    def test_multiple_guardians_without_duplicate_people_or_primary(self):
        self.assertEqual(self.add().status_code, 201)
        self.assertEqual(self.add().status_code, 409)
        third = User.objects.create(username='tercer.apoderado', role='guardian', password='!')
        self.assertEqual(self.add(guardian_id=third.pk).status_code, 201)
        self.assertEqual(Guardianship.objects.filter(student=self.student, kind='secondary').count(), 2)
        self.assertEqual(self.add(guardian_id=self.guardian.pk).status_code, 409)
        self.assertEqual(self.add(kind='primary').status_code, 409)

    def test_authorization_current_primary_and_active_guardian_required(self):
        self.assertEqual(self.add(authorization_confirmed=False).status_code, 400)
        self.assertEqual(self.add(expected_primary_id=self.link.pk + 99999).status_code, 409)
        self.assertEqual(self.add(guardian_id=self.teacher.pk).status_code, 400)
        self.other.is_active = False
        self.other.save(update_fields=['is_active'])
        self.assertEqual(self.add().status_code, 400)
        self.other.is_active = True
        self.other.save(update_fields=['is_active'])
        self.link.revoked_at = timezone.now()
        self.link.save(update_fields=['revoked_at'])
        self.assertEqual(self.add().status_code, 409)
        self.assertFalse(GuardianshipChange.objects.exists())

    def test_withdrawn_student_cannot_gain_guardians(self):
        Enrollment.objects.filter(student=self.student).update(status='finalizada', ends_at=timezone.now())
        self.assertEqual(self.add().status_code, 409)
        self.assertFalse(GuardianshipChange.objects.exists())

    def test_other_roles_and_anonymous_cannot_manage_or_read_audit(self):
        link = self.add().data['id']
        pupil = User.objects.create(username='alumna.prueba', role=UserRole.STUDENT)
        StudentAccount.objects.create(student=self.student, user=pupil, created_by=self.root)
        self.tokens[pupil.pk] = issue_access_token(AuthSession.objects.create(
            user=pupil, expires_at=timezone.now()+timedelta(minutes=15)))
        for person in (self.teacher, self.guardian, self.other, pupil, None):
            client = self.client_for(person) if person else APIClient()
            expected = 403 if person else 401
            for response in (
                client.get(self.path), client.post('/api/tutelas/', {}, format='json'),
                client.patch(f'/api/tutelas/{link}/', {'can_pay': True}, format='json'),
                client.post(f'/api/tutelas/{link}/revocar/', {}, format='json'),
            ):
                self.assertEqual(response.status_code, expected)
        self.assertEqual(GuardianshipChange.objects.count(), 1)

    def test_independent_view_pay_and_immediate_revocation_with_same_jwt(self):
        link = self.add(can_view=True).data['id']
        client = self.client_for(self.other)
        admin = self.client_for(self.root)
        self.assertEqual(client.get(f'/api/alumnas/{self.student.pk}/').status_code, 200)
        self.assertEqual(self.create(person=self.other).status_code, 404)
        self.assertEqual(self.edit(link, can_view=False, can_pay=True).status_code, 204)
        self.assertEqual(client.get(f'/api/alumnas/{self.student.pk}/').status_code, 403)
        order = self.create(person=self.other)
        self.assertEqual(order.status_code, 201)
        self.assertEqual(self.create().status_code, 409)
        self.assertEqual(len(self.gateway.calls), 1)
        revoke = f'/api/tutelas/{link}/revocar/'
        self.assertEqual(admin.post(revoke, {}, format='json').status_code, 204)
        self.assertEqual(admin.post(revoke, {}, format='json').status_code, 204)
        self.assertEqual(self.create(person=self.other).status_code, 404)
        self.assertEqual(GuardianshipChange.objects.filter(guardianship_id=link, action='revoked').count(), 1)
        self.assertIsNone(Guardianship.objects.get(pk=self.link.pk).revoked_at)
        self.assertTrue(User.objects.get(pk=self.other.pk).is_active)
        self.assertEqual(client.get(f'/api/alumnas/{self.second.pk}/').status_code, 200)

    def test_stale_or_missing_revision_cannot_overwrite_changes(self):
        link = self.add().data['id']
        admin = self.client_for(self.root)
        revision = admin.get(self.path).data['secondary_guardianships'][0]['revision']
        self.assertEqual(self.edit(link, can_view=True).status_code, 204)
        self.assertEqual(admin.patch(f'/api/tutelas/{link}/', {
            'expected_revision': revision, 'can_view': False, 'can_pay': True,
        }, format='json').status_code, 409)
        self.assertTrue(Guardianship.objects.get(pk=link).can_view)
        self.assertFalse(Guardianship.objects.get(pk=link).can_pay)
        self.assertEqual(admin.patch(f'/api/tutelas/{link}/', {'can_pay': True}, format='json').status_code, 409)
        self.assertEqual(GuardianshipChange.objects.filter(guardianship_id=link).count(), 2)

    def test_history_survives_revocation_and_relink_never_restores_grants(self):
        link = self.add(can_view=True).data['id']
        admin = self.client_for(self.root)
        self.assertEqual(self.edit(link, can_pay=True).status_code, 204)
        admin.post(f'/api/tutelas/{link}/revocar/', {}, format='json')
        result = admin.get(self.path).data
        self.assertEqual(result['secondary_guardianships'], [])
        self.assertEqual([e['action'] for e in result['history']], ['revoked', 'updated', 'created'])
        self.assertTrue(all(e['actor_name'] == 'Administración' for e in result['history']))
        self.assertIn(self.other.pk, [p['id'] for p in result['guardians']])
        self.assertEqual(self.edit(link, can_view=True).status_code, 409)
        self.assertEqual(admin.post(f'/api/tutelas/{self.link.pk}/revocar/', {}, format='json').status_code, 409)
        again = self.add()
        self.assertEqual(again.status_code, 201)
        self.assertNotEqual(again.data['id'], link)
        self.assertFalse(Guardianship.objects.get(pk=again.data['id']).can_view)

    def test_future_or_expired_link_rules(self):
        link = self.add().data['id']
        Guardianship.objects.filter(pk=link).update(starts_at=timezone.now()+timedelta(days=1))
        self.assertEqual(self.edit(link, can_view=True).status_code, 409)
        self.assertEqual(self.add().status_code, 409)
        Guardianship.objects.filter(pk=link).update(
            starts_at=timezone.now()-timedelta(days=2), ends_at=timezone.now()-timedelta(days=1))
        self.assertEqual(self.edit(link, can_view=True).status_code, 409)
        self.assertEqual(self.add().status_code, 201)

    def test_justification_does_not_grant_view_or_pay(self):
        link = self.add(can_justify_absence=True).data['id']
        client = self.client_for(self.other)
        day = timezone.localdate().isoformat()
        def notify():
            return client.post('/api/ausencias/', {
                'request_id': str(uuid4()), 'student_id': self.student.pk,
                'from_date': day, 'to_date': day,
            }, format='json')
        self.assertEqual(notify().status_code, 201)
        self.assertEqual(client.get(f'/api/alumnas/{self.student.pk}/').status_code, 403)
        self.assertEqual(self.create(person=self.other).status_code, 404)
        self.edit(link, can_justify_absence=False)
        self.assertEqual(notify().status_code, 403)


class GuardianshipConcurrencyTests(ManagementFixtures, TransactionTestCase):
    def setUp(self):
        self.prepare_management()

    def test_simultaneous_creation_has_one_link_and_one_audit_event(self):
        barrier = Barrier(2)
        def attempt():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return self.add().status_code
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: attempt(), range(2)))
        self.assertEqual(sorted(results), [201, 409])
        self.assertEqual(Guardianship.objects.filter(student=self.student, guardian=self.other).count(), 1)
        self.assertEqual(GuardianshipChange.objects.count(), 1)
