from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from .models import Enrollment, Guardianship, StudentChange
from .tests_student_categories import CategoryFixtures


class StudentGroupChangeTests(CategoryFixtures, TestCase):
    def setUp(self):
        self.people()
        self.path = f'/api/alumnas/{self.student.pk}/'

    def edit(self, person=None, **data):
        return self.client_for(person or self.root).patch(
            self.path, {'revision': 0, 'group_id': self.b.pk, **data}, format='json')

    def test_actual_transfer_requires_reason_without_changing_data(self):
        for reason in ('', '   '):
            response = self.edit(group_change_reason=reason)
            self.assertEqual(response.status_code, 400)
            self.assertIn('group_change_reason', response.data)
        self.assertEqual(self.edit().status_code, 400)
        self.student.refresh_from_db()
        self.assertEqual(self.student.current_group, self.a)
        self.assertEqual(self.student.revision, 0)
        self.assertFalse(StudentChange.objects.exists())

    def test_transfer_records_reason_actor_time_and_preserves_other_relations(self):
        identity = self.student.public_id
        category = self.student.category
        enrollment_ids = list(Enrollment.objects.filter(student=self.student).values_list('pk', flat=True))
        links = list(Guardianship.objects.filter(student=self.student).values_list('pk', 'can_view', 'can_pay', 'revoked_at'))
        now = timezone.now()
        reason = 'Adecuación del entrenamiento acordada con la docente'
        self.assertEqual(self.edit(group_change_reason=reason).status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.current_group, self.b)
        self.assertEqual(self.student.category, category)
        self.assertEqual(self.student.public_id, identity)
        self.assertEqual(list(Enrollment.objects.filter(student=self.student).values_list('pk', flat=True)), enrollment_ids)
        self.assertEqual(list(Guardianship.objects.filter(student=self.student).values_list('pk', 'can_view', 'can_pay', 'revoked_at')), links)
        event = StudentChange.objects.get(student=self.student)
        self.assertEqual(event.actor, self.root)
        self.assertGreaterEqual(event.created_at, now)
        self.assertEqual(event.changes['group']['reason'], reason)
        history = self.client_for(self.root).get(self.path + 'historial/').json()
        self.assertEqual(history['results'][0]['changes'][0], {
            'field': 'group', 'before': self.a.name, 'after': self.b.name, 'reason': reason})
        self.assertEqual(self.client_for(self.teacher).get(self.path).status_code, 403)
        self.assertEqual(self.client_for(self.guardian).get(self.path).status_code, 200)

    def test_same_group_does_not_require_reason_or_create_group_event(self):
        self.assertEqual(self.edit(group_id=self.a.pk, display_name='Emilia Rojas Solís Leiva').status_code, 200)
        event = StudentChange.objects.get(student=self.student)
        self.assertNotIn('group', event.changes)
        self.assertIn('display_name', event.changes)

    def test_stale_revision_and_untrusted_actor_or_time_do_not_change_group(self):
        self.assertEqual(self.edit(revision=1, group_change_reason='Traslado revisado').status_code, 409)
        for extra in ({'created_at': '2000-01-01'}, {'actor': self.teacher.pk}, {'group_change_reason': 'a' * 301}):
            self.assertEqual(self.edit(**extra).status_code, 400)
        self.assertFalse(StudentChange.objects.exists())

    def test_teacher_and_guardian_cannot_transfer_even_with_reason(self):
        for person in (self.teacher, self.guardian):
            self.assertEqual(self.edit(person, group_change_reason='Traslado revisado').status_code, 403)
        self.assertFalse(StudentChange.objects.exists())

    def test_audit_failure_rolls_back_transfer_and_legacy_history_remains_readable(self):
        with patch('club.views.StudentChange.objects.create', side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):
                self.edit(group_change_reason='Traslado revisado')
        self.student.refresh_from_db()
        self.assertEqual(self.student.current_group, self.a)
        self.assertEqual(self.student.revision, 0)
        StudentChange.objects.create(actor=self.root, student=self.student, changes={'group': {
            'before': None, 'after': {'id': self.a.pk, 'name': self.a.name}}})
        response = self.client_for(self.root).get(self.path + 'historial/')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['results'][0]['changes'][0]['reason'])
