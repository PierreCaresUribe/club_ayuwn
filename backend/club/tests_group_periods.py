from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from importlib import import_module
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient
from .group_periods import membership_at
from .models import Enrollment, StudentChange, StudentGroupPeriod
from .tests_student_categories import CategoryFixtures
from .tests_student_reentry import ReentryFixtures
from .tests_student_withdrawal import WithdrawalFixtures


class GroupPeriodTests(WithdrawalFixtures, TestCase):
    def setUp(self):
        self.people()
        self.path = f'/api/alumnas/{self.student.pk}/'

    def move(self, revision=0, group=None):
        return self.client_for(self.root).patch(self.path, {'revision': revision,
            'group_id': (group or self.b).pk, 'group_change_reason': 'Traslado revisado con la docente'}, format='json')

    def test_new_registration_opens_period_at_enrollment_start(self):
        response = self.register()
        self.assertEqual(response.status_code, 201)
        period = StudentGroupPeriod.objects.get(student_id=response.data['id'])
        self.assertEqual(period.starts_at, period.enrollment.starts_at)
        self.assertEqual(period.group, self.b)
        self.assertEqual(period.origin, 'registration')
        self.assertEqual(period.opened_by, self.root)
        self.assertIsNone(period.ends_at)

    def test_transfer_has_adjacent_bounds_and_return_does_not_rewrite_old_rows(self):
        first = StudentGroupPeriod.objects.get(student=self.student)
        self.assertEqual(self.move().status_code, 200)
        first.refresh_from_db()
        second = StudentGroupPeriod.objects.get(student=self.student, ends_at__isnull=True)
        self.assertEqual(first.ends_at, second.starts_at)
        self.assertEqual(first.closed_by, self.root)
        self.assertEqual(first.end_reason, second.start_reason)
        self.assertEqual(membership_at(self.student.pk, first.starts_at).group, self.a)
        self.assertEqual(membership_at(self.student.pk, second.starts_at).group, self.b)
        saved_end = first.ends_at
        self.assertEqual(self.move(revision=1, group=self.a).status_code, 200)
        first.refresh_from_db()
        self.assertEqual(first.ends_at, saved_end)
        self.assertEqual(StudentGroupPeriod.objects.filter(student=self.student).count(), 3)

    def test_failed_audit_or_stale_revision_preserves_open_period(self):
        original = StudentGroupPeriod.objects.get(student=self.student)
        self.assertEqual(self.move(revision=8).status_code, 409)
        with patch('club.views.StudentChange.objects.create', side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError): self.move()
        original.refresh_from_db()
        self.assertIsNone(original.ends_at)
        self.assertEqual(StudentGroupPeriod.objects.filter(student=self.student).count(), 1)

    def test_withdrawal_closes_period_once_with_same_server_time(self):
        data = self.command()
        self.assertEqual(self.withdraw(data).status_code, 200)
        period = StudentGroupPeriod.objects.get(student=self.student)
        enrollment = Enrollment.objects.get(student=self.student)
        self.assertEqual(period.ends_at, enrollment.ends_at)
        self.assertIsNone(membership_at(self.student.pk, period.ends_at))
        self.assertEqual(self.withdraw(data).status_code, 200)
        self.assertEqual(StudentGroupPeriod.objects.filter(student=self.student).count(), 1)

    def test_database_rejects_closed_overlaps_but_allows_adjacent_intervals(self):
        enrollment = Enrollment.objects.get(student=self.student)
        StudentGroupPeriod.objects.filter(student=self.student).delete()
        start = enrollment.starts_at
        middle = start + timedelta(hours=1)
        end = middle + timedelta(hours=1)
        data = dict(student=self.student, enrollment=enrollment, group=self.a,
            origin='transfer', opened_by=self.root, closed_by=self.root, start_reason='Prueba aislada', end_reason='Fin de prueba')
        StudentGroupPeriod.objects.create(**data, starts_at=start, ends_at=middle)
        with self.assertRaises(IntegrityError) as caught, transaction.atomic():
            StudentGroupPeriod.objects.create(**data, starts_at=start + timedelta(minutes=10), ends_at=end)
        self.assertEqual(caught.exception.__cause__.sqlstate, '23P01')
        StudentGroupPeriod.objects.create(**data, starts_at=middle, ends_at=end)
        with self.assertRaises(IntegrityError), transaction.atomic():
            StudentGroupPeriod.objects.create(**data, starts_at=end, ends_at=middle)
        self.assertEqual(StudentGroupPeriod.objects.filter(student=self.student).count(), 2)

    def test_overlap_constraint_is_scoped_to_student_and_needs_no_btree_extension(self):
        self.assertEqual(StudentGroupPeriod.objects.filter(ends_at__isnull=True).count(), 2)
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_extension WHERE extname='btree_gist'")
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_period_history_is_admin_only_read_only_and_does_not_expose_profile(self):
        path = self.path + 'periodos-grupo/'
        response = self.client_for(self.root).get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertEqual(response.data['count'], 1)
        self.assertNotIn('run', response.data['results'][0])
        self.assertIsNone(response.data['results'][0]['ends_at_display'])
        for person in (self.teacher, self.guardian):
            self.assertEqual(self.client_for(person).get(path).status_code, 403)
        self.assertEqual(APIClient().get(path).status_code, 401)
        self.assertEqual(self.client_for(self.root).post(path, {}, format='json').status_code, 405)

    def test_initialization_does_not_invent_earlier_group_dates_or_modify_existing_records(self):
        StudentGroupPeriod.objects.all().delete()
        before = list(Enrollment.objects.values_list('pk', 'status', 'starts_at', 'ends_at'))
        now = timezone.now()
        module = import_module('club.migrations.0013_student_group_periods')
        module.initialize_current_periods(apps, SimpleNamespace(connection=connection))
        self.assertEqual(list(Enrollment.objects.values_list('pk', 'status', 'starts_at', 'ends_at')), before)
        self.assertEqual(StudentGroupPeriod.objects.count(), 2)
        self.assertTrue(all(row.starts_at >= now and row.origin == 'initialization' and row.opened_by is None
                            for row in StudentGroupPeriod.objects.all()))
        self.assertFalse(StudentChange.objects.exists())


class ReentryGroupPeriodTests(ReentryFixtures, TestCase):
    def setUp(self): self.prepare()

    def test_reentry_opens_new_period_without_restoring_old_membership(self):
        old = StudentGroupPeriod.objects.get(student=self.student)
        self.assertIsNotNone(old.ends_at)
        data = self.reentry_data()
        self.assertEqual(self.reenter(data).status_code, 200)
        current = StudentGroupPeriod.objects.get(student=self.student, ends_at__isnull=True)
        self.assertNotEqual(current.enrollment_id, old.enrollment_id)
        self.assertGreaterEqual(current.starts_at, old.ends_at)
        self.assertEqual(current.origin, 'reentry')
        self.assertEqual(self.reenter(data).status_code, 200)
        self.assertEqual(StudentGroupPeriod.objects.filter(student=self.student).count(), 2)


class GroupPeriodConcurrencyTests(CategoryFixtures, TransactionTestCase):
    def setUp(self): self.people()

    def test_exclusion_serializes_simultaneous_overlapping_closed_periods(self):
        StudentGroupPeriod.objects.filter(student=self.student).delete()
        enrollment = Enrollment.objects.get(student=self.student)
        barrier = Barrier(2)
        def insert(_):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    StudentGroupPeriod.objects.create(student_id=self.student.pk, enrollment_id=enrollment.pk,
                        group_id=self.a.pk, starts_at=enrollment.starts_at, ends_at=enrollment.starts_at + timedelta(hours=1),
                        opened_by_id=self.root.pk, closed_by_id=self.root.pk, origin='transfer', start_reason='Prueba', end_reason='Prueba')
                    return 'created'
                except IntegrityError as error:
                    return error.__cause__.sqlstate
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(insert, (0, 1))), ['23P01', 'created'])
