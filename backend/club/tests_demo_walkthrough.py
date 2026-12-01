"""Cross-role demonstration stories with signed JWTs and an isolated gateway."""
from datetime import timedelta
from uuid import uuid4

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import AuthSession, User
from accounts.tokens import issue_access_token
from .models import Evaluation, StudentAccount
from .tests_flow_payments import PaymentFixtures


@override_settings(AXES_ENABLED=False)
class DemoWalkthroughTests(PaymentFixtures, TestCase):
    def setUp(self):
        self.prepare_payments()
        self.pupil = User.objects.create(username='alumna.demo', role='student')
        StudentAccount.objects.create(student=self.student, user=self.pupil, created_by=self.root)
        self.tokens[self.pupil.pk] = issue_access_token(AuthSession.objects.create(
            user=self.pupil, expires_at=timezone.now()+timedelta(minutes=30)))

    def test_teacher_grade_reaches_guardian_student_and_admin_without_edit_rights(self):
        path = f'/api/alumnas/{self.student.pk}/evaluaciones/'
        response = self.client_for(self.teacher).post(path, {
            'request_id': str(uuid4()), 'student_revision': self.student.revision,
            'evaluation_date': timezone.localdate().isoformat(),
            'criterion': 'Control postural de demostración', 'grade': '6.0',
        }, format='json')
        self.assertEqual(response.status_code, 201)
        identity = response.data['id']
        for person in (self.root, self.guardian):
            result = self.client_for(person).get(path)
            self.assertEqual(result.status_code, 200)
            self.assertFalse(result.data['can_create'])
            self.assertEqual(result.data['results'][0]['id'], identity)
            self.assertEqual(result.data['results'][0]['grade'], '6.0')
            self.assertFalse(result.data['results'][0]['can_correct'])
        own = self.client_for(self.pupil).get('/api/alumna/mi-informacion/', {'section': 'evaluations'})
        self.assertEqual(own.status_code, 200)
        self.assertEqual(own.data['results'][0]['grade'], '6.0')
        self.assertEqual(own.data['student']['display_name'], self.student.display_name)
        self.assertNotIn('author_id', str(own.data))
        self.assertEqual(self.client_for(self.other).get(path).status_code, 403)
        self.assertEqual(Evaluation.objects.count(), 1)
        self.assertEqual(self.gateway.calls, [])

    def test_teacher_notice_reaches_same_family_and_student_but_not_another_family(self):
        response = self.client_for(self.teacher).post('/api/avisos/', {
            'request_id': str(uuid4()), 'scope': 'group', 'group_id': self.student.current_group_id,
            'title': 'Material para el entrenamiento', 'body': 'Traer una botella de agua.',
        }, format='json')
        self.assertEqual(response.status_code, 201)
        identity = response.data['id']
        parent = self.client_for(self.guardian).get(f'/api/avisos/{identity}/')
        self.assertEqual(parent.status_code, 200)
        self.assertEqual(parent.data['author_name'], self.teacher.get_full_name())
        own = self.client_for(self.pupil).get('/api/alumna/mi-informacion/', {'section': 'notices'})
        self.assertEqual(own.status_code, 200)
        self.assertTrue(any(row['title'] == 'Material para el entrenamiento' for row in own.data['results']))
        denied = self.client_for(self.other).get(f'/api/avisos/{identity}/')
        self.assertEqual(denied.status_code, 403)
        self.assertNotIn('botella de agua', str(denied.data))
        self.assertEqual(self.gateway.calls, [])
