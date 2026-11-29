from datetime import datetime, timedelta
from uuid import uuid4

from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from accounts.models import AccountActivation, User
from config.time_display import club_timezone
from .attendance import confirm_attendance
from .demo_history import (ANCHOR, DATASET, FAMILIES, ORIGINAL_NAMES, PAST_DAYS,
    DemoHistoryError, populate, preflight)
from .models import (AttendanceChange, AttendanceRecord, Enrollment,
    EnrollmentChange, Evaluation, EvaluationChange, Guardianship, Student,
    StudentAccount, StudentGroupPeriod, TeachingAssignment, TrainingGroup,
    TrainingSession)
from .training_sessions import SessionConflict


@override_settings(ACCOUNT_ACTIVATION_URL='https://club-ayuwn.onrender.com/activar/')
class DemoHistoryTests(TransactionTestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='admin_demo', role='super_admin')
        self.guardian = User.objects.create_user(username='existing.guardian', role='guardian')
        start = datetime(2026, 11, 21, tzinfo=club_timezone())
        self.teachers = {}
        for group_id, username in [(1, 'natalia.ferrada'), (2, 'fernanda.lagos')]:
            group = TrainingGroup.objects.create(id=group_id,
                name='Grupo Mañana' if group_id == 1 else 'Grupo Tarde')
            teacher = User.objects.create_user(username=username, role='teacher')
            self.teachers[group_id] = teacher
            TeachingAssignment.objects.create(teacher=teacher, group=group, starts_at=start-timedelta(days=3))
        for i, name in enumerate(ORIGINAL_NAMES):
            student = Student.objects.create(display_name=name, birth_date='2014-06-10',
                category='INICIO', current_group_id=1+i%2)
            enrollment = Enrollment.objects.create(student=student, starts_at=start)
            EnrollmentChange.objects.create(enrollment=enrollment, actor=self.admin,
                after_status='habilitada', effective_at=start, reason='Synthetic fixture', origin='registration')
            StudentGroupPeriod.objects.create(student=student, enrollment=enrollment,
                group_id=student.current_group_id, starts_at=start, origin='registration',
                opened_by=self.admin, start_reason='Synthetic fixture')
            Guardianship.objects.create(student=student, guardian=self.guardian,
                kind='primary', can_view=True, starts_at=start)
        self.passwords = {family[0]: f'Ficticio-K8w!S2u#P9a%X4v7-{i}' for i, family in enumerate(FAMILIES)}

    def run_fixture(self, **kwargs):
        return populate(confirmed_demo=True, guardian_passwords=self.passwords, **kwargs)

    def test_read_only_preflight_does_not_create_accounts_or_activity(self):
        self.assertEqual(preflight()['new_teachers'], 0)
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(Student.objects.count(), 9)
        self.assertFalse(TrainingSession.objects.exists())

    def test_requires_explicit_synthetic_operation(self):
        with self.assertRaises(DemoHistoryError):
            populate(guardian_passwords=self.passwords)
        self.assertEqual(Student.objects.count(), 9)

    def test_coherent_families_history_and_server_recording_dates(self):
        started = timezone.now()
        original = list(Student.objects.order_by('pk').values())
        passwords = list(User.objects.order_by('pk').values_list('pk', 'password'))
        result = self.run_fixture()
        self.assertEqual(result['created']['guardians'], 3)
        self.assertEqual(result['created']['students'], 5)
        self.assertEqual(result['created']['classes'], 14)
        self.assertEqual(User.objects.filter(role='teacher').count(), 2)
        self.assertEqual(User.objects.filter(role='super_admin').count(), 1)
        self.assertEqual(TrainingGroup.objects.count(), 2)
        self.assertEqual(StudentAccount.objects.count(), 5)
        self.assertFalse(StudentAccount.objects.filter(user__is_active=True).exists())
        self.assertEqual(AttendanceRecord.objects.count(), 36)
        self.assertGreaterEqual(Evaluation.objects.count(), 20)
        self.assertLessEqual(Evaluation.objects.count(), 27)
        self.assertEqual(list(Student.objects.filter(pk__in=[x['id'] for x in original]).order_by('pk').values()), original)
        self.assertEqual(list(User.objects.filter(pk__in=[x[0] for x in passwords]).order_by('pk').values_list('pk', 'password')), passwords)
        for pupil in Student.objects.all():
            self.assertEqual(Guardianship.objects.filter(student=pupil, kind='primary', revoked_at__isnull=True).count(), 1)
        for guardian in User.objects.filter(role='guardian'):
            self.assertTrue(Guardianship.objects.filter(guardian=guardian).exists())
        for record in AttendanceRecord.objects.select_related('submission__session', 'group_period', 'enrollment'):
            at = record.submission.session.starts_at
            self.assertLessEqual(record.group_period.starts_at, at)
            self.assertLessEqual(record.enrollment.starts_at, at)
            self.assertEqual(record.group_period.group_id, record.submission.session.group_id)
            self.assertGreaterEqual(record.created_at, started)
            self.assertGreaterEqual(record.submission.confirmed_at, started)
        for row in Evaluation.objects.all():
            self.assertIn('Demostración', row.criterion)
            self.assertGreaterEqual(row.created_at, started)
            self.assertTrue(EvaluationChange.objects.filter(evaluation=row, reason__contains='ficticia').exists())
        self.assertFalse(AttendanceRecord.objects.filter(student__student_account__isnull=False).exists())
        self.assertFalse(TrainingSession.objects.filter(starts_at__date__gt=ANCHOR,
            attendance_confirmed_at__isnull=False).exists())

    def test_repeating_preserves_human_edits_and_does_not_duplicate(self):
        self.run_fixture()
        row = Evaluation.objects.first()
        row.grade = '6.9'
        row.save(update_fields=['grade'])
        counts = [m.objects.count() for m in (User, Student, TrainingSession, AttendanceRecord, Evaluation, AccountActivation)]
        repeated = self.run_fixture()
        self.assertFalse(any(repeated['created'].values()))
        self.assertEqual(counts, [m.objects.count() for m in (User, Student, TrainingSession, AttendanceRecord, Evaluation, AccountActivation)])
        row.refresh_from_db()
        self.assertEqual(str(row.grade), '6.9')

    def test_failure_rolls_back_families_accounts_and_relations_together(self):
        with self.assertRaises(DemoHistoryError):
            self.run_fixture(fail_after_families=True)
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(Student.objects.count(), 9)
        self.assertFalse(StudentAccount.objects.exists())
        self.assertFalse(AccountActivation.objects.exists())

    def test_unrelated_username_collision_is_never_adopted(self):
        unrelated = User.objects.create_user(username='carolina.medina', role='teacher', password='Keep this value unchanged')
        encoded = unrelated.password
        with self.assertRaises(DemoHistoryError):
            self.run_fixture()
        unrelated.refresh_from_db()
        self.assertEqual(unrelated.password, encoded)
        self.assertEqual(Student.objects.count(), 9)

    def test_overlapping_class_rejects_the_whole_plan(self):
        at = datetime(2026, 11, 22, 10, 30, tzinfo=club_timezone())
        TrainingSession.objects.create(group_id=1, starts_at=at, ends_at=at+timedelta(hours=1), created_by=self.admin)
        with self.assertRaises(DemoHistoryError):
            self.run_fixture()
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(Student.objects.count(), 9)

    def test_ordinary_attendance_deadline_is_not_relaxed_by_the_importer(self):
        self.run_fixture()
        at = datetime(2026, 11, 23, 10, tzinfo=club_timezone())
        session = TrainingSession.objects.create(group_id=1, starts_at=at,
            ends_at=at+timedelta(hours=1), created_by=self.admin)
        with self.assertRaisesMessage(SessionConflict, 'dos horas'):
            confirm_attendance(self.teachers[1], session.pk,
                {'request_id': uuid4(), 'revision': 0, 'records': [], 'roster_token': ''})
        self.assertFalse(AttendanceRecord.objects.filter(submission_id=session.pk).exists())

    def test_no_notices_push_or_financial_records_are_created(self):
        from .models import Notice, MonthlyCharge, ExtraordinaryCharge, FlowOrder, PaymentCredit
        from .notice_push_models import NoticePushDelivery
        self.run_fixture()
        for model in (Notice, NoticePushDelivery, MonthlyCharge, ExtraordinaryCharge, FlowOrder, PaymentCredit):
            self.assertFalse(model.objects.exists())
