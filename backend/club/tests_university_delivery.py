import secrets

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from accounts.activation_invitation import activation_base_url
from accounts.models import User
from config.demo_environment import demo_environment
from .models import (Student, Guardianship, Evaluation, TrainingSession,
    MonthlyCharge, StudentAccount, FlowOrder, PaymentCredit)
from .university_demo import initialize_content


class DemoProfileTests(SimpleTestCase):
    def environment(self):
        return {'DEMO_MODE': 'university-local',
            'DJANGO_SECRET_KEY': secrets.token_urlsafe(48),
            'JWT_SIGNING_KEY': secrets.token_urlsafe(48),
            'DB_PASSWORD': secrets.token_urlsafe(48)}

    def test_local_profile_is_not_a_cloud_fallback(self):
        profile = demo_environment(self.environment())
        self.assertFalse(profile['DEBUG'])
        self.assertEqual(profile['DATABASES']['default']['HOST'], 'db')
        self.assertFalse(profile['FLOW_ENABLED'])
        self.assertFalse(profile['NOTICE_PUSH_ENABLED'])

    def test_rejects_cloud_secrets_or_destinations(self):
        for name, value in [('DATABASE_URL', 'postgresql://cloud'), ('FLOW_API_KEY', 'key'),
                ('GOOGLE_APPLICATION_CREDENTIALS', '/secret.json'), ('DB_HOST', 'remote'),
                ('DB_USER', 'postgres'), ('DB_NAME', 'neondb'), ('RENDER', 'true')]:
            with self.subTest(name=name), self.assertRaises(ImproperlyConfigured):
                demo_environment({**self.environment(), name: value})

    def test_rejects_non_loopback_origins(self):
        for origin in ['http://192.168.1.2:8787', 'https://example.com',
                'http://localhost', 'http://localhost:8787/path', 'http://user@localhost:8787']:
            with self.subTest(origin=origin), self.assertRaises(ImproperlyConfigured):
                demo_environment({**self.environment(), 'DEMO_PUBLIC_ORIGIN': origin})

    def test_rejects_equal_or_weak_keys(self):
        environment = self.environment()
        with self.assertRaises(ImproperlyConfigured):
            demo_environment({**environment, 'JWT_SIGNING_KEY': environment['DJANGO_SECRET_KEY']})
        with self.assertRaises(ImproperlyConfigured):
            demo_environment({**environment, 'DB_PASSWORD': 'a'*48})

    @override_settings(DEBUG=False, LOCAL_DEMO=True, ACCOUNT_ACTIVATION_URL='http://127.0.0.1:8787/activar/')
    def test_demo_activation_accepts_only_loopback(self):
        self.assertTrue(activation_base_url()[1])
        with override_settings(ACCOUNT_ACTIVATION_URL='http://10.0.2.2:8787/activar/'):
            with self.assertRaises(ImproperlyConfigured):
                activation_base_url()

    @override_settings(DEBUG=False, LOCAL_DEMO=False, ACCOUNT_ACTIVATION_URL='http://127.0.0.1:8787/activar/')
    def test_production_still_requires_https(self):
        with self.assertRaises(ImproperlyConfigured):
            activation_base_url()

    @override_settings(LOCAL_DEMO=False)
    def test_fixture_loader_rejects_the_normal_application_profile(self):
        with self.assertRaises(ImproperlyConfigured):
            initialize_content({})


@override_settings(LOCAL_DEMO=True, DEBUG=False, ACCOUNT_ACTIVATION_URL='http://127.0.0.1:8787/activar/')
class LocalDatasetTests(TransactionTestCase):
    def test_clean_dataset_and_restart_preserve_activity(self):
        passwords = {kind: secrets.token_urlsafe(36) for kind in ('admin', 'teacher', 'guardian', 'student')}
        result = initialize_content(passwords)
        self.assertTrue(result['created'])
        self.assertEqual(result['students'], 15)
        self.assertEqual(result['guardians'], 6)
        self.assertEqual(result['teachers'], 2)
        self.assertEqual(TrainingSession.objects.count(), 14)
        self.assertGreater(Evaluation.objects.count(), 20)
        for pupil in Student.objects.all():
            self.assertEqual(Guardianship.objects.filter(student=pupil, kind='primary').count(), 1)
        self.assertEqual(StudentAccount.objects.filter(user__is_active=True).count(), 1)
        for kind, username in [('admin', 'admin_demo'), ('teacher', 'natalia.ferrada'),
                ('guardian', 'valentina.munoz'), ('student', 'lucia.valdes')]:
            self.assertTrue(User.objects.get(username=username).check_password(passwords[kind]))
        self.assertFalse(User.objects.get(username='admin_demo').is_superuser)
        self.assertEqual(MonthlyCharge.objects.count(), 1)
        self.assertEqual(FlowOrder.objects.count(), 0)
        self.assertEqual(PaymentCredit.objects.count(), 0)
        pupil = Student.objects.get(display_name='Lucia Valdés Torres')
        pupil.address = 'Dirección ficticia editada durante la evaluación'
        pupil.save(update_fields=['address'])
        result = initialize_content({kind: secrets.token_urlsafe(36) for kind in passwords})
        self.assertFalse(result['created'])
        pupil.refresh_from_db()
        self.assertIn('evaluación', pupil.address)
        self.assertTrue(User.objects.get(username='lucia.valdes').check_password(passwords['student']))
        self.assertEqual(MonthlyCharge.objects.count(), 1)

    def test_refuses_to_adopt_an_existing_unrelated_database(self):
        User.objects.create_user(username='existing', password=None)
        with self.assertRaises(ValueError):
            initialize_content({kind: secrets.token_urlsafe(36) for kind in ('admin', 'teacher', 'guardian', 'student')})
        self.assertEqual(Student.objects.count(), 0)
